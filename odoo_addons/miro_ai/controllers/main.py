"""Odoo controller of the MIRO AI assistant: questions run in the engine, inside the Odoo process."""
import logging
import time

from odoo import _, http
from odoo.http import request

from ..engine.config.runtime import RuntimeConfig
from ..engine.core.graph.answer import answer_question
from ..engine.core.graph.graph import SOURCE_MODES
from ..engine.core.session.ask_jobs import JobCapacityError, ask_jobs
from ..engine.document_rag.attachments.attach import AttachmentTooLarge, InvalidAttachment, attach_file
from ..engine.document_rag.attachments.reader import UnreadableAttachment, UnsupportedAttachment
from ..engine.document_rag.attachments.store import AttachmentLimitReached, remove_attachment
from .verify_link import stored_verify_link, verify_link

_logger = logging.getLogger(__name__)

METADATA_FIELDS = ('route', 'confidence', 'verify_link')


def _unavailable_message():
    return _("The assistant is temporarily unavailable. Please try again in a moment; "
             "if the problem persists, contact the administrator.")


def _attachment_error_message(error):
    return {
        InvalidAttachment: _("The file could not be read."),
        AttachmentLimitReached: _("Too many files are attached to this conversation."),
        AttachmentTooLarge: _("This file is too large."),
        UnsupportedAttachment: _("This file type is not supported. Use PDF, DOCX, TXT, MD, PNG, JPG or WEBP."),
        UnreadableAttachment: _("Nothing readable was found."),
    }[type(error)]


def requester_company(env, company_id=None):
    """The company active in the web client when it is one of the user's own, else the user's default company."""
    return company_id if company_id in env.user.company_ids.ids else env.company.id


def _log_exchange(question, answer, session_id, elapsed_ms, sources=(), state='success', metadata=None):
    try:
        request.env['miro.ai.log'].log_query(
            question=question,
            answer=answer,
            session_id=session_id,
            response_time_ms=elapsed_ms,
            sources=list(sources),
            state=state,
            metadata=metadata,
        )
    except Exception as log_err:
        _logger.warning("Miro AI: history write failed: %s", log_err)


def _checked_verify_link(link):
    """Complete {'model', 'domain'} with the label, under the rights and language of the current user.

    None when there is no link, the model is absent from the environment or the user may not read it.
    """
    if link is None:
        return None
    model = link['model']
    env = request.env
    if model not in env or not env[model].check_access_rights('read', raise_exception=False):
        return None
    return {'model': model, 'label': env['ir.model']._get(model).name, 'domain': link['domain']}


def _answer_payload(response, session_id):
    answer = response.answer
    if response.ocr_warning:
        answer += "\n\n" + _("Warning: this information comes from a scanned document whose reading quality is limited.")
    evidence_dossier = [evidence.model_dump() for evidence in response.evidence_dossier]
    return {
        'answer': answer,
        'sources': [source.model_dump() for source in response.sources],
        'session_id': session_id,
        'route': response.route,
        'confidence': response.confidence,
        'verify_link': _checked_verify_link(verify_link(evidence_dossier)),
    }


class MiroAiController(http.Controller):

    @http.route('/miro_ai/ask', type='json', auth='user', methods=['POST'])
    def ask(self, question=None, session_id=None, source_mode=None, company_id=None, **kwargs):
        """Start the question in the background and return its job id; /miro_ai/ask_result returns the answer."""
        if not question or not question.strip():
            return {'answer': _("Please ask a question."), 'sources': []}
        if source_mode not in SOURCE_MODES:
            return {'answer': _("Please choose a source."), 'sources': []}
        question = question.strip()
        env = request.env
        uid, db = env.uid, env.cr.dbname
        company_id = requester_company(env, company_id)
        language = env.context.get('lang') or env.user.lang
        config = RuntimeConfig.from_settings(env['miro.ai.settings'].sudo().get_active_settings())
        session_id = session_id or f"odoo_session_{uid}_{int(time.time())}"
        try:
            job_id = ask_jobs.submit(
                uid, question,
                lambda: answer_question(question, session_id, source_mode, uid, company_id, language, db, config))
        except JobCapacityError:
            message = _("The assistant is busy answering other questions. Please try again in a moment.")
            _log_exchange(question, message, session_id, 0, state='error')
            return {'answer': message, 'sources': []}
        return {'job_id': job_id, 'session_id': session_id}

    @http.route('/miro_ai/ask_result', type='json', auth='user', methods=['POST'])
    def ask_result(self, job_id=None, session_id=None, **kwargs):
        """Return {'status': 'pending'} while the question is being answered, then the answer."""
        job = ask_jobs.get(str(job_id), request.env.uid)
        if job is None:
            return {'answer': _("This answer is no longer available. Please ask the question again."), 'sources': []}
        if job.status == 'done':
            payload = _answer_payload(job.result, session_id)
            _log_exchange(
                job.question, payload['answer'], session_id, job.elapsed_ms, payload['sources'],
                metadata={name: payload[name] for name in METADATA_FIELDS},
            )
            return payload
        if job.status == 'pending':
            timeout = request.env['miro.ai.settings'].sudo().get_active_settings().request_timeout
            if job.elapsed_ms <= timeout * 1000:
                return {'status': 'pending'}
            message = _(
                "The server did not answer within %(timeout)s s: the answer is too slow. "
                "Try again, or ask your admin to increase the timeout in the MIRO AI settings.",
                timeout=timeout,
            )
        else:
            message = _unavailable_message()
        _log_exchange(job.question, message, session_id, job.elapsed_ms, state='error')
        return {'answer': message, 'sources': []}

    @http.route('/miro_ai/attach', type='json', auth='user', methods=['POST'])
    def attach(self, session_id=None, filename=None, content_base64=None, **kwargs):
        """Attach a file (base64) to the conversation: {'name', 'characters', 'truncated'} or {'error'}."""
        if not (session_id and filename and content_base64):
            return {'error': _("No file received.")}
        try:
            return attach_file(session_id, filename, content_base64, owner_uid=request.env.uid)
        except (InvalidAttachment, AttachmentLimitReached, AttachmentTooLarge,
                UnsupportedAttachment, UnreadableAttachment) as error:
            return {'error': _attachment_error_message(error)}

    @http.route('/miro_ai/detach', type='json', auth='user', methods=['POST'])
    def detach(self, session_id=None, name=None, **kwargs):
        if not (session_id and name):
            return {'error': _("No file received.")}
        remove_attachment(session_id, name, owner_uid=request.env.uid)
        return {}

    @http.route('/miro_ai/sessions', type='json', auth='user', methods=['POST'])
    def sessions(self, limit=30, **kwargs):
        """List the recent conversations visible to the current user."""
        return request.env['miro.ai.log'].get_sessions(limit=limit)

    @http.route('/miro_ai/history', type='json', auth='user', methods=['POST'])
    def history(self, session_id=None, **kwargs):
        """Return the full history of one conversation."""
        if not session_id:
            return []
        history = request.env['miro.ai.log'].get_session_history(session_id)
        for turn in history:
            # The stored link is re-checked: rights and label are those of the user reopening the conversation.
            turn['verify_link'] = _checked_verify_link(stored_verify_link(turn.get('verify_link')))
        return history

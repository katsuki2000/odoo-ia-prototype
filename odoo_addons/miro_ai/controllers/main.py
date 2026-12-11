"""Odoo controller of the MIRO AI assistant: questions are recorded here and answered by a cron worker."""
import time

from odoo import _, http
from odoo.http import request

from ..engine.config.settings import ASK_JOB_MAX_PENDING
from ..engine.core.deadline import DeadlineReached, bound_deadline
from ..engine.core.graph.graph import SOURCE_MODES
from ..engine.document_rag.attachments.attach import AttachmentTooLarge, InvalidAttachment, read_upload
from ..engine.document_rag.attachments.reader import UnreadableAttachment, UnsupportedAttachment
from ..engine.document_rag.attachments.store import AttachmentLimitReached
from ..engine.erp_data.tools.verify_link import stored_verify_link
from ..time_limit import request_deadline

# The reading of a file (OCR of a scan) ends before this share of the time limit of the HTTP request.
ATTACH_REQUEST_SHARE = 0.6


def _attachment_error_message(error):
    return {
        InvalidAttachment: _("The file could not be read."),
        AttachmentLimitReached: _("Too many files are attached to this conversation."),
        AttachmentTooLarge: _("This file is too large."),
        UnsupportedAttachment: _("This file type is not supported. Use PDF, DOCX, TXT, MD, PNG, JPG or WEBP."),
        UnreadableAttachment: _("Nothing readable was found."),
        DeadlineReached: _("This file takes too long to read: send its useful pages only."),
    }.get(type(error), _("The file could not be read."))


def requester_company(env, company_id=None):
    """The company active in the web client when it is one of the user's own, else the user's default company."""
    return company_id if company_id in env.user.company_ids.ids else env.company.id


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


def _error(message):
    return {'status': 'error', 'answer': message, 'sources': []}


def _answer_payload(log):
    metadata = log.metadata or {}
    return {
        'answer': log._displayed_answer(),
        'sources': log.sources or [],
        'session_id': log.session_id,
        'route': metadata.get('route'),
        'confidence': metadata.get('confidence'),
        'verify_link': _checked_verify_link(stored_verify_link(metadata.get('verify_link'))),
    }


class MiroAiController(http.Controller):

    @http.route('/miro_ai/ask', type='json', auth='user', methods=['POST'])
    def ask(self, question=None, session_id=None, source_mode=None, company_id=None, **kwargs):
        """Start the question in the background and return its request id; /miro_ai/ask_result returns the answer."""
        if not question or not question.strip():
            return _error(_("Please ask a question."))
        if source_mode not in SOURCE_MODES:
            return _error(_("Please choose a source."))
        env = request.env
        logs = env['miro.ai.log']
        session_id = session_id or f"odoo_session_{env.uid}_{int(time.time())}"
        if logs._queue_is_full(ASK_JOB_MAX_PENDING):
            return _error(_("The assistant is busy answering other questions. Please try again in a moment."))
        language = env.context.get('lang') or env.user.lang
        log_id = logs._start(question.strip(), session_id, requester_company(env, company_id), source_mode, language)
        return {'job_id': log_id, 'session_id': session_id}

    @http.route('/miro_ai/ask_result', type='json', auth='user', methods=['POST'])
    def ask_result(self, job_id=None, **kwargs):
        """Return {'status': 'pending'} while the question is being answered, then the answer with status success or error."""
        logs = request.env['miro.ai.log']
        log = logs.search([('id', '=', job_id)]) if type(job_id) is int else logs
        if not log:
            return _error(_("This answer is no longer available. Please ask the question again."))
        timeout = request.env['miro.ai.settings'].sudo().get_active_settings().request_timeout
        if not log._expire_if_too_slow(timeout):
            return {'status': 'pending'}
        if log.state == 'success':
            return {'status': 'success', **_answer_payload(log)}
        return _error(log.answer)

    @http.route('/miro_ai/attach', type='json', auth='user', methods=['POST'])
    def attach(self, session_id=None, filename=None, content_base64=None, **kwargs):
        """Attach a file (base64) to the conversation: {'name', 'characters', 'truncated'} or {'error'}."""
        if not (session_id and filename and content_base64):
            return {'error': _("No file received.")}
        try:
            with bound_deadline(request_deadline(ATTACH_REQUEST_SHARE)):
                name, attachment, truncated = read_upload(filename, content_base64)
            request.env['miro.ai.attachment']._attach(session_id, name, attachment.text, attachment.image_url)
        except (InvalidAttachment, AttachmentLimitReached, AttachmentTooLarge,
                UnsupportedAttachment, UnreadableAttachment, DeadlineReached) as error:
            return {'error': _attachment_error_message(error)}
        return {'name': name, 'characters': len(attachment.text), 'truncated': truncated}

    @http.route('/miro_ai/detach', type='json', auth='user', methods=['POST'])
    def detach(self, session_id=None, name=None, **kwargs):
        if not (session_id and name):
            return {'error': _("No file received.")}
        request.env['miro.ai.attachment']._detach(session_id, name)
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

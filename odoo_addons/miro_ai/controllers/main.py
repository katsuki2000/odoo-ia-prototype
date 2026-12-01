"""Odoo controller for the MIRO AI assistant: starts questions on the backend and relays their answers."""
import logging
import time
import uuid
from urllib.parse import quote

from odoo import _, http
from odoo.exceptions import UserError
from odoo.http import request

from .ask_flow import backend_headers, is_job_id, issue_requester_key, requester_scope, revoke_requester_keys
from .backend_client import (
    BackendError, BackendInvalidResponse, delete_from_backend, get_from_backend, job_response_object,
    post_to_backend, response_json_object,
)
from .verify_link import stored_verify_link, verify_link

_logger = logging.getLogger(__name__)

BACKEND_REPLY_TIMEOUT_SECONDS = 10
METADATA_FIELDS = ('route', 'confidence', 'verify_link')


def _settings_and_secret():
    settings = request.env['miro.ai.settings'].sudo().get_active_settings()
    return settings, settings.get_signing_secret()


def _unavailable_message():
    return _("The assistant is temporarily unavailable. Please try again in a moment; "
             "if the problem persists, contact the administrator.")


def _upload_error_message(status_code):
    messages = {
        400: _("The file could not be read."),
        409: _("Too many files are attached to this conversation."),
        413: _("This file or recording is too large."),
        415: _("This file type is not supported. Use PDF, DOCX, TXT, MD, PNG, JPG or WEBP."),
        422: _("Nothing readable was found."),
    }
    return messages.get(status_code) or _unavailable_message()


def _relay(path, payload=None, *, delete=False):
    """Call the backend as the current user; the body of its answer, or {'error': message}."""
    try:
        settings, secret_key = _settings_and_secret()
    except UserError as err:
        return {'error': err.args[0]}
    company_id, groups = requester_scope(request.env)
    headers = backend_headers(secret_key, request.env.user, company_id, groups)
    api_url = settings.api_url.rstrip('/')
    try:
        if delete:
            resp = delete_from_backend(api_url, path, headers, settings.request_timeout)
        else:
            resp = post_to_backend(api_url, path, headers, payload, settings.request_timeout)
        if resp.status_code >= 400:
            _logger.error("Backend HTTP error %s: %s", resp.status_code, resp.text)
            return {'error': _upload_error_message(resp.status_code)}
        return response_json_object(resp) if resp.content else {}
    except BackendError as error:
        _logger.exception("Backend unreachable: %s", error)
        return {'error': _unavailable_message()}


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


def _verify_link_payload(evidence_dossier):
    """Link to the list the agent read, under the rights of the current user; None when not possible."""
    return _checked_verify_link(verify_link(evidence_dossier))


def _answer_payload(data, session_id):
    answer = data.get('answer', _("The backend returned no answer."))
    if data.get('ocr_warning'):
        answer += "\n\n" + _("Warning: this information comes from a scanned document whose reading quality is limited.")
    return {
        'answer': answer,
        'sources': data.get('sources', []),
        'session_id': data.get('session_id', session_id),
        'route': data.get('route'),
        'confidence': data.get('confidence', 1.0),
        'verify_link': _verify_link_payload(data.get('evidence_dossier')),
    }


class MiroAiController(http.Controller):

    @http.route('/miro_ai/ask', type='json', auth='user', methods=['POST'])
    def ask(self, question=None, session_id=None, source_mode=None, company_id=None, **kwargs):
        """Start the question on the backend and return its job id; /miro_ai/ask_result returns the answer."""
        if not question or not question.strip():
            return {'answer': _("Please ask a question."), 'sources': []}
        if source_mode not in ("documents", "system"):
            return {'answer': _("Please choose a source."), 'sources': []}
        question = question.strip()
        try:
            settings, secret_key = _settings_and_secret()
        except UserError as err:
            return {'answer': err.args[0], 'sources': []}

        user = request.env.user
        company_id, groups = requester_scope(request.env, company_id)
        effective_session = session_id or f"odoo_session_{user.id}_{int(time.time())}"
        job_id = uuid.uuid4().hex
        revoke_requester_keys(request.env)
        headers = backend_headers(secret_key, user, company_id, groups, issue_requester_key(request.env, job_id))
        payload = {
            "job_id": job_id,
            "question": question,
            "session_id": effective_session,
            "company_id": company_id,
            "source_mode": source_mode,
        }
        interface_language = request.env.context.get('lang') or user.lang
        if interface_language:
            payload["language"] = interface_language

        api_url = settings.api_url.rstrip('/')
        start_time = time.time()
        try:
            resp = post_to_backend(
                api_url, "/api/v1/ask/jobs", headers, payload, BACKEND_REPLY_TIMEOUT_SECONDS)
            if resp.status_code == 202:
                return {'job_id': job_id, 'session_id': effective_session}
            _logger.error("Backend HTTP error %s: %s", resp.status_code, resp.text)
            if resp.status_code == 429:
                message = _("The assistant is busy answering other questions. Please try again in a moment.")
            else:
                message = _unavailable_message()
        except BackendError as error:
            _logger.exception("Backend unreachable: %s", error)
            message = _unavailable_message()
        revoke_requester_keys(request.env, job_id)
        _log_exchange(question, message, effective_session, int((time.time() - start_time) * 1000), state='error')
        return {'answer': message, 'sources': []}

    @http.route('/miro_ai/ask_result', type='json', auth='user', methods=['POST'])
    def ask_result(self, job_id=None, session_id=None, **kwargs):
        """Return {'status': 'pending'} while the backend is working, then the answer."""
        if not is_job_id(job_id):
            return {'answer': _("Unknown question."), 'sources': []}
        result = self._fetch_answer(job_id, session_id)
        if result.get('status') != 'pending':
            revoke_requester_keys(request.env, job_id)
        return result

    def _fetch_answer(self, job_id, session_id):
        try:
            settings, secret_key = _settings_and_secret()
        except UserError as err:
            return {'answer': err.args[0], 'sources': []}
        company_id, groups = requester_scope(request.env)
        headers = backend_headers(secret_key, request.env.user, company_id, groups)
        api_url = settings.api_url.rstrip('/')
        try:
            resp = get_from_backend(
                api_url, f"/api/v1/ask/jobs/{job_id}", headers, BACKEND_REPLY_TIMEOUT_SECONDS)
        except BackendError as error:
            _logger.exception("Backend unreachable: %s", error)
            return {'answer': _unavailable_message(), 'sources': []}
        if resp.status_code == 404:
            return {'answer': _("This answer is no longer available. Please ask the question again."), 'sources': []}
        if resp.status_code != 200:
            _logger.error("Backend HTTP error %s: %s", resp.status_code, resp.text)
            return {'answer': _unavailable_message(), 'sources': []}

        try:
            job = job_response_object(resp)
        except BackendInvalidResponse as error:
            _logger.error("Invalid backend job response: %s", error)
            return {'answer': _unavailable_message(), 'sources': []}

        question = job.get('question')
        elapsed_ms = job.get('elapsed_ms')
        status = job.get('status')
        if status == 'done':
            result = job.get('result')
            if not isinstance(result, dict):
                return {'answer': _unavailable_message(), 'sources': []}
            payload = _answer_payload(result, session_id)
            _log_exchange(
                question, payload.get('answer'), payload.get('session_id'), elapsed_ms,
                payload.get('sources', []),
                metadata={name: payload.get(name) for name in METADATA_FIELDS},
            )
            return payload
        if status == 'pending':
            timeout = settings.request_timeout
            if elapsed_ms <= timeout * 1000:
                return {'status': 'pending'}
            message = _(
                "The server did not answer within %(timeout)s s: the answer is too slow. "
                "Try again, or ask your admin to increase the timeout in the MIRO AI settings.",
                timeout=timeout,
            )
        elif status == 'error':
            error_status = job.get('error_status')
            if type(error_status) is not int:
                _logger.error("Backend failed job without a valid HTTP status.")
                error_status = 502
            _logger.error(
                "Backend job failed with HTTP %s: %s",
                error_status, job.get('error_detail', ''),
            )
            message = _unavailable_message()
        else:
            _logger.error("Backend returned unknown job status: %r", status)
            message = _unavailable_message()
        _log_exchange(question, message, session_id, elapsed_ms, state='error')
        return {'answer': message, 'sources': []}

    @http.route('/miro_ai/attach', type='json', auth='user', methods=['POST'])
    def attach(self, session_id=None, filename=None, content_base64=None, **kwargs):
        """Attach a file (base64) to the conversation: {'name', 'characters', 'truncated'} or {'error'}."""
        if not (session_id and filename and content_base64):
            return {'error': _("No file received.")}
        return _relay(f"/api/v1/sessions/{quote(session_id, safe='')}/attachments",
                      {"filename": filename, "content_base64": content_base64})

    @http.route('/miro_ai/detach', type='json', auth='user', methods=['POST'])
    def detach(self, session_id=None, name=None, **kwargs):
        if not (session_id and name):
            return {'error': _("No file received.")}
        return _relay(f"/api/v1/sessions/{quote(session_id, safe='')}/attachments/{quote(name, safe='')}", delete=True)

    @http.route('/miro_ai/transcribe', type='json', auth='user', methods=['POST'])
    def transcribe(self, audio_base64=None, **kwargs):
        """Text spoken in a recording (base64): {'text'} or {'error'}."""
        if not audio_base64:
            return {'error': _("No recording received.")}
        payload = {"audio_base64": audio_base64}
        language = request.env.context.get('lang') or request.env.user.lang
        if language:
            payload["language"] = language
        return _relay("/api/v1/transcriptions", payload)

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

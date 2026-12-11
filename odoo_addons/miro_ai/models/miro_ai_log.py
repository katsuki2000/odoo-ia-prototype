"""Private history of the MIRO AI requests: question, answer, sources, response time, requester.

A request is recorded as pending when the question is asked, answered by the cron "MIRO AI: answer the
questions" in a cron worker, and completed when its answer is ready, so that any Odoo worker can serve the poll.
"""
import logging
import threading
from datetime import timedelta, timezone
from odoo import _, models, fields, api
from odoo.osv.expression import OR

_logger = logging.getLogger(__name__)
MAX_SESSION_LIST_LIMIT = 1000
PURGE_BATCH_SIZE = 1000
UNFINISHED_STATES = ('pending', 'running')
# The answer ends before this share of the time limit of the cron pass: the rest covers the record of the answer
# and the other scheduled actions of the same pass.
ANSWER_PASS_SHARE = 0.8


def _answer_values(response):
    """What the history keeps of an engine response; the link to check is rebuilt under the reader's rights."""
    from ..engine.erp_data.tools.verify_link import verify_link

    return {
        'answer': response.answer,
        'state': 'error' if response.failed else 'success',
        'sources': [source.model_dump() for source in response.sources],
        'metadata': {
            'route': response.route,
            'confidence': response.confidence,
            'verify_link': verify_link([evidence.model_dump() for evidence in response.evidence_dossier]),
            'ocr_warning': bool(response.ocr_warning),
        },
    }


class MiroAiLog(models.Model):
    _name = 'miro.ai.log'
    _description = 'MIRO AI - Request History'
    _order = 'create_date desc, id desc'
    _rec_name = 'question'

    question = fields.Text(
        string='Question asked',
        required=True,
        readonly=True,
        help='Raw text of the question the user sent to the assistant.'
    )
    answer = fields.Text(
        string='Generated answer',
        readonly=True,
        help='Markdown answer returned by the assistant.'
    )
    user_id = fields.Many2one(
        'res.users',
        default=lambda self: self.env.user,
        required=True,
        readonly=True
    )
    company_id = fields.Many2one(
        'res.company',
        default=lambda self: self.env.company,
        required=True,
        readonly=True
    )
    session_id = fields.Char(
        string='Session ID',
        readonly=True,
        index=True,
        help='Unique identifier of the discussion session.'
    )
    response_time_ms = fields.Integer(
        string='Response time (ms)',
        readonly=True,
        help='Time taken to answer the question, in milliseconds.'
    )
    sources = fields.Json(
        readonly=True,
        help='List of the cited documents or ORM excerpts.'
    )
    sources_count = fields.Integer(
        string='Sources count',
        compute='_compute_sources_count',
        store=True,
        help='Number of documentary/code sources cited by the answer.'
    )
    metadata = fields.Json(
        readonly=True,
        help="Route, confidence, link to check in Odoo and scanned-document warning of the answer."
    )
    source_mode = fields.Char(
        string='Source',
        readonly=True,
        help='Source chosen for the question: the Odoo data or the documents.'
    )
    language = fields.Char(
        readonly=True,
        help='Language of the interface when the question was asked: the language of the answer and its messages.'
    )
    state = fields.Selection([
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('success', 'Success'),
        ('error', 'Error')
    ], string='Status', default='pending', readonly=True, index=True)

    @api.depends('sources')
    def _compute_sources_count(self):
        for rec in self:
            rec.sources_count = len(rec.sources) if isinstance(rec.sources, list) else 0

    @api.model
    def _start(self, question, session_id, company_id, source_mode, language):
        """Record a question to answer and return its id, then wake the cron that answers it."""
        log = self.sudo().create({
            'question': question,
            'user_id': self.env.user.id,
            'company_id': company_id,
            'session_id': session_id,
            'source_mode': source_mode,
            'language': language,
        })
        self._wake_answer_cron()
        return log.id

    @api.model
    def _wake_answer_cron(self):
        cron = self.env.ref('miro_ai.cron_miro_ai_answer', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()
        else:
            _logger.error("Miro AI: the scheduled action that answers the questions is missing; reinstall the module.")

    @api.model
    def _queue_is_full(self, max_pending):
        return self.sudo().search_count([('state', 'in', UNFINISHED_STATES)]) >= max_pending

    def _translate(self, text):
        """A fixed text of the engine in the language of the request (the msgids are exported from the engine)."""
        return _(text)

    def _unavailable_message(self):
        return _("The assistant is temporarily unavailable. Please try again in a moment; "
                 "if the problem persists, contact the administrator.")

    def _too_slow_message(self, timeout):
        return _(
            "The server did not answer within %(timeout)s s: the answer is too slow. "
            "Try again, or ask your admin to increase the timeout in the MIRO AI settings.",
            timeout=timeout,
        )

    def _expire_if_too_slow(self, timeout):
        """Report an unfinished request older than the timeout as too slow; True when it is (or was already) over."""
        self.ensure_one()
        if self.state in UNFINISHED_STATES and self._elapsed_ms() > timeout * 1000:
            self._finish(self._too_slow_message(timeout), state='error')
        return self.state not in UNFINISHED_STATES

    @api.model
    def _cron_answer_pending(self):
        """Answer the oldest pending question, committed as running first so that it is never answered twice."""
        auto_commit = not getattr(threading.current_thread(), 'testing', False)
        timeout = self.env['miro.ai.settings'].sudo().get_active_settings().request_timeout
        self._expire_abandoned(timeout)
        if auto_commit:
            self.env.cr.commit()
        while True:
            self.flush_model(['state'])
            self.env.cr.execute("""
                SELECT id FROM miro_ai_log WHERE state = 'pending'
                ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
            """)
            row = self.env.cr.fetchone()
            if not row:
                return
            log = self.sudo().browse(row[0])
            log = log.with_context(lang=log.language)
            if not log._expire_if_too_slow(timeout):
                break
            if auto_commit:
                self.env.cr.commit()
        log.write({'state': 'running'})
        if auto_commit:
            self.env.cr.commit()
        log._answer()
        if self.sudo().search_count([('state', '=', 'pending')]):
            self._wake_answer_cron()

    @api.model
    def _expire_abandoned(self, timeout):
        """Report as too slow the running questions older than the timeout, left by a stopped cron worker.

        Without it, a question nobody polls any more would count against the queue until the log retention.
        """
        cutoff = fields.Datetime.now() - timedelta(seconds=timeout)
        for log in self.sudo().search([('state', '=', 'running'), ('create_date', '<', cutoff)]):
            log.with_context(lang=log.language)._expire_if_too_slow(timeout)

    def _answer(self):
        """Answer the question under the identity, the company and the language of its requester."""
        from ..engine.config.runtime import RuntimeConfig
        from ..engine.config.settings import CHAT_HISTORY_MAX_MESSAGES
        from ..engine.core.deadline import DeadlineReached, bound_deadline
        from ..engine.core.graph.answer import answer_question
        from ..engine.core.messages import bound_translator
        from ..engine.document_rag.vectorstore.chunk_store import chunk_store_cursor

        self.ensure_one()
        requester = self.with_user(self.user_id)
        settings = self.env['miro.ai.settings'].sudo().get_active_settings()
        deadline = self._answer_deadline(settings.request_timeout)
        try:
            config = RuntimeConfig.from_settings(settings)
            history = requester._chat_history(self.session_id, CHAT_HISTORY_MAX_MESSAGES // 2)
            attachments = requester.env['miro.ai.attachment']._conversation_files(self.session_id)
            with chunk_store_cursor(self.env.cr), bound_translator(self._translate), bound_deadline(deadline):
                values = _answer_values(answer_question(
                    self.question, history, attachments, self.source_mode, self.user_id.id, self.company_id.id,
                    self.language, self.env.cr.dbname, config, self.user_id.tz))
        except DeadlineReached:
            _logger.info("Miro AI: the answer was stopped at its deadline")
            values = {'answer': self._too_slow_message(round(self._elapsed_ms() / 1000)), 'state': 'error'}
        except Exception:
            _logger.exception("Miro AI: the answer failed")
            values = {'answer': self._unavailable_message(), 'state': 'error'}
        self._finish(**values)

    def _answer_deadline(self, request_timeout):
        """When the answer must be over: the response time limit of the settings, counted from the question, or
        before the time limit of the cron pass when it comes first, so that Odoo never stops the pass."""
        from ..time_limit import cron_pass_deadline

        self.ensure_one()
        asked = self.create_date.replace(tzinfo=timezone.utc).timestamp()
        limits = [asked + request_timeout, cron_pass_deadline(ANSWER_PASS_SHARE)]
        return min(limit for limit in limits if limit is not None)

    def _finish(self, answer, sources=None, metadata=None, state='success'):
        """Complete the unfinished requests, elevated like their creation; a request already completed is left alone.

        Private, like every elevated method of the history: it must not be callable by RPC.
        """
        for log in self.sudo().filtered(lambda record: record.state in UNFINISHED_STATES):
            log.write({
                'state': state,
                'answer': answer,
                'sources': sources or [],
                'metadata': metadata or {},
                'response_time_ms': log._elapsed_ms(),
            })
            if state == 'success':
                self.env['miro.ai.attachment'].with_user(log.user_id)._mark_sent(log.session_id)

    def _elapsed_ms(self):
        self.ensure_one()
        return max(0, int((self.env.cr.now() - self.create_date).total_seconds() * 1000))

    def _displayed_answer(self):
        """The answer as the user reads it, with the warning when it relied on a scanned document."""
        self.ensure_one()
        if (self.metadata or {}).get('ocr_warning'):
            return f"{self.answer}\n\n" + _(
                "Warning: this information comes from a scanned document whose reading quality is limited.")
        return self.answer or ''

    @api.model
    def _chat_history(self, session_id, limit):
        """The last answered (question, answer) pairs of a conversation, oldest first."""
        logs = self.search(
            [('session_id', '=', session_id), ('state', '=', 'success')], order='create_date desc, id desc', limit=limit)
        return [(log.question, log.answer) for log in reversed(logs)]

    @api.model
    def get_sessions(self, limit=30):
        """
        List recent conversations visible to the current user. Grouping and counts stay in
        the ORM; record rules apply to both queries.
        """
        if type(limit) is not int or limit < 1:
            raise ValueError('limit must be a positive integer.')
        limit = min(limit, MAX_SESSION_LIST_LIMIT)
        groups = self.read_group(
            [('session_id', '!=', False)],
            ['session_id', 'create_date:max'],
            ['session_id'],
            limit=limit,
            orderby='create_date desc',
        )
        if not groups:
            return []

        latest_domains = []
        valid_groups = []
        for group in groups:
            session_id = group.get('session_id')
            create_date = group.get('create_date')
            if not session_id or not create_date:
                _logger.warning("miro.ai.log: read_group returned an incomplete session group")
                continue
            valid_groups.append(group)
            latest_domains.append([
                ('session_id', '=', session_id),
                ('create_date', '=', create_date),
            ])
        if not latest_domains:
            return []
        latest_logs = self.search(OR(latest_domains), order='create_date desc, id desc')
        latest_by_session = {}
        for log in latest_logs:
            latest_by_session.setdefault(log.session_id, log)

        sessions = []
        for group in valid_groups:
            session_id = group.get('session_id')
            latest = latest_by_session.get(session_id)
            if not latest:
                continue
            create_date = group.get('create_date')
            sessions.append({
                'session_id': session_id,
                'preview': (latest.question or '')[:120],
                'last_activity': create_date.isoformat() if create_date else None,
                'message_count': group.get('session_id_count', group.get('__count', 0)),
            })
        return sessions

    @api.model
    def get_session_history(self, session_id):
        """Rebuild the full history of a session as an ordered list of question/answer turns (not elevated, like get_sessions)."""
        if not session_id:
            return []
        logs = self.search(
            [('session_id', '=', session_id), ('state', 'not in', UNFINISHED_STATES)], order='create_date asc')
        history = []
        for log in logs:
            metadata = log.metadata or {}
            history.append({
                'question': log.question,
                'answer': log._displayed_answer(),
                'sources': log.sources or [],
                'state': log.state,
                'create_date': log.create_date.isoformat() if log.create_date else None,
                'route': metadata.get('route'),
                'confidence': metadata.get('confidence'),
                'verify_link': metadata.get('verify_link'),
            })
        return history

    @api.autovacuum
    def _gc_old_trace_files(self):
        """Delete the reasoning trace files older than the log retention: they hold business data too."""
        from ..engine.core.session.reasoning_trace_logger import prune_trace_files

        prune_trace_files(self.env['miro.ai.settings'].sudo().get_active_settings().log_retention_days)

    @api.autovacuum
    def _gc_old_logs(self):
        """Delete requests older than the configured retention (daily, by Odoo's autovacuum)."""
        days = self.env['miro.ai.settings'].sudo().get_active_settings().log_retention_days
        cutoff = fields.Datetime.now() - timedelta(days=days)
        logs = self.sudo()
        while True:
            batch = logs.search([('create_date', '<', cutoff)], limit=PURGE_BATCH_SIZE)
            if not batch:
                return
            batch.unlink()

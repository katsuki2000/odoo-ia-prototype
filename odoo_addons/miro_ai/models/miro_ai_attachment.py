"""Files attached to a conversation: the text of a document or the data URL of an image, kept for the answers of that conversation."""
from datetime import timedelta
from odoo import api, fields, models

from ..engine.config.settings import ATTACHMENT_MAX_PER_SESSION
from ..engine.document_rag.attachments.store import Attachment, AttachmentLimitReached


class MiroAiAttachment(models.Model):
    _name = 'miro.ai.attachment'
    _description = 'MIRO AI - Conversation attachment'
    _order = 'id'

    user_id = fields.Many2one(
        'res.users',
        default=lambda self: self.env.user,
        required=True,
        readonly=True,
        index=True,
        ondelete='cascade'
    )
    session_id = fields.Char(string='Session ID', required=True, readonly=True, index=True)
    name = fields.Char(string='File name', required=True, readonly=True)
    text = fields.Text(readonly=True, help='Text read from the document.')
    image_url = fields.Text(string='Image', readonly=True, help='Data URL of the attached image.')
    sent = fields.Boolean(
        string='Already sent',
        readonly=True,
        help='The file went with an answered question: it is only recalled afterwards.'
    )

    _sql_constraints = [
        ('user_session_name_unique', 'UNIQUE(user_id, session_id, name)',
         'A file name is attached only once to a conversation.'),
    ]

    def _session_records(self, session_id):
        return self.sudo().search([('user_id', '=', self.env.user.id), ('session_id', '=', session_id)])

    @api.model
    def _attach(self, session_id, name, text='', image_url=''):
        """Attach a file to the conversation of the current user; a name already attached is replaced. Elevated: users cannot write."""
        files = self._session_records(session_id)
        attachment = files.filtered(lambda record: record.name == name)
        values = {'text': text, 'image_url': image_url, 'sent': False}
        if attachment:
            attachment.write(values)
        elif len(files) >= ATTACHMENT_MAX_PER_SESSION:
            raise AttachmentLimitReached(name)
        else:
            self.sudo().create({'user_id': self.env.user.id, 'session_id': session_id, 'name': name, **values})

    @api.model
    def _detach(self, session_id, name):
        self._session_records(session_id).filtered(lambda record: record.name == name).unlink()

    @api.model
    def _conversation_files(self, session_id):
        """The files of the conversation as (name, Attachment) pairs, for the engine."""
        return [
            (record.name, Attachment(record.text or '', record.image_url or '', not record.sent))
            for record in self._session_records(session_id)
        ]

    @api.model
    def _mark_sent(self, session_id):
        """Record that the files went with an answered question."""
        self._session_records(session_id).write({'sent': True})

    @api.autovacuum
    def _gc_old_attachments(self):
        """Delete the files older than the log retention (daily, by Odoo's autovacuum)."""
        days = self.env['miro.ai.settings'].sudo().get_active_settings().log_retention_days
        self.sudo().search([('create_date', '<', fields.Datetime.now() - timedelta(days=days))]).unlink()

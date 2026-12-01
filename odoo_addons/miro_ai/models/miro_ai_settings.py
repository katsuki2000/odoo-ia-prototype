"""Configuration model of the MIRO AI assistant: response time limit, log retention and Drive corpus."""
from odoo import _, models, fields, api
from odoo.exceptions import UserError

DEFAULT_LOG_RETENTION_DAYS = 7


class MiroAiSettings(models.Model):
    _name = 'miro.ai.settings'
    _description = 'MIRO AI - Settings and Configuration'

    name = fields.Char(
        string='Configuration name',
        required=True,
        default='Main MIRO AI configuration'
    )
    request_timeout = fields.Integer(
        string='Maximum response time (s)',
        required=True,
        default=120,
        help='Maximum time to wait for the answer to a question. '
             'Beyond it, the question is reported as too slow.'
    )
    log_retention_days = fields.Integer(
        string='Log retention (days)',
        required=True,
        default=DEFAULT_LOG_RETENTION_DAYS,
        help='Requests older than this are deleted automatically every day, '
             'from the users\' history.'
    )

    drive_folder_ids = fields.Char(
        string='Google Drive folder IDs',
        help='Comma-separated IDs of the folders to index, subfolders included. Empty: no synchronization.'
    )
    drive_approved_for_rag = fields.Boolean(
        string='Readable by all assistant users',
        help='Confirms that every user of the assistant may read the documents of these folders. '
             'Nothing is synchronized until checked.'
    )

    _sql_constraints = [
        ('request_timeout_min', 'CHECK(request_timeout >= 10)',
         'The maximum response time must be at least 10 seconds.'),
        ('log_retention_days_min', 'CHECK(log_retention_days >= 1)',
         'The retention period must be at least 1 day.'),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        if len(vals_list) > 1 or self.sudo().search_count([]):
            raise UserError(_("MIRO AI has a single configuration: edit the existing one."))
        return super().create(vals_list)

    @api.model
    def get_active_settings(self):
        """Return the instance configuration, creating the default one when none exists."""
        return self.search([], limit=1) or self.create({})

    @api.model
    def action_open_settings(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _("MIRO AI Settings"),
            'res_model': self._name,
            'res_id': self.get_active_settings().id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

"""Configuration model of the MIRO AI assistant: inference server, response time limit, log retention and Drive corpus."""
from odoo import _, models, fields, api
from odoo.exceptions import AccessError, UserError

DEFAULT_LOG_RETENTION_DAYS = 7
LLM_API_KEY_PARAMETER = 'miro_ai.llm_api_key'
# Where the questions and the data read for them are sent: a MIRO AI administrator alone must not redirect them.
SYSTEM_GROUP = 'base.group_system'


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

    inference_host = fields.Char(
        groups=SYSTEM_GROUP,
        string='Inference server',
        help='Address of the Ollama or vLLM server used for embeddings and, unless an answer model endpoint is set, '
             'for answers, for example http://inference-server:11434 (no path). '
             'Empty: the documents cannot be indexed or searched.'
    )
    llm_base_url = fields.Char(
        groups=SYSTEM_GROUP,
        string='Answer model endpoint',
        help='Base URL, with its path, of an OpenAI-compatible endpoint (vLLM, a hosted provider...) that answers the '
             'questions instead of the inference server, for example https://api.example.com/v1. '
             'Embeddings stay on the inference server.'
    )
    llm_api_key = fields.Char(
        groups=SYSTEM_GROUP,
        string='Answer model API key',
        compute='_compute_llm_api_key',
        inverse='_inverse_llm_api_key',
        help='API key sent to the answer model endpoint. Write-only: a key entered here replaces the current one and '
             'is never shown again, not even to the assistant. It is stored in the system parameters of the database, '
             'so it is in the backups: use a key limited to this usage. None: the LLM_API_KEY variable of the server.'
    )
    llm_api_key_set = fields.Boolean(string='API key saved', compute='_compute_llm_api_key', groups=SYSTEM_GROUP)
    llm_model = fields.Char(
        string='Answer model',
        help='Name of the model on the endpoint above or on the inference server. Empty: the default model of the addon.'
    )
    send_reasoning_effort = fields.Boolean(
        string='Send the reasoning level',
        default=True,
        help='The assistant asks the model to reason little or not at all for the simple steps. '
             'Untick it when the endpoint refuses this setting (error "Thinking budget is not supported", '
             'for example Gemma on the Gemini API): the model then reasons as it does by default.'
    )
    reasoning_trace_enabled = fields.Boolean(
        string='Reasoning trace',
        default=False,
        help='Writes the question preview, the tool arguments and the result excerpts of each answer, which hold '
             'business data, to one file per day in the reasoning_trace folder of the miro_ai data folder '
             '(~/.local/share/miro_ai by default), for diagnostics. The files are deleted after the log retention.'
    )

    drive_folder_ids = fields.Char(
        string='Google Drive folder IDs',
        help='Comma-separated IDs of the folders to index, subfolders included. Empty: no synchronization.'
    )
    drive_credentials_file = fields.Char(
        string='Google credentials file',
        help='Absolute path, on the Odoo server, of the read-only service account file (JSON) used to read '
             'the folders. Empty: the credentials of the server environment.'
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
        ('inference_host_format', "CHECK(inference_host IS NULL OR inference_host ~ '^https?://[^\\s/]+$')",
         'The inference server must be an address such as http://host:11434, without a path.'),
        ('llm_base_url_format', "CHECK(llm_base_url IS NULL OR llm_base_url ~ '^https?://[^\\s]+$')",
         'The answer model endpoint must be a URL starting with http:// or https://.'),
    ]

    def _llm_api_key(self):
        return self.env['ir.config_parameter'].sudo().get_param(LLM_API_KEY_PARAMETER, '')

    def _compute_llm_api_key(self):
        saved = bool(self._llm_api_key())
        for settings in self:
            settings.llm_api_key = False
            settings.llm_api_key_set = saved

    def _inverse_llm_api_key(self):
        for settings in self:
            if settings.llm_api_key:
                self.env['ir.config_parameter'].sudo().set_param(LLM_API_KEY_PARAMETER, settings.llm_api_key)

    def action_clear_llm_api_key(self):
        if not self.env.user.has_group(SYSTEM_GROUP):
            raise AccessError(_("Only the Odoo administrators may remove the API key."))
        self.env['ir.config_parameter'].sudo().set_param(LLM_API_KEY_PARAMETER, False)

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

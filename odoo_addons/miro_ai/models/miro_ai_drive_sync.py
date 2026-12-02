"""Scheduled synchronization of the approved Google Drive documents into the vector store."""
from odoo import api, models

from ..engine.config.google_drive import GoogleDriveSettings
from ..engine.config.runtime import RuntimeConfig, runtime_config
from ..engine.document_rag.ingestion.google_drive_job import synchronize_drive


class MiroAiDriveSync(models.AbstractModel):
    _name = 'miro.ai.drive.sync'
    _description = 'MIRO AI - Google Drive synchronization'

    @api.model
    def _cron_synchronize(self):
        config = self.env['miro.ai.settings'].get_active_settings()
        drive = GoogleDriveSettings.from_text(
            config.drive_folder_ids, config.drive_approved_for_rag, config.drive_credentials_file)
        with runtime_config(RuntimeConfig.from_settings(config)):
            synchronize_drive(drive)

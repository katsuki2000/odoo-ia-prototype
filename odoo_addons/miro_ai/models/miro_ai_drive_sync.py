"""Scheduled synchronization of the approved Google Drive documents into the passage store."""
import threading

from odoo import api, models

from ..engine.config.google_drive import GoogleDriveSettings
from ..engine.config.runtime import RuntimeConfig, runtime_config
from ..engine.document_rag.ingestion.google_drive_job import synchronize_drive
from ..engine.document_rag.vectorstore.chunk_store import chunk_store_cursor


class MiroAiDriveSync(models.AbstractModel):
    _name = 'miro.ai.drive.sync'
    _description = 'MIRO AI - Google Drive synchronization'

    @api.model
    def _cron_synchronize(self):
        config = self.env['miro.ai.settings'].get_active_settings()
        drive = GoogleDriveSettings.from_text(
            config.drive_folder_ids, config.drive_approved_for_rag, config.drive_credentials_file)
        testing = getattr(threading.current_thread(), 'testing', False)
        with runtime_config(RuntimeConfig.from_settings(config)), chunk_store_cursor(self.env.cr):
            synchronize_drive(drive, checkpoint=None if testing else self.env.cr.commit)

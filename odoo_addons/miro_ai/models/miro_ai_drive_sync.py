"""Scheduled synchronization of the approved Google Drive documents into the vector store."""
from odoo import api, models

from ..engine.document_rag.ingestion.google_drive_job import synchronize_drive


class MiroAiDriveSync(models.AbstractModel):
    _name = 'miro.ai.drive.sync'
    _description = 'MIRO AI - Google Drive synchronization'

    @api.model
    def _cron_synchronize(self):
        synchronize_drive()

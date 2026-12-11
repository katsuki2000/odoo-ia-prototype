"""Scheduled synchronization of the approved Google Drive documents into the passage store."""
import logging
import threading

from odoo import api, models

from ..engine.config.google_drive import GoogleDriveSettings
from ..engine.config.runtime import RuntimeConfig, runtime_config
from ..engine.core.deadline import DeadlineReached, bound_deadline
from ..engine.document_rag.ingestion.google_drive_job import synchronize_drive
from ..engine.document_rag.ingestion.pdf_loader import prune_ocr_cache
from ..engine.document_rag.vectorstore.chunk_store import chunk_store_cursor
from ..time_limit import cron_pass_deadline

_logger = logging.getLogger(__name__)

# No new document or batch starts past half of the time limit of the cron pass; the rest covers the step in progress
# and the other scheduled actions of the same pass.
NEW_WORK_SHARE = 0.5
# Every network call and OCR page ends before this share of the limit, even a step that started late.
HARD_STOP_SHARE = 0.85


class MiroAiDriveSync(models.AbstractModel):
    _name = 'miro.ai.drive.sync'
    _description = 'MIRO AI - Google Drive synchronization'

    @api.model
    def _cron_synchronize(self):
        config = self.env['miro.ai.settings'].get_active_settings()
        drive = GoogleDriveSettings.from_text(
            config.drive_folder_ids, config.drive_approved_for_rag, config.drive_credentials_file)
        testing = getattr(threading.current_thread(), 'testing', False)
        try:
            with runtime_config(RuntimeConfig.from_settings(config)), chunk_store_cursor(self.env.cr), \
                    bound_deadline(cron_pass_deadline(HARD_STOP_SHARE)):
                result = synchronize_drive(
                    drive, checkpoint=None if testing else self.env.cr.commit,
                    deadline=cron_pass_deadline(NEW_WORK_SHARE))
        except DeadlineReached:
            _logger.info("Drive synchronization: time of the pass spent, the next pass goes on.")
            result = {'status': 'interrupted'}
        if result and result.get('status') == 'interrupted':
            # Go on at the next pass of the cron threads rather than at the next interval.
            self.env.ref('miro_ai.cron_miro_ai_drive_sync').sudo()._trigger()

    @api.autovacuum
    def _gc_ocr_cache(self):
        """Delete the pages read of scanned PDFs whose OCR was left unfinished: they hold document text too."""
        prune_ocr_cache(self.env['miro.ai.settings'].sudo().get_active_settings().log_retention_days)

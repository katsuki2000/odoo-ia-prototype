"""One Drive synchronization pass, run by the scheduled action of the addon."""

import logging

from ...config.google_drive import GoogleDriveSettings
from .google_drive_sync import configured_synchronizer, drive_sync_lock
from .logging_utils import write_ingestion_event
from .periodic import failure_report
from ..vectorstore.chroma_manager import ChromaManager

logger = logging.getLogger(__name__)

DRIVE_SYNC = "drive_sync"
CHANGE_KEYS = ("added", "updated", "chunks_deleted")


def synchronize_drive() -> dict | None:
    """Synchronize the approved Drive folders into the index; None when no corpus is approved."""
    settings = GoogleDriveSettings.current()
    if not settings.folder_ids or not settings.approved_for_rag:
        logger.debug("Drive synchronization off: set GOOGLE_DRIVE_FOLDER_IDS and GOOGLE_DRIVE_APPROVED_FOR_RAG=true.")
        return None
    manager = ChromaManager()
    try:
        with drive_sync_lock(manager):
            result = configured_synchronizer(settings, manager)()
    except Exception as error:
        result = failure_report(error)
    complete = result.get("status") == "complete"
    (logger.info if complete else logger.warning)("Drive synchronization: %s", result)
    if not complete or any(result.get(key) for key in CHANGE_KEYS):
        write_ingestion_event(event_type=DRIVE_SYNC, result=result, status="success" if complete else "error")
    return result

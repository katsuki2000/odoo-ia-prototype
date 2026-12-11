"""One Drive synchronization pass, run by the scheduled action of the addon."""

import logging

from ...config.google_drive import GoogleDriveSettings
from .google_drive_sync import configured_synchronizer
from .logging_utils import write_ingestion_event
from ..vectorstore.chunk_store import current_store

logger = logging.getLogger(__name__)

DRIVE_SYNC = "drive_sync"
CHANGE_KEYS = ("added", "updated", "chunks_deleted")
MAX_ERROR_MESSAGE_LENGTH = 200


def failure_report(error):
    report = {"status": "failed", "error_type": type(error).__name__}
    message = str(error)[:MAX_ERROR_MESSAGE_LENGTH]
    if message:
        report["error"] = message
    return report


def synchronize_drive(settings: GoogleDriveSettings, checkpoint=None, deadline=None) -> dict | None:
    """Synchronize the approved Drive folders into the passage store; None when no corpus is approved.

    An interrupted pass (deadline reached) is not a failure: the next pass goes on from where it stopped.
    """
    if not settings.folder_ids or not settings.approved_for_rag:
        logger.debug("Drive synchronization off: set the folders and their approval in the MIRO AI settings.")
        return None
    try:
        result = configured_synchronizer(settings, current_store(), checkpoint, deadline)()
    except Exception as error:
        result = failure_report(error)
    complete = result.get("status") == "complete"
    succeeded = complete or result.get("status") == "interrupted"
    (logger.info if succeeded else logger.warning)("Drive synchronization: %s", result)
    if not complete or any(result.get(key) for key in CHANGE_KEYS):
        write_ingestion_event(event_type=DRIVE_SYNC, result=result, status="success" if succeeded else "error")
    return result

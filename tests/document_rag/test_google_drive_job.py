"""One Drive synchronization pass: configuration gate, success, quiet pass and failure."""

from unittest.mock import patch

import pytest

from engine.config.google_drive import GoogleDriveSettings
from engine.document_rag.ingestion.google_drive_job import DRIVE_SYNC, synchronize_drive

JOB = "engine.document_rag.ingestion.google_drive_job"
CONFIGURED = GoogleDriveSettings(folder_ids=("folder",), approved_for_rag=True)


def _run(synchronizer, settings=CONFIGURED):
    with (
        patch(f"{JOB}.current_store"),
        patch(f"{JOB}.configured_synchronizer", return_value=synchronizer) as build,
        patch(f"{JOB}.write_ingestion_event") as write,
    ):
        return synchronize_drive(settings), build, write


@pytest.mark.parametrize("settings", [
    GoogleDriveSettings(),
    GoogleDriveSettings(folder_ids=("folder",), approved_for_rag=False),
])
def test_nothing_is_synchronized_unless_configured_and_approved(settings):
    result, build, write = _run(lambda: pytest.fail("synchronized"), settings)

    assert result is None
    build.assert_not_called()
    write.assert_not_called()


def test_a_synchronization_with_changes_is_written():
    outcome = {"status": "complete", "added": ["file"], "chunks_added": 3}

    result, build, write = _run(lambda: outcome)

    assert result == outcome
    assert build.call_args.args[0] == CONFIGURED
    write.assert_called_once_with(event_type=DRIVE_SYNC, result=outcome, status="success")


def test_nothing_is_written_when_nothing_changed():
    outcome = {"status": "complete", "added": [], "updated": [], "skipped": ["file"], "failed": {},
               "chunks_added": 0, "chunks_deleted": 0}

    result, _, write = _run(lambda: outcome)

    assert result == outcome
    write.assert_not_called()


def test_an_interrupted_pass_is_not_an_error():
    outcome = {"status": "interrupted", "interrupted": True, "added": ["file"], "failed": {}}

    result, _, write = _run(lambda: outcome)

    assert result == outcome
    write.assert_called_once_with(event_type=DRIVE_SYNC, result=outcome, status="success")


def test_a_failure_is_reported_and_written_as_an_error():
    def fail():
        raise TimeoutError

    result, _, write = _run(fail)

    failure = {"status": "failed", "error_type": "TimeoutError"}
    assert result == failure
    write.assert_called_once_with(event_type=DRIVE_SYNC, result=failure, status="error")


def test_the_folder_list_is_trimmed_and_deduplicated():
    settings = GoogleDriveSettings.from_text(" a, b ,,a ", True)

    assert settings.folder_ids == ("a", "b")
    assert settings.approved_for_rag is True
    assert GoogleDriveSettings.from_text(False, False) == GoogleDriveSettings()


def test_the_credentials_file_is_trimmed():
    assert GoogleDriveSettings.from_text("a", True, " /srv/miro/drive.json ").credentials_file == "/srv/miro/drive.json"

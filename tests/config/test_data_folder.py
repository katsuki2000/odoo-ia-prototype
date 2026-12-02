import json
from pathlib import Path

from engine.config import settings
from engine.document_rag.ingestion import logging_utils

ADDON = Path(__file__).resolve().parents[2] / "odoo_addons" / "miro_ai"


def test_the_files_written_by_the_addon_live_outside_its_folder():
    for path in (settings.REASONING_TRACE_DIR, settings.LEGACY_REASONING_TRACE_PATH, settings.INGESTION_LOG_PATH, Path(settings.CHROMA_PATH)):
        assert ADDON not in path.resolve().parents


def test_an_ingestion_event_is_appended_to_the_log_of_the_data_folder(monkeypatch, tmp_path):
    log = tmp_path / "miro_ai" / "ingestion.log"
    monkeypatch.setattr(logging_utils, "INGESTION_LOG_PATH", log)
    logging_utils.write_ingestion_event("sync", {"chunks_added": 2})
    assert json.loads(log.read_text(encoding="utf-8"))["chunks_added"] == 2


def test_the_reasoning_trace_is_off_unless_enabled(monkeypatch):
    import importlib

    import dotenv

    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.delenv("REASONING_TRACE_ENABLED", raising=False)
    try:
        assert importlib.reload(settings).REASONING_TRACE_ENABLED is False
    finally:
        importlib.reload(settings)

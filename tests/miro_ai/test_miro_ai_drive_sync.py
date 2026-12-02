from pathlib import Path
from xml.etree import ElementTree

ADDON = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai"


def _cron(record_id="cron_miro_ai_drive_sync"):
    root = ElementTree.parse(ADDON / "data/miro_ai_cron.xml").getroot()
    record = root.find(f"record[@id='{record_id}']")
    return {field.get("name"): field.get("ref") or field.text for field in record}


def test_the_scheduled_action_runs_the_synchronization_method_of_its_model():
    cron = _cron()
    source = (ADDON / "models/miro_ai_drive_sync.py").read_text(encoding="utf-8")
    assert cron["model_id"] == "model_miro_ai_drive_sync"
    assert "_name = 'miro.ai.drive.sync'" in source
    assert cron["code"] == "model._cron_synchronize()" and "def _cron_synchronize" in source


def test_the_synchronization_runs_every_five_minutes():
    cron = _cron()
    assert (cron["interval_number"], cron["interval_type"], cron["numbercall"]) == ("5", "minutes", "-1")


def test_the_scheduled_action_is_loaded_by_the_manifest():
    manifest = (ADDON / "__manifest__.py").read_text(encoding="utf-8")
    assert "'data/miro_ai_cron.xml'" in manifest


def test_the_synchronization_reads_the_corpus_from_the_addon_settings():
    source = (ADDON / "models/miro_ai_drive_sync.py").read_text(encoding="utf-8")
    assert "config.drive_folder_ids, config.drive_approved_for_rag, config.drive_credentials_file" in source
    assert "runtime_config(RuntimeConfig.from_settings(config))" in source


def test_the_questions_are_answered_by_a_cron_of_the_history_woken_up_by_each_question():
    cron = _cron("cron_miro_ai_answer")
    source = (ADDON / "models/miro_ai_log.py").read_text(encoding="utf-8")
    assert (cron["model_id"], cron["code"], cron["user_id"]) == (
        "model_miro_ai_log", "model._cron_answer_pending()", "base.user_root")
    assert "def _cron_answer_pending" in source and "'miro_ai.cron_miro_ai_answer'" in source

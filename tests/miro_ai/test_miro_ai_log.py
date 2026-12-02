import ast
import importlib.util
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "odoo_addons/miro_ai/models/miro_ai_log.py"


@pytest.fixture
def log_module(monkeypatch):
    odoo = types.ModuleType("odoo")
    odoo._ = lambda message: message
    odoo.models = types.SimpleNamespace(Model=object)
    odoo.fields = MagicMock()
    odoo.api = types.SimpleNamespace(
        depends=lambda *args: lambda method: method,
        model=lambda method: method,
        autovacuum=lambda method: method,
    )
    odoo_osv = types.ModuleType("odoo.osv")
    expression = types.ModuleType("odoo.osv.expression")
    expression.OR = lambda domains: domains
    monkeypatch.setitem(sys.modules, "odoo", odoo)
    monkeypatch.setitem(sys.modules, "odoo.osv", odoo_osv)
    monkeypatch.setitem(sys.modules, "odoo.osv.expression", expression)
    spec = importlib.util.spec_from_file_location("miro_ai_log_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _history(log_module, **values):
    record = types.SimpleNamespace(
        question="Question", answer="Answer", state="success", create_date=None, sources=None, metadata=None)
    record.__dict__.update(values)
    record._displayed_answer = lambda: record.answer
    [turn] = log_module.MiroAiLog.get_session_history(types.SimpleNamespace(search=lambda domain, order: [record]), "s")
    return turn


def test_sources_count_handles_missing_and_unexpected_values(log_module):
    records = [types.SimpleNamespace(sources=value) for value in ([1, 2], {"unexpected": True}, None)]

    log_module.MiroAiLog._compute_sources_count(records)

    assert [record.sources_count for record in records] == [2, 0, 0]


def test_history_returns_the_stored_verify_link(log_module):
    link = {"model": "product.template", "domain": [["sale_ok", "=", True]]}

    turn = _history(log_module, metadata={"route": "system", "confidence": 0.9, "verify_link": link})

    assert (turn["verify_link"], turn["route"], turn["sources"]) == (link, "system", [])


def test_history_of_a_record_without_metadata_has_no_link(log_module):
    turn = _history(log_module)

    assert (turn["verify_link"], turn["route"], turn["confidence"]) == (None, None, None)


@pytest.mark.parametrize("metadata, warned", [({"ocr_warning": True}, True), ({}, False), (None, False)])
def test_the_scanned_document_warning_follows_the_answer(log_module, metadata, warned):
    log_module._ = lambda message: message
    record = types.SimpleNamespace(answer="Answer", metadata=metadata, ensure_one=lambda: None)

    assert ("scanned document" in log_module.MiroAiLog._displayed_answer(record)) is warned


@pytest.mark.parametrize("file_name", ["miro_ai_log.py", "miro_ai_attachment.py"])
def test_no_elevated_method_of_a_user_record_can_be_called_by_rpc(file_name):
    tree = ast.parse((MODULE_PATH.parent / file_name).read_text(encoding="utf-8"))
    elevated = [
        method.name for method in ast.walk(tree) if isinstance(method, ast.FunctionDef)
        and any(isinstance(node, ast.Attribute) and node.attr in ("sudo", "_session_records") for node in ast.walk(method))
    ]
    assert elevated and all(name.startswith("_") for name in elevated)


def test_sessions_are_grouped_and_fetch_the_latest_preview(log_module):
    recent = datetime(2026, 10, 29, 10, 0)
    older = datetime(2026, 10, 28, 10, 0)
    groups = [
        {
            "session_id": "recent",
            "create_date": recent,
            "session_id_count": 4,
        },
        {
            "session_id": "older",
            "create_date": older,
            "session_id_count": 2,
        },
    ]
    latest_logs = [
        types.SimpleNamespace(session_id="older", question="Older question", create_date=older),
        types.SimpleNamespace(session_id="recent", question="Recent question", create_date=recent),
    ]
    model = types.SimpleNamespace(
        read_group=lambda domain, fields, groupby, **kwargs: groups,
        search=lambda domain, order: latest_logs,
    )

    sessions = log_module.MiroAiLog.get_sessions(model, limit=2)

    assert [session["session_id"] for session in sessions] == ["recent", "older"]
    assert [session["preview"] for session in sessions] == ["Recent question", "Older question"]
    assert [session["message_count"] for session in sessions] == [4, 2]


def test_sessions_reject_invalid_limits_and_cap_large_requests(log_module):
    calls = []
    model = types.SimpleNamespace(
        read_group=lambda domain, fields, groupby, **kwargs: calls.append(kwargs) or [],
    )

    with pytest.raises(ValueError):
        log_module.MiroAiLog.get_sessions(model, limit=0)

    log_module.MiroAiLog.get_sessions(model, limit=5000)
    assert calls[0]["limit"] == log_module.MAX_SESSION_LIST_LIMIT


def test_sessions_skip_incomplete_group_results(log_module):
    model = types.SimpleNamespace(
        read_group=lambda domain, fields, groupby, **kwargs: [
            {"session_id": False, "create_date": None},
        ],
    )

    assert log_module.MiroAiLog.get_sessions(model) == []


class _PurgeBatch:
    def __init__(self, count):
        self.count = count
        self.unlinked = False

    def __bool__(self):
        return self.count > 0

    def unlink(self):
        self.unlinked = True


def _purge_model(log_module, retention_days, batches):
    now = datetime(2026, 11, 12, 10, 0, 0)
    log_module.fields.Datetime.now.return_value = now
    searches = []
    remaining = list(batches)

    def search(domain, limit=None):
        searches.append((domain, limit))
        return remaining.pop(0)

    elevated = types.SimpleNamespace(search=search)
    settings = types.SimpleNamespace(log_retention_days=retention_days)
    settings_model = types.SimpleNamespace(
        sudo=lambda: types.SimpleNamespace(get_active_settings=lambda: settings)
    )
    model = types.SimpleNamespace(env={"miro.ai.settings": settings_model}, sudo=lambda: elevated)
    return model, now, searches


def test_gc_old_logs_deletes_everything_older_than_the_retention_in_batches(log_module):
    first, second, empty = _PurgeBatch(1000), _PurgeBatch(3), _PurgeBatch(0)
    model, now, searches = _purge_model(log_module, 30, [first, second, empty])

    log_module.MiroAiLog._gc_old_logs(model)

    cutoff = now - timedelta(days=30)
    assert searches == [([("create_date", "<", cutoff)], 1000)] * 3
    assert (first.unlinked, second.unlinked, empty.unlinked) == (True, True, False)


def test_gc_old_logs_with_nothing_old_deletes_nothing(log_module):
    empty = _PurgeBatch(0)
    model, _, searches = _purge_model(log_module, 90, [empty])

    log_module.MiroAiLog._gc_old_logs(model)

    assert len(searches) == 1 and not empty.unlinked

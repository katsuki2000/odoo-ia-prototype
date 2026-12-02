import datetime
import os
from unittest.mock import MagicMock

import pytest

from engine.core.session import reasoning_trace_logger as module
from engine.core.session.reasoning_trace_logger import ReasoningTraceLogger, finish_branch, prune_trace_files


@pytest.fixture
def default_path(tmp_path, monkeypatch):
    folder = tmp_path / "captures" / "reasoning_trace"
    monkeypatch.setattr(module, "REASONING_TRACE_DIR", folder)
    monkeypatch.setattr(module, "LEGACY_REASONING_TRACE_PATH", tmp_path / "captures" / "reasoning_trace.jsonl")
    return folder / "reasoning_trace-x.jsonl"


def _log_one_hop(logger):
    logger.log_hop("t1", 1, "search_read", {"model": "res.partner"}, "obs", 1.0)


def test_nothing_is_written_by_default(default_path, monkeypatch):
    monkeypatch.setattr(module, "REASONING_TRACE_ENABLED", False)
    logger = ReasoningTraceLogger()
    _log_one_hop(logger)
    assert not default_path.parent.exists()
    assert logger.read_recent() == []


def test_setting_turns_the_default_file_on(default_path, monkeypatch):
    monkeypatch.setattr(module, "REASONING_TRACE_ENABLED", True)
    logger = ReasoningTraceLogger()
    _log_one_hop(logger)
    assert [record["tool_name"] for record in logger.read_recent()] == ["search_read"]


def test_the_default_file_is_the_file_of_the_day(default_path, monkeypatch):
    monkeypatch.setattr(module, "REASONING_TRACE_ENABLED", True)
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    _log_one_hop(ReasoningTraceLogger())
    assert [path.name for path in default_path.parent.iterdir()] == [f"reasoning_trace-{today}.jsonl"]


def test_the_records_of_every_day_are_read_back(default_path, monkeypatch):
    monkeypatch.setattr(module, "REASONING_TRACE_ENABLED", True)
    default_path.parent.mkdir(parents=True)
    (default_path.parent / "reasoning_trace-2026-01-01.jsonl").write_text('{"trace_id": "t1", "tool_name": "old"}\n')
    _log_one_hop(ReasoningTraceLogger())
    assert [record["tool_name"] for record in ReasoningTraceLogger().read_trace("t1")] == ["old", "search_read"]


def test_the_files_older_than_the_retention_are_deleted(default_path):
    folder = default_path.parent
    folder.mkdir(parents=True)
    names = ["reasoning_trace-2026-11-24.jsonl", "reasoning_trace-2026-11-25.jsonl", "reasoning_trace-2026-12-02.jsonl",
             "reasoning_trace-notadate.jsonl", "other.jsonl"]
    for name in names:
        (folder / name).write_text("{}\n")

    assert prune_trace_files(7, today=datetime.date(2026, 12, 2)) == 1
    assert sorted(path.name for path in folder.iterdir()) == sorted(names[1:])


@pytest.mark.parametrize("age_days, kept", [(8, False), (3, True)])
def test_the_legacy_single_file_is_deleted_once_older_than_the_retention(default_path, age_days, kept):
    legacy = default_path.parent.parent / "reasoning_trace.jsonl"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("{}\n")
    modified = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=age_days)
    os.utime(legacy, (modified.timestamp(), modified.timestamp()))

    prune_trace_files(7)

    assert legacy.exists() is kept


def test_a_file_that_cannot_be_deleted_is_logged_and_not_counted(default_path, monkeypatch, caplog):
    default_path.parent.mkdir(parents=True)
    (default_path.parent / "reasoning_trace-2026-01-01.jsonl").write_text("{}\n")

    def refuse(path, missing_ok=False):
        raise PermissionError("read-only")

    monkeypatch.setattr(module.Path, "unlink", refuse)

    assert prune_trace_files(7, today=datetime.date(2026, 12, 2)) == 0
    assert "Failed to delete the reasoning trace file reasoning_trace-2026-01-01.jsonl" in caplog.text


def test_an_explicit_file_is_always_written(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "REASONING_TRACE_ENABLED", False)
    logger = ReasoningTraceLogger(log_filepath=tmp_path / "own.jsonl")
    _log_one_hop(logger)
    assert len(logger.read_trace("t1")) == 1


def test_finish_branch_without_hops_keeps_the_state_timing_and_logs_zero_hops():
    trace_logger = MagicMock()
    timing = finish_branch(trace_logger, "t1", "documents", "q", {"timing": {"retrieval_time": 1}}, 0.0, 2)
    assert timing["retrieval_time"] == 1
    assert timing["llm_call_count"] == 2
    assert timing["generation_time"] > 0
    assert "hop_count" not in timing
    summary = trace_logger.log_summary.call_args.kwargs
    assert (summary["hop_count"], summary["llm_call_count"], summary["hop_cap"]) == (0, 2, None)


def test_finish_branch_with_hops_records_them_in_timing_and_summary():
    trace_logger = MagicMock()
    timing = finish_branch(trace_logger, "t1", "system", "q", {}, 0.0, 3, hops=2, hop_cap=5)
    assert timing["hop_count"] == 2
    summary = trace_logger.log_summary.call_args.kwargs
    assert (summary["hop_count"], summary["hop_cap"], summary["branch"]) == (2, 5, "system")

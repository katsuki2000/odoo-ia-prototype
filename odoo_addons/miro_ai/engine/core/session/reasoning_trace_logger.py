"""Append-only JSONL log of the agent's reasoning hops and per-question summaries, one file per day."""

import datetime
import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ...config.runtime import trace_enabled
from ...config.settings import (
    LEGACY_REASONING_TRACE_PATH, OBSERVATION_PREVIEW_CHARS, QUESTION_PREVIEW_CHARS, REASONING_TRACE_DIR,
    REASONING_TRACE_ENABLED)

_logger = logging.getLogger(__name__)


@dataclass
class ReasoningHop:
    trace_id: str
    hop_index: int
    timestamp: str
    tool_name: str
    tool_args: dict[str, Any]
    observation_summary: str
    elapsed_ms: float


@dataclass
class ReasoningSummary:
    trace_id: str
    timestamp: str
    branch: str
    question_preview: str
    hop_count: int
    llm_call_count: int
    total_time_ms: float
    hop_cap_hit: bool
    fallback_reason: str | None = None
    final_message_preview: str | None = None


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _today() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


def new_trace_id() -> str:
    return uuid.uuid4().hex[:12]


TRACE_FILE_PREFIX = "reasoning_trace-"


def _daily_file(day: datetime.date) -> Path:
    return REASONING_TRACE_DIR / f"{TRACE_FILE_PREFIX}{day.isoformat()}.jsonl"


def _file_day(path: Path) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(path.stem.removeprefix(TRACE_FILE_PREFIX))
    except ValueError:
        return None


def _modified_day(path: Path) -> datetime.date:
    return datetime.datetime.fromtimestamp(path.stat().st_mtime, datetime.timezone.utc).date()


def prune_trace_files(retention_days: int, today: datetime.date | None = None) -> int:
    """Delete the daily files older than the retention, and the legacy single file once it is; return the count."""
    cutoff = (today or _today()) - datetime.timedelta(days=retention_days)
    try:
        expired = [
            path for path in REASONING_TRACE_DIR.glob(f"{TRACE_FILE_PREFIX}*.jsonl")
            if (day := _file_day(path)) is not None and day < cutoff
        ]
        if LEGACY_REASONING_TRACE_PATH.exists() and _modified_day(LEGACY_REASONING_TRACE_PATH) < cutoff:
            expired.append(LEGACY_REASONING_TRACE_PATH)
    except OSError as error:
        _logger.error("Failed to list the reasoning trace files: %s", error)
        return 0
    deleted = 0
    for path in expired:
        try:
            path.unlink(missing_ok=True)
            deleted += 1
        except OSError as error:
            _logger.error("Failed to delete the reasoning trace file %s: %s", path.name, error)
    return deleted


def finish_branch(
    trace_logger: "ReasoningTraceLogger",
    trace_id: str,
    branch: str,
    question: str,
    state: dict,
    started: float,
    llm_calls: int,
    hops: int | None = None,
    hop_cap: int | None = None,
) -> dict:
    """Timing of a branch node (the state's timing plus this node's figures), logged as the trace summary."""
    timing = {**state.get("timing", {}), "generation_time": time.time() - started, "llm_call_count": llm_calls}
    if hops is not None:
        timing["hop_count"] = hops
    trace_logger.log_summary(
        trace_id=trace_id, branch=branch, question=question, hop_count=hops or 0, llm_call_count=llm_calls,
        total_time_ms=timing["generation_time"] * 1000, hop_cap=hop_cap,
    )
    return timing


class ReasoningTraceLogger:
    def __init__(self, log_filepath: Path | None = None):
        """An explicit file is always written; the daily file of the data folder only when the trace is enabled."""
        self.explicit = log_filepath is not None
        self.log_filepath = Path(log_filepath) if self.explicit else _daily_file(_today())
        self.enabled = self.explicit or trace_enabled(REASONING_TRACE_ENABLED)
        if self.enabled:
            self.log_filepath.parent.mkdir(parents=True, exist_ok=True)

    def _files(self) -> list[Path]:
        if self.explicit:
            return [self.log_filepath]
        return sorted(REASONING_TRACE_DIR.glob(f"{TRACE_FILE_PREFIX}*.jsonl"))

    def _write(self, record_type: str, record: Any) -> None:
        if not self.enabled:
            return
        try:
            line = json.dumps({"record_type": record_type, **asdict(record)}, ensure_ascii=False, default=str)
            with open(self.log_filepath, "a", encoding="utf-8") as file:
                file.write(line + "\n")
        except Exception as error:
            _logger.error("Failed to write reasoning trace record: %s", error)

    def _read_records(self) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for path in self._files():
            if not path.exists():
                continue
            try:
                with open(path, "r", encoding="utf-8") as file:
                    records.extend(json.loads(line) for line in file if line.strip())
            except (OSError, ValueError) as error:
                _logger.error("Failed to read reasoning trace log: %s", error)
        return records

    def log_hop(
        self,
        trace_id: str,
        hop_index: int,
        tool_name: str,
        tool_args: dict[str, Any],
        observation: str,
        elapsed_ms: float,
    ) -> ReasoningHop:
        hop = ReasoningHop(
            trace_id=trace_id,
            hop_index=hop_index,
            timestamp=_now(),
            tool_name=tool_name,
            tool_args=tool_args,
            observation_summary=(observation or "")[:OBSERVATION_PREVIEW_CHARS],
            elapsed_ms=round(elapsed_ms, 3),
        )
        self._write("HOP", hop)
        _logger.info("Reasoning hop [%s] #%d: %s(%s) -> %.2fms", trace_id, hop_index, tool_name, tool_args, elapsed_ms)
        return hop

    def log_summary(
        self,
        trace_id: str,
        branch: str,
        question: str,
        hop_count: int,
        llm_call_count: int,
        total_time_ms: float,
        hop_cap: int | None = None,
        fallback_reason: str | None = None,
        final_message_preview: str | None = None,
    ) -> ReasoningSummary:
        summary = ReasoningSummary(
            trace_id=trace_id,
            timestamp=_now(),
            branch=branch,
            question_preview=(question or "")[:QUESTION_PREVIEW_CHARS],
            hop_count=hop_count,
            llm_call_count=llm_call_count,
            total_time_ms=round(total_time_ms, 3),
            hop_cap_hit=hop_cap is not None and hop_count >= hop_cap,
            fallback_reason=fallback_reason,
            final_message_preview=final_message_preview,
        )
        self._write("SUMMARY", summary)
        _logger.info(
            "Reasoning trace [%s] SUMMARY: branch=%s hops=%d/%s llm_calls=%d total=%.2fms fallback=%s",
            trace_id, branch, hop_count, hop_cap, llm_call_count, total_time_ms, fallback_reason,
        )
        return summary

    def read_recent(self, limit: int = 20, record_type: str | None = None) -> list[dict[str, Any]]:
        records = [r for r in self._read_records() if record_type is None or r.get("record_type") == record_type]
        return records[-limit:]

    def read_trace(self, trace_id: str) -> list[dict[str, Any]]:
        return [r for r in self._read_records() if r.get("trace_id") == trace_id]

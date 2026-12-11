"""The deadline of a job bounds every model call, embedding request and OCR page, and stops the job before it."""

import time
from types import SimpleNamespace

import pytest
import requests

from engine.core import deadline as deadline_module
from engine.core.deadline import DeadlineReached, bound_deadline, call_timeout, time_left
from engine.core.llm import invoke_llm
from engine.document_rag.ingestion import pdf_loader
from engine.document_rag.vectorstore.embedding_functions import OllamaEmbeddingFunction


class RecordingLlm:
    def __init__(self, error=None):
        self.timeouts, self.error = [], error

    def invoke(self, messages, **kwargs):
        self.timeouts.append(kwargs.get("timeout"))
        if self.error:
            raise self.error
        return SimpleNamespace(content="answer")


def test_without_a_deadline_the_calls_keep_their_own_timeouts():
    llm = RecordingLlm()

    invoke_llm(llm, [])

    assert time_left() is None and call_timeout(90, 10) == 90 and llm.timeouts == [None]


def test_a_model_call_waits_at_most_its_share_of_the_time_left():
    llm = RecordingLlm()

    with bound_deadline(time.time() + 60):
        invoke_llm(llm, [])

    assert 29 < llm.timeouts[0] <= 30  # two attempts (one retry) share the 60 s left


def test_no_model_call_starts_without_a_useful_time_left():
    llm = RecordingLlm()

    with bound_deadline(time.time() + 5), pytest.raises(DeadlineReached):
        invoke_llm(llm, [])

    assert llm.timeouts == []


def test_a_call_that_fails_once_the_time_is_spent_reports_the_deadline(monkeypatch):
    clock = iter([1000.0, 1000.0, 1100.0])
    monkeypatch.setattr(deadline_module.time, "time", lambda: next(clock))

    with bound_deadline(1050.0), pytest.raises(DeadlineReached):
        invoke_llm(RecordingLlm(error=TimeoutError("read timeout")), [])


def test_the_deadline_is_not_an_exception_that_a_node_would_turn_into_an_answer():
    assert not issubclass(DeadlineReached, Exception)


def test_an_embedding_request_shares_the_time_left_and_stops_at_the_deadline(monkeypatch):
    now, timeouts = [1000.0], []
    monkeypatch.setattr(deadline_module.time, "time", lambda: now[0])

    def post(*args, timeout, **kwargs):
        timeouts.append(timeout)
        now[0] += timeout  # the server never answers: each attempt waits its whole timeout
        raise requests.exceptions.Timeout

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr("engine.document_rag.vectorstore.embedding_functions.time.sleep", lambda seconds: None)
    embed = OllamaEmbeddingFunction("http://server/v1", "model", timeout=30, max_retries=3)
    with bound_deadline(1060.0), pytest.raises(DeadlineReached):
        embed(["text"])

    assert timeouts == [20.0, 20.0, 20.0] and now[0] == 1060.0


def test_the_ocr_reads_page_by_page_resumes_from_its_cache_and_stops_at_the_deadline(monkeypatch, tmp_path):
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF scan")
    read = []
    monkeypatch.setattr(pdf_loader, "OCR_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(pdf_loader, "_page_count", lambda path, max_pages: 3)
    monkeypatch.setattr(pdf_loader, "pytesseract", object())
    monkeypatch.setattr(pdf_loader, "Image", object())

    def ocr_page(path, page):
        read.append(page)
        if page == 3 and len(read) == 3:
            raise DeadlineReached
        return f"text {page}"

    monkeypatch.setattr(pdf_loader, "_ocr_page", ocr_page)
    with pytest.raises(DeadlineReached):
        pdf_loader.extract_text_via_ocr(pdf, cache=True)
    text = pdf_loader.extract_text_via_ocr(pdf, cache=True)

    assert read == [1, 2, 3, 3]
    assert "text 1" in text and "text 3" in text
    assert not any((tmp_path / "cache").iterdir())


def test_the_deadline_crosses_the_graph_up_to_the_job(monkeypatch):
    from engine.core.graph import graph as graph_module
    from engine.erp_data.agent import orm_agent_helpers

    def reached(*args, **kwargs):
        raise DeadlineReached

    monkeypatch.setattr(orm_agent_helpers, "_build_llm", lambda **kwargs: SimpleNamespace(
        with_structured_output=lambda *args, **kwargs: None))
    monkeypatch.setattr(orm_agent_helpers, "invoke_llm", reached)
    graph_module._compiled_graph.cache_clear()

    with pytest.raises(DeadlineReached):
        graph_module.query_graph("how many invoices?", "system", uid=7, company_id=1, db="shop")

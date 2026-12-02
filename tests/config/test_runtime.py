import contextvars
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from engine.config.runtime import RuntimeConfig, inference_url, runtime_config, trace_enabled
from engine.core.llm import get_chat_llm
from engine.core.session.reasoning_trace_logger import ReasoningTraceLogger
from engine.document_rag.vectorstore.embedding_functions import resolve_embedding_function


def test_the_default_server_applies_when_nothing_is_bound():
    assert inference_url("http://env:11434/v1") == "http://env:11434/v1"


def test_the_server_of_the_administrator_wins_over_the_default():
    with runtime_config(RuntimeConfig(inference_host="http://llm:11434")):
        assert inference_url("http://env:11434/v1") == "http://llm:11434/v1"
    assert inference_url("http://env:11434/v1") == "http://env:11434/v1"


def test_no_server_anywhere_is_refused():
    with pytest.raises(ValueError, match="No inference server configured"):
        inference_url("")


def test_the_bound_server_drives_the_chat_client_and_the_embeddings():
    with runtime_config(RuntimeConfig(inference_host="http://llm:11434")), \
         patch("engine.core.llm.LLM_BASE_URL", ""), patch("engine.config.settings.EMBEDDING_BASE_URL", ""):
        assert "llm:11434" in str(get_chat_llm(temperature=0.0).openai_api_base)
        assert resolve_embedding_function().endpoint == "http://llm:11434/v1/embeddings"


def test_the_configuration_does_not_leak_into_another_context():
    with runtime_config(RuntimeConfig(inference_host="http://llm:11434")):
        assert contextvars.Context().run(inference_url, "http://env:11434/v1") == "http://env:11434/v1"


@pytest.mark.parametrize("bound, default, expected", [(None, True, True), (None, False, False), (False, True, False), (True, False, True)])
def test_the_trace_setting_wins_when_it_is_bound(bound, default, expected):
    with runtime_config(RuntimeConfig(trace_enabled=bound)):
        assert trace_enabled(default) is expected


def test_the_trace_logger_follows_the_bound_setting(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.core.session.reasoning_trace_logger.DEFAULT_LOG_PATH", tmp_path / "trace.jsonl")
    with runtime_config(RuntimeConfig(trace_enabled=False)):
        assert ReasoningTraceLogger().enabled is False
    with runtime_config(RuntimeConfig(trace_enabled=True)):
        assert ReasoningTraceLogger().enabled is True


def test_the_configuration_is_built_from_the_addon_settings():
    settings = SimpleNamespace(inference_host=False, reasoning_trace_enabled=True)
    assert RuntimeConfig.from_settings(settings) == RuntimeConfig(inference_host="", trace_enabled=True)

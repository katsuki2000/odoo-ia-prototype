import contextvars
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from engine.config.runtime import RuntimeConfig, chroma_url, inference_url, llm_model, llm_url, runtime_config, trace_enabled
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


def test_the_answer_endpoint_wins_over_the_inference_server_for_answers_only():
    config = RuntimeConfig(inference_host="http://llm:11434", llm_base_url="https://api.example.com/v1")
    with runtime_config(config):
        assert llm_url("") == "https://api.example.com/v1"
        assert inference_url("") == "http://llm:11434/v1"


def test_the_answers_fall_back_to_the_inference_server_without_an_endpoint():
    with runtime_config(RuntimeConfig(inference_host="http://llm:11434")):
        assert llm_url("") == "http://llm:11434/v1"


def test_an_answer_endpoint_alone_is_enough_to_answer():
    with runtime_config(RuntimeConfig(llm_base_url="https://api.example.com/v1")):
        assert llm_url("") == "https://api.example.com/v1"
        with pytest.raises(ValueError, match="No inference server configured"):
            inference_url("")


def test_the_model_of_the_administrator_wins_over_the_default():
    assert llm_model("default-model") == "default-model"
    with runtime_config(RuntimeConfig(llm_model="other-model")):
        assert llm_model("default-model") == "other-model"


def test_the_chat_client_uses_the_bound_endpoint_model_and_key():
    config = RuntimeConfig(llm_base_url="https://api.example.com/v1", llm_model="other-model", llm_api_key="secret")
    with runtime_config(config):
        client = get_chat_llm(temperature=0.0)
    assert (client.openai_api_base, client.model_name) == ("https://api.example.com/v1", "other-model")
    assert client.openai_api_key.get_secret_value() == "secret"


def test_the_environment_key_applies_when_the_settings_have_none():
    with patch("engine.core.llm.LLM_API_KEY", "from-env"), \
         runtime_config(RuntimeConfig(llm_base_url="https://api.example.com/v1")):
        assert get_chat_llm(temperature=0.0).openai_api_key.get_secret_value() == "from-env"


def test_the_vector_store_server_of_the_administrator_wins_over_the_default():
    assert chroma_url("") == ""
    with runtime_config(RuntimeConfig(chroma_url="http://chroma:8001")):
        assert chroma_url("http://env:8000") == "http://chroma:8001"


def test_the_api_key_is_not_shown_when_the_configuration_is_printed():
    assert "secret" not in repr(RuntimeConfig(llm_api_key="secret"))


def test_the_configuration_does_not_leak_into_another_context():
    with runtime_config(RuntimeConfig(inference_host="http://llm:11434")):
        assert contextvars.Context().run(inference_url, "http://env:11434/v1") == "http://env:11434/v1"


@pytest.mark.parametrize("bound, default, expected", [(None, True, True), (None, False, False), (False, True, False), (True, False, True)])
def test_the_trace_setting_wins_when_it_is_bound(bound, default, expected):
    with runtime_config(RuntimeConfig(trace_enabled=bound)):
        assert trace_enabled(default) is expected


def test_the_trace_logger_follows_the_bound_setting(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.core.session.reasoning_trace_logger.REASONING_TRACE_DIR", tmp_path / "trace")
    with runtime_config(RuntimeConfig(trace_enabled=False)):
        assert ReasoningTraceLogger().enabled is False
    with runtime_config(RuntimeConfig(trace_enabled=True)):
        assert ReasoningTraceLogger().enabled is True


def test_the_configuration_is_built_from_the_addon_settings():
    settings = SimpleNamespace(
        inference_host=False, llm_base_url="https://api.example.com/v1", llm_model=False, llm_api_key="secret",
        vector_store_url="http://chroma:8001", reasoning_trace_enabled=True)
    assert RuntimeConfig.from_settings(settings) == RuntimeConfig(
        inference_host="", llm_base_url="https://api.example.com/v1", llm_model="", llm_api_key="secret",
        chroma_url="http://chroma:8001", trace_enabled=True)

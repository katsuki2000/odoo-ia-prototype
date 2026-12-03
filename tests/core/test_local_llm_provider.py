"""Unit tests for the Ollama chat client factory."""

import pytest
from unittest.mock import patch

from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from engine.config.runtime import RuntimeConfig, runtime_config
from engine.core.llm import get_chat_llm, invoke_llm


def test_get_chat_llm_uses_configured_server():
    with patch("engine.core.llm.LLM_BASE_URL", "http://127.0.0.1:8000/v1"), \
         patch("engine.core.llm.LLM_MODEL", "meta-llama/Llama-3-8b-instruct"):
        llm = get_chat_llm(temperature=0.0)
        assert "127.0.0.1:8000" in str(llm.openai_api_base)
        assert llm.model_name == "meta-llama/Llama-3-8b-instruct"


def test_get_chat_llm_without_server_raises_instead_of_falling_back_to_openai():
    with patch("engine.core.llm.LLM_BASE_URL", ""), pytest.raises(ValueError, match="No inference server configured"):
        get_chat_llm(temperature=0.0)


def test_document_rag_generate_uses_configured_llm():
    from engine.document_rag.generation.generate_node import _build_llm
    with patch("engine.core.llm.LLM_BASE_URL", "http://localhost:11434/v1"), \
         patch("engine.core.llm.LLM_MODEL", "llama3.1"):
        assert isinstance(_build_llm(temperature=0.0), ChatOpenAI)


def test_erp_data_orm_helpers_uses_configured_llm():
    from engine.erp_data.agent.orm_agent_helpers import _build_llm
    with patch("engine.core.llm.LLM_BASE_URL", "http://localhost:11434/v1"), \
         patch("engine.core.llm.LLM_MODEL", "llama3.1"):
        assert isinstance(_build_llm(temperature=0.0), ChatOpenAI)


def test_get_chat_llm_requires_an_explicit_temperature():
    with pytest.raises(TypeError):
        get_chat_llm()


class _Fake:
    def __init__(self, response):
        self.response = response

    def invoke(self, messages):
        return self.response


@pytest.mark.parametrize('raw, expected', [
    ('<thought>two matches</thought>Two contacts.', 'Two contacts.'),
    ('<think>a\nb</think>\nAnswer', 'Answer'),
    ('<thought>cut by max_tokens', ''),
    ('Plain answer', 'Plain answer'),
])
def test_invoke_llm_removes_the_reasoning_written_in_the_text(raw, expected):
    assert invoke_llm(_Fake(AIMessage(content=raw)), []).content == expected


def test_invoke_llm_keeps_tool_calls_and_non_message_results():
    call = AIMessage(content='<thought>x</thought>', tool_calls=[{'name': 'f', 'args': {}, 'id': '1'}])
    assert invoke_llm(_Fake(call), []).tool_calls == call.tool_calls
    parsed = {'answer': 'ok'}
    assert invoke_llm(_Fake(parsed), []) is parsed


@pytest.mark.parametrize('send, expected', [(True, 'none'), (False, None)])
def test_reasoning_level_is_sent_unless_the_endpoint_refuses_it(send, expected):
    config = RuntimeConfig(llm_base_url='https://api.example.com/v1', send_reasoning_effort=send)
    with runtime_config(config):
        assert get_chat_llm(temperature=0.0, reasoning_effort='none').reasoning_effort == expected

"""LLM client factory and the single call site for chat completions."""

import re
from functools import cache

from ..config.runtime import llm_key, llm_model, llm_url, reasoning_effort as _reasoning_effort
from ..config.settings import (
    LLM_BASE_URL,
    LLM_MODEL,
    LLM_API_KEY,
    LLM_MAX_RETRIES,
    LLM_MIN_CALL_SECONDS,
    LLM_REQUEST_TIMEOUT_SECONDS,
)
from .deadline import DeadlineReached, call_timeout, time_left


TOOL_CALL_EXTRAS = 'tool_call_extras'
_STANDARD_TOOL_CALL_KEYS = frozenset({'id', 'type', 'function', 'index'})


@cache
def _chat_client_class():
    """ChatOpenAI that gives back to the endpoint what it attached to its own tool calls.

    Gemini 3 attaches a thought signature to each tool call and refuses the next request without it; LangChain keeps
    only id, type and function. The other keys of each tool call are kept with the message and sent back unchanged,
    whatever the provider names them.
    """
    from langchain_openai import ChatOpenAI

    class ChatOpenAICompatible(ChatOpenAI):
        def _create_chat_result(self, response, generation_info=None):
            result = super()._create_chat_result(response, generation_info)
            raw = response if isinstance(response, dict) else response.model_dump()
            for generation, choice in zip(result.generations, raw.get('choices') or []):
                extras = {
                    call['id']: {key: value for key, value in call.items() if key not in _STANDARD_TOOL_CALL_KEYS}
                    for call in (choice.get('message') or {}).get('tool_calls') or [] if call.get('id')
                }
                if extras := {call_id: extra for call_id, extra in extras.items() if extra}:
                    generation.message.additional_kwargs[TOOL_CALL_EXTRAS] = extras
            return result

        def _get_request_payload(self, input_, *, stop=None, **kwargs):
            payload = super()._get_request_payload(input_, stop=stop, **kwargs)
            extras = {}
            for message in self._convert_input(input_).to_messages():
                extras.update(message.additional_kwargs.get(TOOL_CALL_EXTRAS) or {})
            for message in payload.get('messages') or []:
                for call in message.get('tool_calls') or []:
                    call.update(extras.get(call.get('id')) or {})
            return payload

    return ChatOpenAICompatible


def get_chat_llm(
    *,
    temperature: float,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
):
    """Build the chat client for the configured OpenAI-compatible endpoint (Ollama, vLLM or a hosted provider)."""
    return _chat_client_class()(
        model=llm_model(LLM_MODEL),
        base_url=llm_url(LLM_BASE_URL),
        api_key=llm_key(LLM_API_KEY),
        temperature=temperature,
        max_tokens=max_tokens,
        max_retries=LLM_MAX_RETRIES,
        timeout=LLM_REQUEST_TIMEOUT_SECONDS,
        reasoning_effort=_reasoning_effort(reasoning_effort),
    )


_THOUGHT = re.compile(r'<(thought|think)>.*?(?:</\1>|$)', re.DOTALL)


def invoke_llm(llm, messages: list):
    """Call the model once; connection retries are the client's own.

    Under a deadline (core/deadline.py) each attempt waits at most its share of the time left, and a call that fails
    once the time is spent reports the deadline rather than an unreachable model.
    Some endpoints (Gemini API) return the reasoning inside the text, between thought tags: it is not part of the answer.
    """
    if time_left() is None:
        response = llm.invoke(messages)
    else:
        timeout = call_timeout(LLM_REQUEST_TIMEOUT_SECONDS, LLM_MIN_CALL_SECONDS, LLM_MAX_RETRIES + 1)
        try:
            response = llm.invoke(messages, timeout=timeout)
        except Exception as error:
            if time_left() < LLM_MIN_CALL_SECONDS:
                raise DeadlineReached from error
            raise
    content = getattr(response, 'content', None)
    if isinstance(content, str) and _THOUGHT.search(content):
        return response.model_copy(update={'content': _THOUGHT.sub('', content).strip()})
    return response

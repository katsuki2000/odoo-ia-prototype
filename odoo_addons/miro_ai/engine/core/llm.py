"""LLM client factory and the single call site for chat completions."""

from ..config.runtime import llm_key, llm_model, llm_url
from ..config.settings import (
    LLM_BASE_URL,
    LLM_MODEL,
    LLM_API_KEY,
    LLM_MAX_RETRIES,
    LLM_REQUEST_TIMEOUT_SECONDS,
)


def get_chat_llm(
    *,
    temperature: float,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
):
    """Build the chat client for the configured OpenAI-compatible endpoint (Ollama, vLLM or a hosted provider)."""
    from langchain_openai import ChatOpenAI
    return ChatOpenAI(
        model=llm_model(LLM_MODEL),
        base_url=llm_url(LLM_BASE_URL),
        api_key=llm_key(LLM_API_KEY),
        temperature=temperature,
        max_tokens=max_tokens,
        max_retries=LLM_MAX_RETRIES,
        timeout=LLM_REQUEST_TIMEOUT_SECONDS,
        reasoning_effort=reasoning_effort,
    )


def invoke_llm(llm, messages: list):
    """Call the model once; connection retries are the client's own."""
    return llm.invoke(messages)

"""Rewrite a follow-up question into a self-contained search query."""

import logging

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from ...config import settings
from ..llm import get_chat_llm, invoke_llm

logger = logging.getLogger(__name__)

STANDALONE_QUESTION_PROMPT = """Rewrite the last question of the user as a self-contained question, understandable without the conversation history.
Replace the pronouns and the implicit references (it, she, this document, this value) with the precise elements of the history: document numbers, names, amounts.
Keep the language of the question. Add no information absent from the history. If the question is already self-contained, copy it as it is.
Answer only with the rewritten question."""


def standalone_question(question: str, chat_history: list[BaseMessage]) -> str:
    if not chat_history:
        return question
    messages = [SystemMessage(content=STANDALONE_QUESTION_PROMPT),
                *chat_history[-settings.CHAT_HISTORY_MAX_MESSAGES:],
                HumanMessage(content=question)]
    try:
        llm = get_chat_llm(temperature=0.0, max_tokens=settings.STANDALONE_QUESTION_MAX_TOKENS,
                           reasoning_effort=settings.RAG_REASONING_EFFORT)
        rewritten = invoke_llm(llm, messages).content.strip()
    except Exception as error:
        logger.warning('Standalone question rewrite failed (%s), searching with the original question', error)
        return question
    logger.info("Standalone question: '%s'", rewritten[:settings.QUESTION_PREVIEW_CHARS])
    return rewritten or question

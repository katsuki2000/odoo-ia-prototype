"""Rewrite a follow-up question into a self-contained search query."""

import logging

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

import config.settings as settings
from core.llm import get_chat_llm, invoke_llm

logger = logging.getLogger(__name__)

STANDALONE_QUESTION_PROMPT = """Reformule la dernière question de l'utilisateur en une question autonome, compréhensible sans l'historique de la conversation.
Remplace les pronoms et les références implicites (il, elle, ce document, cette valeur) par les éléments précis de l'historique : numéros de documents, noms, montants.
Conserve la langue de la question. N'ajoute aucune information absente de l'historique. Si la question est déjà autonome, recopie-la telle quelle.
Réponds uniquement par la question reformulée."""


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

"""One question of one user: conversation memory, attached files and the graph."""

from langchain_core.messages import AIMessage, HumanMessage

from .graph import query_graph
from ...config.runtime import RuntimeConfig, runtime_config
from ..schemas import AssistantResponse
from ...document_rag.attachments.store import Attachment, attachment_chunks


def answer_question(
    question: str, history: list[tuple[str, str]], attachments: list[tuple[str, Attachment]], source_mode: str,
    uid: int, company_id: int, language: str | None, db: str, config: RuntimeConfig = RuntimeConfig(),
    timezone: str | None = None,
) -> AssistantResponse:
    """`history` holds the previous (question, answer) pairs, oldest first."""
    chat_history = [message for asked, answered in history for message in (HumanMessage(asked), AIMessage(answered))]
    with runtime_config(config):
        return query_graph(
            question=question, chat_history=chat_history, uid=uid, source_mode=source_mode, language=language,
            company_id=company_id, company_ids=[company_id], db=db, attachment_chunks=attachment_chunks(attachments),
            timezone=timezone,
        )

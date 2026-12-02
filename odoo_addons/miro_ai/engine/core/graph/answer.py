"""One question of one user: conversation memory, attached files and the graph."""

from langchain_core.messages import AIMessage, HumanMessage

from .graph import query_graph
from ...config.runtime import RuntimeConfig, runtime_config
from ..schemas import AssistantResponse
from ..session.session_store import get_session, update_session
from ...document_rag.attachments.store import attachment_chunks, mark_attachments_sent


def answer_question(
    question: str, session_id: str, source_mode: str, uid: int, company_id: int, language: str | None, db: str,
    config: RuntimeConfig = RuntimeConfig(),
) -> AssistantResponse:
    with runtime_config(config):
        chat_history = get_session(session_id, owner_uid=uid)
        response = query_graph(
            question=question, chat_history=chat_history, uid=uid, source_mode=source_mode, language=language,
            company_id=company_id, company_ids=[company_id], db=db,
            attachment_chunks=attachment_chunks(session_id, owner_uid=uid),
        )
        mark_attachments_sent(session_id, owner_uid=uid)
        update_session(
            session_id, chat_history + [HumanMessage(content=question), AIMessage(content=response.answer)], owner_uid=uid)
        return response

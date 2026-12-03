"""LangGraph pipeline with documentation and one Odoo system agent."""

import json
import logging
import time
from functools import cache

from langchain_core.messages import BaseMessage
from langgraph.graph import StateGraph, START, END

from ...config.settings import QUESTION_PREVIEW_CHARS
from ..schemas import AssistantResponse, QueryRoute
from ..state import RAGState
from ...document_rag.generation.generate_node import generate
from ...erp_data.agent.orm_agent_node import orm_agent_loop
from .graph_nodes import contextualize, retrieve, format_output
from .verify_node import verify_answer
from ..evidence import collect_and_clear_evidence, filter_disclosed_evidence, start_evidence_collection
from ...erp_data.connector.odoo_context import request_identity
from ..messages import bound_language
from ..user_time import bound_timezone

logger = logging.getLogger(__name__)
SOURCE_MODES = frozenset(route.value for route in QueryRoute)


def build_graph() -> StateGraph:
    workflow = StateGraph(RAGState)
    workflow.add_node('contextualize', contextualize)
    workflow.add_node('retrieve', retrieve)
    workflow.add_node('generate', generate)
    workflow.add_node('orm_agent_loop', orm_agent_loop)
    workflow.add_node('verify_answer', verify_answer)
    workflow.add_node('format_output', format_output)
    workflow.add_edge(START, 'contextualize')
    workflow.add_conditional_edges('contextualize', lambda state: state['source_mode'], {
        QueryRoute.DOCUMENTARY.value: 'retrieve',
        QueryRoute.ERP_DATA.value: 'orm_agent_loop',
    })
    workflow.add_edge('retrieve', 'generate')
    workflow.add_edge('generate', 'verify_answer')
    workflow.add_edge('orm_agent_loop', 'verify_answer')
    workflow.add_edge('verify_answer', 'format_output')
    workflow.add_edge('format_output', END)
    return workflow.compile()


@cache
def _compiled_graph():
    return build_graph()


def query_graph(
    question: str,
    source_mode: str,
    chat_history: list[BaseMessage] | None = None,
    uid: int | None = None,
    language: str | None = None,
    company_id: int | None = None,
    company_ids: list[int] | None = None,
    db: str | None = None,
    attachment_chunks: list[dict] | None = None,
    timezone: str | None = None,
) -> AssistantResponse:
    if source_mode not in SOURCE_MODES:
        raise ValueError(f'source_mode must be one of {sorted(SOURCE_MODES)}, got {source_mode!r}.')
    start_time = time.time()
    initial_state = {
        'question': question, 'chat_history': chat_history or [],
        'timing': {}, 'retrieved_chunks': [], 'attachment_chunks': attachment_chunks or [], 'response': None,
        'source_mode': source_mode, 'language': language,
    }
    with request_identity(uid, company_id, company_ids, db), bound_language(language), bound_timezone(timezone):
        start_evidence_collection()
        try:
            logger.info("Invoking graph for question: '%s'", question[:QUESTION_PREVIEW_CHARS])
            final_state = _compiled_graph().invoke(initial_state)
            timing = final_state.get('timing', {})
            timing['total_time'] = time.time() - start_time
            logger.info(json.dumps({'event': 'request_latency', 'metrics': timing}))
            response = final_state['response']
            response.evidence_dossier = filter_disclosed_evidence(collect_and_clear_evidence())
            return response
        finally:
            collect_and_clear_evidence()

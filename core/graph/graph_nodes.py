"""Workflow gates, documentary retrieval and final response metadata."""

from config.settings import RAG_TOP_K
from document_rag.retrieval.search import quick_retrieve
from core.graph.standalone_question import standalone_question
from core.schemas import QueryRoute
from core.state import RAGState, standalone_of

_TITLE_BRACKETS = str.maketrans('[]', '()')


def answered_by_documents(state: RAGState) -> bool:
    return state.get('source_mode') == QueryRoute.DOCUMENTARY.value


def contextualize(state: RAGState) -> dict:
    return {'standalone_question': standalone_question(state['question'], state.get('chat_history', []))}


def retrieve(state: RAGState) -> dict:
    chunks = quick_retrieve(standalone_of(state), top_k=RAG_TOP_K)
    return {'retrieved_chunks': state.get('attachment_chunks', []) + chunks}


def sources_line(sources) -> str:
    links = [f"[{s.title.translate(_TITLE_BRACKETS)}]({s.source})"
             for s in sources if s.source.startswith(('http://', 'https://'))]
    return 'Sources: ' + ', '.join(links) if links else ''


def format_output(state: RAGState) -> dict:
    response = state.get('response')
    if response:
        response.route = state.get('source_mode')
        if line := sources_line(response.sources):
            response.answer += '\n\n' + line
    return {'response': response}

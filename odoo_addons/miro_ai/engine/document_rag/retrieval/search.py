"""Hybrid document retrieval: pgvector neighbours and full-text matches fused by rank, then completed."""

from __future__ import annotations

import json
import logging
from typing import Any

from ...config.settings import (
    QUESTION_PREVIEW_CHARS,
    RAG_LEXICAL_WEIGHT,
    RAG_RELEVANCE_THRESHOLD,
    RAG_VECTOR_WEIGHT,
    VECTOR_SIMILARITY_FLOOR,
)
from ..vectorstore.chunk_store import ChunkStore, current_store
from .search_contiguous import expand_contiguous_chunks, expand_dominant_documents
from .search_ranking import reciprocal_rank_fusion, select_top

logger = logging.getLogger(__name__)
CANDIDATES_PER_RESULT = 20
MIN_CANDIDATES = 100


def hybrid_search(store: ChunkStore, query: str, top_k: int, vector_weight: float = RAG_VECTOR_WEIGHT,
                  lexical_weight: float = RAG_LEXICAL_WEIGHT, relevance_threshold: float = RAG_RELEVANCE_THRESHOLD,
                  min_similarity: float = VECTOR_SIMILARITY_FLOOR) -> list[dict[str, Any]]:
    vector_results = store.vector_search(query, top_k, min_similarity)
    lexical_results = store.lexical_search(query, top_k)
    logger.info('Hybrid search: %d vector results, %d full-text results', len(vector_results), len(lexical_results))
    return reciprocal_rank_fusion(vector_results, lexical_results, vector_weight=vector_weight,
                                  lexical_weight=lexical_weight, relevance_threshold=relevance_threshold)


def _trace(query: str, fused: list[dict[str, Any]], final: list[dict[str, Any]]) -> None:
    def summary(item):
        metadata = item.get('metadata') or {}
        return {'id': item.get('id'), 'score': item.get('rrf_score', item.get('score')),
                'source': metadata.get('source', 'unknown'), 'type': metadata.get('type', 'unknown')}

    logger.info(json.dumps({'event': 'retrieval_trace', 'question': query[:QUESTION_PREVIEW_CHARS],
                            'fused_count': len(fused), 'final_count': len(final),
                            'results': [{'rank': rank, **summary(item)} for rank, item in enumerate(final, 1)]},
                           default=str))


def retrieve_passages(query: str, top_k: int = 5, store: ChunkStore | None = None, **search_options) -> list[dict[str, Any]]:
    """The passages answering the query: the best fused ones, then whole dominant documents, lists and tables."""
    store = store or current_store()
    fused = hybrid_search(store, query, max(MIN_CANDIDATES, top_k * CANDIDATES_PER_RESULT), **search_options)
    if not fused:
        logger.warning('No results after hybrid search for query: %s', query[:QUESTION_PREVIEW_CHARS])
        return []
    final = expand_contiguous_chunks(expand_dominant_documents(select_top(fused, top_k), store), store)
    _trace(query, fused, final)
    return final

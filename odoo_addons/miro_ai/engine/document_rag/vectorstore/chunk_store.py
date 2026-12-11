"""Passages of the documents in the table of the Odoo model miro.ai.document.chunk.

Vectors are compared by pgvector and words by the PostgreSQL full-text search, over a database cursor bound for
the duration of a question or a synchronization. Outside Odoo (scripts, benchmarks) the database ODOO_DB is read,
reached with the standard PostgreSQL variables (PGHOST, PGUSER, PGPASSWORD).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from ...config.settings import ODOO_DB
from ..retrieval.lexical import tokenize

TABLE = 'miro_ai_document_chunk'
DRIVE_ORIGIN = 'google_drive'

_cursor: ContextVar[Any] = ContextVar('chunk_store_cursor', default=None)


@contextmanager
def chunk_store_cursor(cursor) -> Iterator[None]:
    token = _cursor.set(cursor)
    try:
        yield
    finally:
        _cursor.reset(token)


def _cursor_outside_odoo():
    import psycopg2

    if not ODOO_DB:
        raise RuntimeError('No database for the documents: run inside Odoo, or set ODOO_DB outside Odoo.')
    return psycopg2.connect(dbname=ODOO_DB).cursor()


def current_store() -> ChunkStore:
    return ChunkStore(_cursor.get() or _cursor_outside_odoo())


def _items(rows) -> list[dict[str, Any]]:
    return [{'id': key, 'document': text, 'metadata': metadata or {}, 'score': score} for key, text, metadata, score in rows]


def _vector(values) -> str:
    return json.dumps([float(value) for value in values])


class ChunkStore:
    def __init__(self, cursor, embed: Callable[[list[str]], list[list[float]]] | None = None):
        if embed is None:
            from .embedding_functions import resolve_embedding_function

            embed = resolve_embedding_function()
        self.cursor = cursor
        self.embed = embed
        self.model = embed.model

    @contextmanager
    def atomic(self) -> Iterator[None]:
        """Apply the writes of the block all together or not at all."""
        self.cursor.execute('SAVEPOINT miro_ai_chunks')
        try:
            yield
        except BaseException:  # DeadlineReached too: a half-written block is never kept
            self.cursor.execute('ROLLBACK TO SAVEPOINT miro_ai_chunks')
            raise
        self.cursor.execute('RELEASE SAVEPOINT miro_ai_chunks')

    def _select(self, condition: str, parameters: list) -> list[dict[str, Any]]:
        self.cursor.execute(
            f"SELECT name, text, metadata, NULL FROM {TABLE} WHERE {condition} ORDER BY chunk_index, id", parameters)
        return _items(self.cursor.fetchall())

    def add(self, ids: list[str], texts: list[str], metadatas: list[dict[str, Any]]) -> list[str]:
        if not (len(ids) == len(texts) == len(metadatas)):
            raise ValueError('ids, texts and metadatas must have the same length')
        for key, text, metadata, vector in zip(ids, texts, metadatas, self.embed(texts) if texts else []):
            self.cursor.execute(
                f"""INSERT INTO {TABLE} (name, source, title, chunk_index, text, search_text, metadata,
                                         embedding_model, embedding, create_date, write_date)
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::vector,
                            now() AT TIME ZONE 'UTC', now() AT TIME ZONE 'UTC')""",
                [key, metadata.get('source') or '', metadata.get('title'), metadata.get('chunk_index'), text,
                 ' '.join(tokenize(text)), json.dumps(metadata, default=str), self.model, _vector(vector)])
        return list(ids)

    def delete(self, ids: list[str]) -> int:
        if not ids:
            return 0
        self.cursor.execute(f"DELETE FROM {TABLE} WHERE name = ANY(%s)", [list(ids)])
        return self.cursor.rowcount

    def by_source(self, source: str) -> list[dict[str, Any]]:
        return self._select('source = %s', [source])

    def drive_chunks(self) -> list[dict[str, Any]]:
        return self._select("metadata->>'origin' = %s", [DRIVE_ORIGIN])

    def vector_search(self, query: str, top_k: int, min_similarity: float) -> list[dict[str, Any]]:
        self.cursor.execute(
            f"""SELECT name, text, metadata, 1 - (embedding <=> query.vector) AS similarity
                FROM {TABLE}, (SELECT %s::vector AS vector) query
                WHERE embedding_model = %s AND text <> ''
                ORDER BY embedding <=> query.vector, id LIMIT %s""",
            [_vector(self.embed([query])[0]), self.model, top_k])
        return [item for item in _items(self.cursor.fetchall()) if item['score'] >= min_similarity]

    def lexical_search(self, query: str, top_k: int) -> list[dict[str, Any]]:
        tokens = tokenize(query)
        if not tokens:
            return []
        self.cursor.execute(
            f"""SELECT name, text, metadata, ts_rank(search_vector, query.terms, 1) AS rank
                FROM {TABLE}, (SELECT to_tsquery('simple', %s) AS terms) query
                WHERE search_vector @@ query.terms
                ORDER BY rank DESC, id LIMIT %s""",
            [' | '.join(dict.fromkeys(tokens)), top_k])
        return _items(self.cursor.fetchall())

"""In-memory stand-in of ChunkStore: same item format, search results given in advance."""

from contextlib import nullcontext


def chunk(chunk_id, document='Text', score=None, **metadata):
    return {'id': chunk_id, 'document': document, 'metadata': metadata, 'score': score}


class FakeStore:
    def __init__(self, chunks=(), vector=(), lexical=()):
        self.rows = {item['id']: item for item in chunks}
        self.vector, self.lexical = list(vector), list(lexical)
        self.fail_writes = False

    def atomic(self):
        return nullcontext()

    def add(self, ids, texts, metadatas):
        if self.fail_writes:
            raise RuntimeError('write failed')
        self.rows.update({key: chunk(key, text, **metadata) for key, text, metadata in zip(ids, texts, metadatas)})
        return list(ids)

    def delete(self, ids):
        return len([key for key in ids if self.rows.pop(key, None)])

    def by_source(self, source):
        selected = [item for item in self.rows.values() if item['metadata'].get('source') == source]
        return sorted(selected, key=lambda item: item['metadata'].get('chunk_index', 0))

    def drive_chunks(self):
        return [item for item in self.rows.values() if item['metadata'].get('origin') == 'google_drive']

    def vector_search(self, query, top_k, min_similarity):
        return [item for item in self.vector if item['score'] >= min_similarity][:top_k]

    def lexical_search(self, query, top_k):
        return self.lexical[:top_k]

"""Embedding client of the inference server (OpenAI-compatible API)."""

import time
from typing import List, Optional

import requests

from ...config import settings


class OllamaEmbeddingFunction:
    """HTTP embedding client for the configured Ollama server (OpenAI-compatible API)."""
    def __init__(self, base_url: str, model: str, api_key: str = 'ollama', timeout: Optional[float] = None, max_retries: int = 3, batch_size: int = 16):
        self.base_url = base_url
        clean_url = base_url.rstrip('/')
        self.endpoint = f'{clean_url}/embeddings' if '/v1' in clean_url else f'{clean_url}/v1/embeddings'
        self.model = model
        self.api_key = api_key or 'ollama'
        self.timeout = float(timeout if timeout is not None else settings.EMBEDDING_TIMEOUT)
        self.max_retries = max(1, int(max_retries))
        self.batch_size = max(1, int(batch_size))

    def _embed_batch(self, texts: List[str]) -> List[List[float]]:
        payload = {'model': self.model, 'input': texts}
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {self.api_key}'}
        for attempt in range(1, self.max_retries + 1):
            try:
                response = requests.post(self.endpoint, json=payload, headers=headers, timeout=self.timeout)
                break
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
                if attempt == self.max_retries:
                    raise
                time.sleep(2 ** (attempt - 1))
        response.raise_for_status()
        data = response.json()
        if isinstance(data.get('data'), list):
            return [item['embedding'] for item in sorted(data['data'], key=lambda item: item.get('index', 0))]
        if 'embeddings' in data:
            return data['embeddings']
        raise ValueError('Unexpected response format from embedding server.')

    def __call__(self, texts: List[str]) -> List[List[float]]:
        texts = list(texts)
        embeddings = []
        for offset in range(0, len(texts), self.batch_size):
            embeddings.extend(self._embed_batch(texts[offset:offset + self.batch_size]))
        return embeddings


def resolve_embedding_function(embedding_model: Optional[str] = None) -> OllamaEmbeddingFunction:
    """Embedding client for the configured Ollama server; an explicit model overrides the configured one."""
    from ...config.runtime import inference_url
    from ...config.settings import EMBEDDING_BASE_URL, EMBEDDING_MODEL, EMBEDDING_API_KEY
    return OllamaEmbeddingFunction(base_url=inference_url(EMBEDDING_BASE_URL),
                                   model=embedding_model or EMBEDDING_MODEL,
                                   api_key=EMBEDDING_API_KEY)

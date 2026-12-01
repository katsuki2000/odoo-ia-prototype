"""Unit tests for the Ollama embedding client and its resolver."""

from unittest.mock import patch, MagicMock
import pytest

from engine.config import settings
from engine.document_rag.vectorstore.embedding_functions import (
    OllamaEmbeddingFunction,
    resolve_embedding_function,
)


def test_resolve_embedding_function_returns_the_configured_server():
    with patch("engine.config.settings.EMBEDDING_BASE_URL", "http://localhost:11434/v1"), \
         patch("engine.config.settings.EMBEDDING_MODEL", "all-minilm:latest"), \
         patch("engine.config.settings.EMBEDDING_API_KEY", "ollama"):
        fn = resolve_embedding_function()
        assert isinstance(fn, OllamaEmbeddingFunction)
        assert fn.model == "all-minilm:latest"
        assert fn.endpoint == "http://localhost:11434/v1/embeddings"


def test_resolve_embedding_function_explicit_model_wins():
    with patch("engine.config.settings.EMBEDDING_BASE_URL", "http://localhost:11434/v1"):
        assert resolve_embedding_function(embedding_model="bge-m3").model == "bge-m3"


def test_resolve_embedding_function_without_server_raises():
    with patch("engine.config.settings.EMBEDDING_BASE_URL", ""):
        with pytest.raises(ValueError, match="No inference server configured"):
            resolve_embedding_function()


def test_ollama_embedding_function_openai_format():
    """Verify OllamaEmbeddingFunction correctly parses OpenAI standard response."""
    fn = OllamaEmbeddingFunction(
        base_url="http://localhost:8000/v1",
        model="bge-small-en-v1.5",
        api_key="test-key",
    )
    with patch("requests.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": [
                {"embedding": [0.1, 0.2, 0.3], "index": 0},
                {"embedding": [0.4, 0.5, 0.6], "index": 1},
            ]
        }
        mock_post.return_value = mock_resp

        results = fn(["first doc", "second doc"])
        assert len(results) == 2
        assert list(results[0]) == [0.1, 0.2, 0.3]
        assert list(results[1]) == [0.4, 0.5, 0.6]


def test_ollama_embedding_function_ollama_native_format():
    """Verify OllamaEmbeddingFunction correctly parses Ollama native response."""
    fn = OllamaEmbeddingFunction(
        base_url="http://localhost:11434",
        model="bge-m3:latest",
        api_key="ollama",
    )
    with patch("requests.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "embeddings": [[0.7, 0.8, 0.9]]
        }
        mock_post.return_value = mock_resp

        results = fn(["single document"])
        assert len(results) == 1
        assert list(results[0]) == [0.7, 0.8, 0.9]


def _ok_response(embeddings):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"data": [{"embedding": e, "index": i} for i, e in enumerate(embeddings)]}
    return resp


def _ollama_fn(**kwargs):
    return OllamaEmbeddingFunction(base_url="http://localhost:8000/v1", model="bge-m3", **kwargs)


def test_ollama_retries_on_connection_error_then_succeeds():
    """An isolated connection drop is retried, with no exception for the caller."""
    import requests
    fn = _ollama_fn()
    with patch("engine.document_rag.vectorstore.embedding_functions.time.sleep") as mock_sleep, \
         patch("requests.post") as mock_post:
        mock_post.side_effect = [
            requests.exceptions.ConnectionError("Remote end closed connection"),
            _ok_response([[0.1, 0.2]]),
        ]
        results = fn(["doc"])
    assert mock_post.call_count == 2
    assert mock_sleep.call_count == 1
    assert list(results[0]) == [0.1, 0.2]


def test_ollama_raises_after_max_retries():
    """After max_retries failures, the original error is raised (never masked)."""
    import requests
    fn = _ollama_fn(max_retries=3)
    with patch("engine.document_rag.vectorstore.embedding_functions.time.sleep"), \
         patch("requests.post") as mock_post:
        mock_post.side_effect = requests.exceptions.Timeout("read timed out")
        with pytest.raises(requests.exceptions.Timeout):
            fn(["doc"])
    assert mock_post.call_count == 3


def test_ollama_does_not_retry_http_errors():
    """An HTTP error (e.g. 404 model not found) is not retried."""
    import requests
    fn = _ollama_fn()
    with patch("engine.document_rag.vectorstore.embedding_functions.time.sleep") as mock_sleep, \
         patch("requests.post") as mock_post:
        resp = MagicMock()
        resp.raise_for_status.side_effect = requests.exceptions.HTTPError("404 model not found")
        mock_post.return_value = resp
        with pytest.raises(requests.exceptions.HTTPError):
            fn(["doc"])
    assert mock_post.call_count == 1
    mock_sleep.assert_not_called()


def test_ollama_batches_and_preserves_order():
    """40 texts with batch_size=16 give 3 calls (16, 16, 8), order preserved."""
    fn = _ollama_fn(batch_size=16)
    texts = [f"doc {i}" for i in range(40)]

    def fake_post(url, json=None, headers=None, timeout=None):
        return _ok_response([[float(t.split()[1])] for t in json["input"]])

    with patch("requests.post", side_effect=fake_post) as mock_post:
        results = fn(texts)
    assert mock_post.call_count == 3
    assert [len(c.kwargs["json"]["input"]) for c in mock_post.call_args_list] == [16, 16, 8]
    assert [r[0] for r in results] == [float(i) for i in range(40)]


def test_ollama_timeout_comes_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_TIMEOUT", 120.0)
    assert _ollama_fn().timeout == 120.0
    assert _ollama_fn(timeout=5).timeout == 5.0


def test_ollama_is_not_a_legacy_chroma_embedding_function():
    assert not _ollama_fn().is_legacy()


def test_ollama_name_is_callable_on_the_class():
    assert OllamaEmbeddingFunction.name() == "inference-server"


def test_ollama_config_round_trip_rebuilds_the_same_endpoint():
    fn = _ollama_fn(api_key="secret", timeout=7)
    rebuilt = OllamaEmbeddingFunction.build_from_config(fn.get_config())
    assert (rebuilt.endpoint, rebuilt.model, rebuilt.timeout) == (fn.endpoint, fn.model, fn.timeout)


def test_ollama_config_does_not_expose_the_api_key():
    config = _ollama_fn(api_key="secret").get_config()
    assert "secret" not in config.values()
    assert "api_key" not in config

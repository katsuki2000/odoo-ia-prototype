"""Shared test setup.

Embeddings go through the Ollama server; tests marked
embedding_server are skipped when it cannot be reached. The Odoo runtime is never contacted
except by tests marked integration.
"""

from pathlib import Path

import pytest
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / '.env')

from engine.config import settings  # noqa: E402

UNREACHABLE_ODOO_URL = "http://127.0.0.1:9"
EMBEDDING_PROBE_TIMEOUT_SECONDS = 5

def _embedding_server_error():
    """Return the failure of one real embedding call, or None when the server answers."""
    from engine.config import settings
    from engine.document_rag.vectorstore.embedding_functions import OllamaEmbeddingFunction

    try:
        OllamaEmbeddingFunction(
            base_url=settings.EMBEDDING_BASE_URL,
            model=settings.EMBEDDING_MODEL,
            api_key=settings.EMBEDDING_API_KEY,
            timeout=EMBEDDING_PROBE_TIMEOUT_SECONDS,
            max_retries=1,
        )(["ping"])
    except Exception as error:
        return error
    return None


def pytest_collection_modifyitems(items):
    needing = [item for item in items if item.get_closest_marker("embedding_server")]
    if not needing:
        return
    error = _embedding_server_error()
    if error is None:
        return
    skip = pytest.mark.skip(reason=f"embedding server unavailable ({type(error).__name__})")
    for item in needing:
        item.add_marker(skip)


@pytest.fixture(scope="module")
def offline_odoo_runtime():
    """Module-scoped fixtures run before function-scoped autouse ones, so a graph built
    in one needs this explicit request to stay independent of a running Odoo."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "ODOO_URL", UNREACHABLE_ODOO_URL)
        yield


@pytest.fixture(autouse=True)
def _no_reasoning_trace_file(monkeypatch):
    monkeypatch.setattr("engine.core.session.reasoning_trace_logger.REASONING_TRACE_ENABLED", False)


@pytest.fixture(autouse=True)
def _isolate_odoo_runtime(request, monkeypatch):
    if request.node.get_closest_marker("integration") is None:
        monkeypatch.setattr(settings, "ODOO_URL", UNREACHABLE_ODOO_URL)

from unittest.mock import patch

import pytest

from engine.config.runtime import RuntimeConfig, runtime_config
from engine.config.settings import DOCS_COLLECTION_NAME
from engine.document_rag.vectorstore.chroma_manager import COLLECTION_METADATA, ChromaManager


def test_new_collection_carries_only_the_shared_metadata(tmp_path):
    manager = ChromaManager(db_path=tmp_path)
    assert manager.collection.metadata == COLLECTION_METADATA


def test_recreated_collection_carries_the_same_metadata(tmp_path):
    manager = ChromaManager(db_path=tmp_path)
    manager.delete_collection()
    assert manager.collection.metadata == COLLECTION_METADATA


def test_stats_do_not_report_an_embedding_model(tmp_path):
    stats = ChromaManager(db_path=tmp_path).get_stats()
    assert "embedding_model" not in stats
    assert stats["collection_name"] == DOCS_COLLECTION_NAME


@pytest.mark.parametrize("url, host, port, secure", [
    ("http://chroma:8001", "chroma", 8001, False),
    ("https://chroma.example.com", "chroma.example.com", 443, True),
])
def test_a_vector_store_server_is_used_instead_of_a_local_folder(url, host, port, secure):
    with runtime_config(RuntimeConfig(chroma_url=url)), patch("chromadb.HttpClient") as client, \
         patch("chromadb.PersistentClient") as embedded:
        assert ChromaManager().url == url
    client.assert_called_once_with(host=host, port=port, ssl=secure)
    embedded.assert_not_called()

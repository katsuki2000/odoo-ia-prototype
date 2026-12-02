"""Metadata of the loaded chunks and handling of corrupt files."""

import os
import tempfile
import unittest


class TestIngestionPipeline(unittest.TestCase):
    """Metadata of the chunks returned by the loaders."""

    def test_metadata_schema_completeness(self):
        """Test that all ingested chunks have complete metadata."""
        with tempfile.NamedTemporaryFile(
            suffix=".txt", mode="w", delete=False
        ) as f:
            f.write("TEST DOCUMENT\n\nSection with content for testing metadata.")
            f.flush()
            txt_path = f.name

        try:
            from engine.document_rag.ingestion.wiki_loader import WikiLoader

            loader = WikiLoader()
            result = loader.load_text_file(txt_path)

            metadatas = result["metadatas"]

            # Verify metadata completeness
            required_fields = [
                "source",
                "type",
                "content_hash",
                "chunk_index",
                "total_chunks",
            ]

            for metadata in metadatas:
                for field in required_fields:
                    self.assertIn(
                        field,
                        metadata,
                        f"Missing required field: {field}",
                    )

        finally:
            os.unlink(txt_path)

    def test_chunk_metadata_consistency(self):
        """Test that chunk metadata is internally consistent."""
        with tempfile.NamedTemporaryFile(
            suffix=".txt", mode="w", delete=False
        ) as f:
            f.write("Section A\n\n" + "Content. " * 100)
            f.flush()
            txt_path = f.name

        try:
            from engine.document_rag.ingestion.wiki_loader import WikiLoader

            loader = WikiLoader(chunk_size=200, chunk_overlap=20)
            result = loader.load_text_file(txt_path)

            metadatas = result["metadatas"]

            # All chunks from same file should have same source
            sources = set(m["source"] for m in metadatas)
            self.assertEqual(len(sources), 1)

            # All chunks should have valid indices
            total_chunks = metadatas[0]["total_chunks"]
            for i, metadata in enumerate(metadatas):
                self.assertEqual(metadata["chunk_index"], i)
                self.assertEqual(metadata["total_chunks"], total_chunks)

        finally:
            os.unlink(txt_path)


class TestErrorHandling(unittest.TestCase):
    """Test error handling in ingestion pipeline."""

    def test_corrupt_file_handling(self):
        """Test handling of corrupt files."""
        from engine.document_rag.ingestion.pdf_loader import PDFLoader

        loader = PDFLoader()

        with tempfile.NamedTemporaryFile(
            suffix=".pdf", mode="wb", delete=False
        ) as f:
            f.write(b"not a valid pdf content")
            f.flush()
            pdf_path = f.name

        try:
            result = loader.load_and_chunk(pdf_path)
            self.assertIsNotNone(result)
            self.assertIn("chunks", result)

        finally:
            os.unlink(pdf_path)


if __name__ == "__main__":
    unittest.main()

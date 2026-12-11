"""
PDF document loader with OCR support for scanned PDFs.

Includes OCR utilities (extract_text_via_ocr, assess_ocr_quality) using
pytesseract and pdf2image for handling scanned documents.

Chunks documents with RecursiveCharacterTextSplitter (sizes from config.settings).
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import time
from pathlib import Path
from typing import Any, Optional

from ...config.settings import OCR_CACHE_DIR, OCR_PAGE_TIMEOUT_SECONDS, RAG_CHUNK_OVERLAP, RAG_CHUNK_SIZE
from ...core.deadline import DeadlineReached, call_timeout, ensure_time_left

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

try:
    import pytesseract
except ImportError:
    pytesseract = None

try:
    from PIL import Image
except ImportError:
    Image = None

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ..hashing import content_hash
from .scan_root import compute_source

logger = logging.getLogger(__name__)

def extract_pages_text(reader: Any) -> str:
    """Return the native text of every page of an open PDF, each page preceded by a marker."""
    text_parts = []
    for page_num, page in enumerate(reader.pages):
        try:
            text = page.extract_text()
            if text:
                text_parts.append(f"--- Page {page_num + 1} ---\n{text}")
        except Exception as e:
            logger.warning("Error extracting text from page %d: %s", page_num + 1, e)
    return "\n\n".join(text_parts)


def _page_count(pdf_path: Path, max_pages: int | None) -> int:
    from pdf2image import pdfinfo_from_path

    pages = int(pdfinfo_from_path(str(pdf_path), timeout=call_timeout(OCR_PAGE_TIMEOUT_SECONDS, 1.0))["Pages"])
    return min(pages, max_pages) if max_pages else pages


def _ocr_page(pdf_path: Path, page_num: int) -> str:
    """Text of one page; a page Tesseract cannot read in its time (or the time left of the job) is skipped."""
    from pdf2image import convert_from_path

    timeout = call_timeout(OCR_PAGE_TIMEOUT_SECONDS, 1.0)
    images = convert_from_path(str(pdf_path), first_page=page_num, last_page=page_num, timeout=timeout)
    try:
        return pytesseract.image_to_string(images[0], lang="fra+eng", config="--psm 1 --oem 3",
                                           timeout=call_timeout(OCR_PAGE_TIMEOUT_SECONDS, 1.0)) if images else ""
    except RuntimeError as error:  # pytesseract's timeout
        ensure_time_left(1.0)
        logger.warning("OCR of page %d stopped after %ss: %s", page_num, OCR_PAGE_TIMEOUT_SECONDS, error)
        return ""


def extract_text_via_ocr(pdf_path: str | Path, max_pages: int | None = None, cache: bool = False) -> str:
    """Extract text from the first max_pages pages (all by default) of a PDF via OCR (Tesseract), page by page.

    Each page is converted and read alone, so that memory stays bounded and a job deadline (core/deadline.py) stops the
    OCR between two pages. With `cache`, the pages read are kept in OCR_CACHE_DIR under the hash of the file, so that
    a long scan spread over several passes resumes where it stopped; the cache of a file is deleted once it is read.
    """
    if not pytesseract or not Image:
        logger.error("pytesseract or Pillow not available for OCR")
        return ""

    try:
        import pdf2image  # noqa: F401
    except ImportError:
        logger.error("pdf2image not installed, cannot perform OCR")
        return ""

    pdf_path = Path(pdf_path)
    cache_dir = OCR_CACHE_DIR / hashlib.sha256(pdf_path.read_bytes()).hexdigest() if cache else None
    try:
        pages = _page_count(pdf_path, max_pages)
    except Exception as e:
        logger.error("Error reading the pages of the PDF for OCR: %s", e)
        return ""
    logger.info("OCR of %d pages", pages)

    text_parts = []
    for page_num in range(1, pages + 1):
        ensure_time_left(OCR_PAGE_TIMEOUT_SECONDS / 4)
        cached = cache_dir / f"{page_num}.txt" if cache_dir else None
        if cached and cached.exists():
            text = cached.read_text(encoding="utf-8")
        else:
            try:
                text = _ocr_page(pdf_path, page_num)
            except DeadlineReached:
                raise
            except Exception as e:
                logger.warning("OCR failed on page %d: %s", page_num, e)
                text = ""
            if cached:
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.write_text(text, encoding="utf-8")
        if text.strip():
            text_parts.append(f"--- Page {page_num} (OCR) ---\n{text}")
    if cache_dir:
        shutil.rmtree(cache_dir, ignore_errors=True)
    return "\n\n".join(text_parts)


def prune_ocr_cache(retention_days: int) -> int:
    """Delete the pages cached for files whose OCR was left unfinished for longer than the retention."""
    cutoff = time.time() - retention_days * 86400
    deleted = 0
    for folder in OCR_CACHE_DIR.glob("*") if OCR_CACHE_DIR.exists() else []:
        try:
            if folder.stat().st_mtime < cutoff:
                shutil.rmtree(folder)
                deleted += 1
        except OSError as error:
            logger.error("Failed to delete the OCR cache %s: %s", folder.name, error)
    return deleted


def assess_ocr_quality(text: str) -> str:
    """Assess quality of OCR extraction (high or low)."""
    if not text.strip():
        return "low"

    words = text.split()
    if not words:
        return "low"

    avg_word_length = sum(len(w) for w in words) / len(words)
    if len(text) > 1000 and 3 < avg_word_length < 15:
        return "high"

    special_char_ratio = sum(1 for c in text if not c.isalnum() and c != " ") / len(text)
    if special_char_ratio > 0.5:
        return "low"

    return "high" if len(text) > 500 else "low"


class PDFLoader:
    """Loads and processes PDF documents with automatic OCR detection."""

    def __init__(
        self,
        chunk_size: int = RAG_CHUNK_SIZE,
        chunk_overlap: int = RAG_CHUNK_OVERLAP,
        ocr_threshold: float = 0.1,
    ):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.ocr_threshold = ocr_threshold

        self.splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", " ", ""],
        )

        if not PdfReader:
            logger.warning("pypdf not installed - PDF loading will fail")
        if not pytesseract:
            logger.warning("pytesseract not installed - OCR will be skipped")
        if not Image:
            logger.warning("Pillow not installed - Image conversion will fail")

    def load_and_chunk(
        self,
        pdf_path: str | Path,
        metadata: Optional[dict[str, Any]] = None,
        scan_root: Optional[str | Path] = None,
    ) -> dict[str, Any]:
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF not found: {pdf_path}")
        if not PdfReader:
            raise ImportError("pypdf is required for PDF loading")

        base_metadata = metadata or {}
        base_metadata.setdefault("source", compute_source(pdf_path, scan_root))
        base_metadata.setdefault("type", "doc_pdf")
        base_metadata["file_size"] = pdf_path.stat().st_size

        logger.info("Loading PDF: %s", pdf_path)
        try:
            reader = PdfReader(str(pdf_path))
            text = self._extract_text_from_pdf(reader)
            ocr_used = False
            ocr_quality = None
        except Exception as e:
            logger.warning("Error extracting text from %s: %s", pdf_path, e)
            text = ""
            ocr_used = False
            ocr_quality = None

        pdf_size = base_metadata.get("file_size", 1)
        text_extracted_ratio = len(text) / pdf_size if pdf_size > 0 else 0

        if text_extracted_ratio < self.ocr_threshold:
            logger.info("Low text extraction ratio (%.2f%%), attempting OCR", text_extracted_ratio * 100)
            if pytesseract and Image:
                ocr_text = self._extract_text_via_ocr(pdf_path)
                if ocr_text and len(ocr_text) > len(text):
                    text = ocr_text
                    ocr_used = True
                    ocr_quality = self._assess_ocr_quality(text)
                    logger.info("OCR extraction complete. Quality: %s", ocr_quality)
            else:
                logger.warning("pytesseract or Pillow not installed, skipping OCR")

        chunks = self.splitter.split_text(text) if text.strip() else []
        if not chunks:
            logger.warning("No text extracted from %s", pdf_path)

        metadatas = []
        for i, chunk in enumerate(chunks):
            chunk_metadata = base_metadata.copy()
            chunk_metadata.update(
                {
                    "chunk_index": i,
                    "total_chunks": len(chunks),
                    "content_hash": content_hash(chunk),
                    "ocr_processed": ocr_used,
                    "ocr_quality": ocr_quality,
                }
            )
            metadatas.append(chunk_metadata)

        return {
            "chunks": chunks,
            "metadatas": metadatas,
            "ocr_used": ocr_used,
            "ocr_quality": ocr_quality,
        }

    def _extract_text_from_pdf(self, reader: Any) -> str:
        return extract_pages_text(reader)

    def _extract_text_via_ocr(self, pdf_path: Path) -> str:
        # The documents of the knowledge base keep their progress between two synchronization passes.
        return extract_text_via_ocr(pdf_path, cache=True)

    @staticmethod
    def _assess_ocr_quality(text: str) -> str:
        return assess_ocr_quality(text)

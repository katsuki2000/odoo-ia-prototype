"""Text of a file attached to a conversation."""

import io
import tempfile
from pathlib import Path

from pypdf import PdfReader

from document_rag.ingestion.docx_reader import docx_to_markdown
from document_rag.ingestion.file_formats import SUPPORTED_EXTENSIONS
from document_rag.ingestion.pdf_loader import extract_pages_text


class UnsupportedAttachment(ValueError):
    pass


class UnreadableAttachment(ValueError):
    pass


def _docx_text(content: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix='.docx') as file:
        file.write(content)
        file.flush()
        return docx_to_markdown(file.name)


def read_attachment(filename: str, content: bytes) -> str:
    """Text of a PDF, DOCX, TXT or MD file; scanned pages are not read (no OCR)."""
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedAttachment(extension)
    try:
        if extension == '.pdf':
            text = extract_pages_text(PdfReader(io.BytesIO(content)))
        elif extension == '.docx':
            text = _docx_text(content)
        else:
            text = content.decode('utf-8', errors='replace')
    except Exception as error:
        raise UnreadableAttachment(filename) from error
    if not text.strip():
        raise UnreadableAttachment(filename)
    return text.strip()

"""Text of a file attached to a conversation."""

import io
import tempfile
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

import config.settings as settings
from document_rag.attachments.vision import IMAGE_EXTENSIONS, read_image
from document_rag.ingestion.docx_reader import docx_to_markdown
from document_rag.ingestion.file_formats import SUPPORTED_EXTENSIONS
from document_rag.ingestion.pdf_loader import extract_pages_text, extract_text_via_ocr


class UnsupportedAttachment(ValueError):
    pass


class UnreadableAttachment(ValueError):
    pass


def _read_from_temp_file(content: bytes, suffix: str, read) -> str:
    with tempfile.NamedTemporaryFile(suffix=suffix) as file:
        file.write(content)
        file.flush()
        return read(file.name)


def _pdf_text(content: bytes) -> str:
    """Native text, or an OCR of the first pages when the PDF is a scan."""
    text = extract_pages_text(PdfReader(io.BytesIO(content)))
    return text or _read_from_temp_file(
        content, '.pdf', lambda path: extract_text_via_ocr(path, settings.ATTACHMENT_MAX_OCR_PAGES))


def read_attachment(filename: str, content: bytes) -> str:
    """Text of a PDF (OCR if scanned), DOCX, TXT or MD file, or of an image read by the vision model."""
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS | IMAGE_EXTENSIONS:
        raise UnsupportedAttachment(extension)
    try:
        if extension in IMAGE_EXTENSIONS:
            text = read_image(Image.open(io.BytesIO(content)))
        elif extension == '.pdf':
            text = _pdf_text(content)
        elif extension == '.docx':
            text = _read_from_temp_file(content, '.docx', docx_to_markdown)
        else:
            text = content.decode('utf-8', errors='replace')
    except Exception as error:
        raise UnreadableAttachment(filename) from error
    if not text.strip():
        raise UnreadableAttachment(filename)
    return text.strip()

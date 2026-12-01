"""Reading and ephemeral storage of the files attached to a conversation."""

import io

import docx
import pytest
from PIL import Image
from pypdf import PdfWriter

from engine.config import settings
from engine.document_rag.attachments import reader, store
from engine.document_rag.attachments.reader import UnreadableAttachment, UnsupportedAttachment, read_attachment


@pytest.fixture(autouse=True)
def empty_store():
    store._ATTACHMENTS.clear()
    yield
    store._ATTACHMENTS.clear()


def test_text_and_markdown_files_are_decoded():
    assert read_attachment('note.TXT', ' hello\n'.encode()) == 'hello'
    assert read_attachment('note.md', '# Titre'.encode()) == '# Titre'


def test_docx_text_is_extracted(tmp_path):
    path = tmp_path / 'a.docx'
    document = docx.Document()
    document.add_paragraph('contenu du bon de commande')
    document.save(path)
    assert 'contenu du bon de commande' in read_attachment('a.docx', path.read_bytes())


def _png(color='white'):
    buffer = io.BytesIO()
    Image.new('RGB', (40, 20), color).save(buffer, format='PNG')
    return buffer.getvalue()


@pytest.fixture
def vision(monkeypatch):
    seen = []
    monkeypatch.setattr(reader, 'read_image', lambda image: seen.append(image.size) or 'texte de l image')
    return seen


def test_image_is_transcribed_by_the_vision_model(vision):
    assert read_attachment('scan.JPG', _png()) == 'texte de l image'
    assert vision == [(40, 20)]


def test_scanned_pdf_is_read_by_ocr_up_to_the_page_limit(monkeypatch):
    calls = []
    monkeypatch.setattr(reader, 'extract_text_via_ocr', lambda path, max_pages: calls.append((path, max_pages)) or 'texte ocr')
    pdf = PdfWriter()
    pdf.add_blank_page(40, 20)
    buffer = io.BytesIO()
    pdf.write(buffer)
    assert read_attachment('scan.pdf', buffer.getvalue()) == 'texte ocr'
    assert [max_pages for _, max_pages in calls] == [settings.ATTACHMENT_MAX_OCR_PAGES]


def test_pdf_with_native_text_is_not_ocred(monkeypatch):
    monkeypatch.setattr(reader, 'extract_text_via_ocr', lambda *args: pytest.fail('OCR must not run'))
    monkeypatch.setattr(reader, 'extract_pages_text', lambda pdf: '--- Page 1 ---\nbon de commande')
    pdf = PdfWriter()
    pdf.add_blank_page(40, 20)
    buffer = io.BytesIO()
    pdf.write(buffer)
    assert 'bon de commande' in read_attachment('a.pdf', buffer.getvalue())


def test_unsupported_extension_is_refused():
    with pytest.raises(UnsupportedAttachment):
        read_attachment('archive.zip', b'x')


@pytest.mark.parametrize('name,content', [('empty.txt', b'  \n'), ('broken.pdf', b'not a pdf'), ('broken.docx', b'zip?')])
def test_file_without_readable_text_is_refused(name, content):
    with pytest.raises(UnreadableAttachment):
        read_attachment(name, content)


def test_chunks_carry_the_file_name_as_source():
    store.add_attachment('s1', 'rules.txt', 'first rule', owner_uid=7)
    [chunk] = store.attachment_chunks('s1', owner_uid=7)
    assert chunk['document'] == 'first rule'
    assert chunk['metadata'] == {'source': 'rules.txt', 'title': 'rules.txt', 'type': 'attachment'}


def test_text_over_the_limit_is_cut_and_reported(monkeypatch):
    monkeypatch.setattr(store, 'ATTACHMENT_MAX_CHARS', 10)
    assert store.add_attachment('s1', 'long.txt', 'x' * 11, owner_uid=7) is True
    assert sum(len(chunk['document']) for chunk in store.attachment_chunks('s1', owner_uid=7)) == 10
    assert store.add_attachment('s1', 'short.txt', 'x' * 10, owner_uid=7) is False


def test_attachments_are_private_to_their_owner_and_conversation():
    store.add_attachment('s1', 'a.txt', 'secret', owner_uid=7)
    assert store.attachment_chunks('s1', owner_uid=8) == []
    assert store.attachment_chunks('s2', owner_uid=7) == []


def test_file_count_is_limited_but_a_name_can_be_replaced():
    for index in range(settings.ATTACHMENT_MAX_PER_SESSION):
        store.add_attachment('s1', f'{index}.txt', 'text', owner_uid=7)
    with pytest.raises(store.AttachmentLimitReached):
        store.add_attachment('s1', 'extra.txt', 'text', owner_uid=7)
    store.add_attachment('s1', '0.txt', 'new text', owner_uid=7)
    assert 'new text' in [chunk['document'] for chunk in store.attachment_chunks('s1', owner_uid=7)]


def test_removed_file_leaves_the_conversation():
    store.add_attachment('s1', 'a.txt', 'text', owner_uid=7)
    store.remove_attachment('s1', 'a.txt', owner_uid=7)
    store.remove_attachment('s1', 'unknown.txt', owner_uid=7)
    assert store.attachment_chunks('s1', owner_uid=7) == []

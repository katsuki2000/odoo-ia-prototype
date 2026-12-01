"""Reading and ephemeral storage of the files attached to a conversation."""

import base64
import io

import docx
import pytest
from PIL import Image
from pypdf import PdfWriter

from engine.config import settings
from engine.core.graph.verify_node import _cites_an_image
from engine.core.schemas import AssistantResponse, SourceReference
from engine.document_rag.attachments import attach, reader, store
from engine.document_rag.attachments.attach import AttachmentTooLarge, InvalidAttachment, attach_file
from engine.document_rag.attachments.store import Attachment
from engine.document_rag.attachments.reader import UnreadableAttachment, UnsupportedAttachment, read_attachment
from engine.document_rag.generation.generate_helpers import build_source_aliases, format_context, question_content
from engine.document_rag.generation.prompts import DOCUMENTARY_RAG_SYSTEM_PROMPT


@pytest.fixture(autouse=True)
def empty_store():
    store._ATTACHMENTS.clear()
    yield
    store._ATTACHMENTS.clear()


def test_text_and_markdown_files_are_decoded():
    assert read_attachment('note.TXT', ' hello\n'.encode()) == Attachment(text='hello')
    assert read_attachment('note.md', '# Titre'.encode()) == Attachment(text='# Titre')


def test_docx_text_is_extracted(tmp_path):
    path = tmp_path / 'a.docx'
    document = docx.Document()
    document.add_paragraph('contenu du bon de commande')
    document.save(path)
    assert 'contenu du bon de commande' in read_attachment('a.docx', path.read_bytes()).text


def _png(color='white'):
    buffer = io.BytesIO()
    Image.new('RGB', (40, 20), color).save(buffer, format='PNG')
    return buffer.getvalue()


def test_image_is_kept_as_an_image():
    attachment = read_attachment('scan.JPG', _png())
    assert attachment.image_url.startswith('data:image/png;base64,')
    assert attachment.text == ''


def test_scanned_pdf_is_read_by_ocr_up_to_the_page_limit(monkeypatch):
    calls = []
    monkeypatch.setattr(reader, 'extract_text_via_ocr', lambda path, max_pages: calls.append((path, max_pages)) or 'texte ocr')
    pdf = PdfWriter()
    pdf.add_blank_page(40, 20)
    buffer = io.BytesIO()
    pdf.write(buffer)
    assert read_attachment('scan.pdf', buffer.getvalue()) == Attachment(text='texte ocr')
    assert [max_pages for _, max_pages in calls] == [settings.ATTACHMENT_MAX_OCR_PAGES]


def test_pdf_with_native_text_is_not_ocred(monkeypatch):
    monkeypatch.setattr(reader, 'extract_text_via_ocr', lambda *args: pytest.fail('OCR must not run'))
    monkeypatch.setattr(reader, 'extract_pages_text', lambda pdf: '--- Page 1 ---\nbon de commande')
    pdf = PdfWriter()
    pdf.add_blank_page(40, 20)
    buffer = io.BytesIO()
    pdf.write(buffer)
    assert 'bon de commande' in read_attachment('a.pdf', buffer.getvalue()).text


def test_unsupported_extension_is_refused():
    with pytest.raises(UnsupportedAttachment):
        read_attachment('archive.zip', b'x')


@pytest.mark.parametrize('name,content', [('empty.txt', b'  \n'), ('broken.pdf', b'not a pdf'), ('broken.docx', b'zip?')])
def test_file_without_readable_text_is_refused(name, content):
    with pytest.raises(UnreadableAttachment):
        read_attachment(name, content)


def test_chunks_carry_the_file_name_as_source():
    store.add_attachment('s1', 'rules.txt', Attachment(text='first rule'), owner_uid=7)
    [chunk] = store.attachment_chunks('s1', owner_uid=7)
    assert chunk['document'] == 'first rule'
    assert chunk['metadata'] == {'source': 'rules.txt', 'title': 'rules.txt', 'type': 'attachment'}


def test_text_over_the_limit_is_cut_and_reported(monkeypatch):
    monkeypatch.setattr(store, 'ATTACHMENT_MAX_CHARS', 10)
    assert store.add_attachment('s1', 'long.txt', Attachment(text='x' * 11), owner_uid=7) is True
    assert sum(len(chunk['document']) for chunk in store.attachment_chunks('s1', owner_uid=7)) == 10
    assert store.add_attachment('s1', 'short.txt', Attachment(text='x' * 10), owner_uid=7) is False


def test_attachments_are_private_to_their_owner_and_conversation():
    store.add_attachment('s1', 'a.txt', Attachment(text='secret'), owner_uid=7)
    assert store.attachment_chunks('s1', owner_uid=8) == []
    assert store.attachment_chunks('s2', owner_uid=7) == []


def test_file_count_is_limited_but_a_name_can_be_replaced():
    for index in range(settings.ATTACHMENT_MAX_PER_SESSION):
        store.add_attachment('s1', f'{index}.txt', Attachment(text='text'), owner_uid=7)
    with pytest.raises(store.AttachmentLimitReached):
        store.add_attachment('s1', 'extra.txt', Attachment(text='text'), owner_uid=7)
    store.add_attachment('s1', '0.txt', Attachment(text='new text'), owner_uid=7)
    assert 'new text' in [chunk['document'] for chunk in store.attachment_chunks('s1', owner_uid=7)]


def test_removed_file_leaves_the_conversation():
    store.add_attachment('s1', 'a.txt', Attachment(text='text'), owner_uid=7)
    store.remove_attachment('s1', 'a.txt', owner_uid=7)
    store.remove_attachment('s1', 'unknown.txt', owner_uid=7)
    assert store.attachment_chunks('s1', owner_uid=7) == []


def _base64(content):
    return base64.b64encode(content).decode()


def test_attached_file_is_stored_under_its_base_name():
    assert attach_file('s1', 'C:\\docs\\note.txt', _base64(b'hello'), owner_uid=7) == {
        'name': 'note.txt', 'characters': 5, 'truncated': False}
    assert store.attachment_chunks('s1', owner_uid=7)[0]['document'] == 'hello'


def test_invalid_base64_is_refused():
    with pytest.raises(InvalidAttachment):
        attach_file('s1', 'a.txt', '%%%', owner_uid=7)


def test_oversized_upload_is_refused_before_it_is_decoded(monkeypatch):
    monkeypatch.setattr(attach, 'ATTACHMENT_MAX_BYTES', 3)
    with pytest.raises(AttachmentTooLarge):
        attach_file('s1', 'a.txt', _base64(b'x' * 100), owner_uid=7)


def test_unusable_files_are_not_stored():
    with pytest.raises(UnsupportedAttachment):
        attach_file('s1', 'a.zip', _base64(b'x'), owner_uid=7)
    with pytest.raises(UnreadableAttachment):
        attach_file('s1', 'a.txt', _base64(b'  '), owner_uid=7)
    assert store.attachment_chunks('s1', owner_uid=7) == []


def test_context_names_the_file_the_user_attached_and_only_that_one():
    store.add_attachment('s1', 'notes.txt', Attachment(text='Le code est 48213.'), owner_uid=7)
    drive_chunk = {'document': 'Guide de facturation', 'metadata': {'source': 'https://drive/x', 'title': 'Guide', 'type': 'document'}}
    context = format_context(build_source_aliases(store.attachment_chunks('s1', owner_uid=7) + [drive_chunk]))
    assert context.startswith("[Source S1]\n(Fichier joint par l'utilisateur à cette conversation : notes.txt)\nLe code est 48213.")
    assert "[Source S2]\nGuide de facturation" in context


def test_prompt_tells_the_model_what_a_file_attached_by_the_user_is():
    assert "Fichier joint par l'utilisateur" in DOCUMENTARY_RAG_SYSTEM_PROMPT


def test_question_carries_the_images_and_says_which_files_came_with_it():
    store.add_attachment('s1', 'old.txt', Attachment(text='note'), owner_uid=7)
    store.mark_attachments_sent('s1', owner_uid=7)
    store.add_attachment('s1', 'photo.jpg', Attachment(image_url='data:image/png;base64,AA'), owner_uid=7)
    text, image = question_content("c'est quoi ?", store.attachment_chunks('s1', owner_uid=7))
    assert text['text'] == ("c'est quoi ?\n(Fichiers joints à ce message : photo.jpg)\n"
                            "(Fichiers joints plus tôt dans la conversation : old.txt)")
    assert image == {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AA'}}


def test_question_without_attachment_is_sent_as_it_is():
    assert question_content('q', [{'document': 'drive', 'metadata': {'type': 'document'}}]) == 'q'


@pytest.mark.parametrize('cited,skipped', [('photo.jpg', True), ('https://drive/x', False)])
def test_only_an_answer_citing_an_image_escapes_the_text_verification(cited, skipped):
    response = AssistantResponse(answer='a', confidence=1.0,
                                 sources=[SourceReference(source=cited, doc_type='attachment', title=cited, snippet='')])
    chunks = [{'image_url': 'data:image/png;base64,AA', 'metadata': {'source': 'photo.jpg'}}]
    assert _cites_an_image({'response': response, 'retrieved_chunks': chunks}) is skipped

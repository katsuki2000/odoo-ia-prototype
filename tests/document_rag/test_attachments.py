"""Reading of the files attached to a conversation and how the engine uses them."""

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
from engine.document_rag.attachments.attach import AttachmentTooLarge, InvalidAttachment, read_upload
from engine.document_rag.attachments.message import ATTACHMENT_RULES, question_content
from engine.document_rag.attachments.store import Attachment
from engine.document_rag.attachments.reader import UnreadableAttachment, UnsupportedAttachment, read_attachment
from engine.document_rag.generation.generate_helpers import build_source_aliases, format_context
from engine.document_rag.generation.prompts import DOCUMENTARY_RAG_SYSTEM_PROMPT
from engine.erp_data.agent.orm_agent_helpers import FileQueryPlan, QueryPlan, answered_without_reading
from engine.erp_data.agent.orm_agent_node import _file_sources
from engine.erp_data.agent.prompts import build_orm_agent_messages


def _chunks(*files):
    return store.attachment_chunks(list(files))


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
    [chunk] = _chunks(('rules.txt', Attachment(text='first rule')))
    assert chunk['document'] == 'first rule'
    assert chunk['metadata'] == {'source': 'rules.txt', 'title': 'rules.txt', 'type': 'attachment'}


def _base64(content):
    return base64.b64encode(content).decode()


def test_an_uploaded_file_is_read_under_its_base_name():
    assert read_upload('C:\\docs\\note.txt', _base64(b'hello')) == ('note.txt', Attachment(text='hello'), False)


def test_text_over_the_limit_is_cut_and_reported(monkeypatch):
    monkeypatch.setattr(attach, 'ATTACHMENT_MAX_CHARS', 10)
    assert read_upload('long.txt', _base64(b'x' * 11)) == ('long.txt', Attachment(text='x' * 10), True)
    assert read_upload('short.txt', _base64(b'x' * 10))[2] is False


def test_invalid_base64_is_refused():
    with pytest.raises(InvalidAttachment):
        read_upload('a.txt', '%%%')


def test_oversized_upload_is_refused_before_it_is_decoded(monkeypatch):
    monkeypatch.setattr(attach, 'ATTACHMENT_MAX_BYTES', 3)
    with pytest.raises(AttachmentTooLarge):
        read_upload('a.txt', _base64(b'x' * 100))


def test_unusable_files_are_refused():
    with pytest.raises(UnsupportedAttachment):
        read_upload('a.zip', _base64(b'x'))
    with pytest.raises(UnreadableAttachment):
        read_upload('a.txt', _base64(b'  '))


def test_context_keeps_the_user_files_apart_from_the_knowledge_base():
    drive_chunk = {'document': 'Guide de facturation', 'metadata': {'source': 'https://drive/x', 'title': 'Guide', 'type': 'document'}}
    context = format_context(build_source_aliases(_chunks(('notes.txt', Attachment(text='Le code est 48213.'))) + [drive_chunk]))
    files, company = context.split("## Base de connaissance de l'entreprise")
    assert "(Fichier : notes.txt)\nLe code est 48213." in files
    assert 'Guide de facturation' in company and 'Guide de facturation' not in files
    assert format_context(build_source_aliases([drive_chunk])) == '[Source S1]\nGuide de facturation\n\n'


def test_both_modes_give_the_model_the_same_rules_about_user_files():
    assert '{attachment_rules}' in DOCUMENTARY_RAG_SYSTEM_PROMPT
    chunks = _chunks(('notes.txt', Attachment(text='code 48213')))
    messages = build_orm_agent_messages('q', attachments=chunks)
    assert any(message.content == ATTACHMENT_RULES for message in messages)
    assert 'code 48213' in messages[-1].content
    assert all(message.content != ATTACHMENT_RULES for message in build_orm_agent_messages('q'))


def test_a_question_answered_by_the_files_is_not_forced_to_read_odoo():
    plan = {'subject': 's', 'result_kind': 'detail', 'answer_language': 'fr'}
    assert answered_without_reading(QueryPlan(**plan), [])
    assert not answered_without_reading(FileQueryPlan(**plan, file_use='only'), [])
    assert answered_without_reading(FileQueryPlan(**plan, file_use='with_odoo'), [])


def test_question_carries_the_images_and_says_which_files_came_with_it():
    text, image = question_content("c'est quoi ?", _chunks(
        ('old.txt', Attachment(text='note', is_new=False)),
        ('photo.jpg', Attachment(image_url='data:image/png;base64,AA'))))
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
    assert _cites_an_image({'response': response, 'attachment_chunks': chunks}) is skipped


@pytest.mark.parametrize('use,cited', [('only', ['photo.jpg']), ('with_odoo', ['photo.jpg']), ('none', [])])
def test_system_mode_cites_the_user_files_only_when_the_answer_rests_on_them(use, cited):
    chunks = _chunks(('photo.jpg', Attachment(image_url='data:image/png;base64,AA')))
    plan = FileQueryPlan(subject='s', result_kind='detail', answer_language='fr', file_use=use)
    assert [source.title for source in _file_sources(plan, chunks)] == cited

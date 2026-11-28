"""Reading and ephemeral storage of the files attached to a conversation."""

import docx
import pytest

from config import settings
from document_rag.attachments import store
from document_rag.attachments.reader import UnreadableAttachment, UnsupportedAttachment, read_attachment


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


def test_unsupported_extension_is_refused():
    with pytest.raises(UnsupportedAttachment):
        read_attachment('image.png', b'x')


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

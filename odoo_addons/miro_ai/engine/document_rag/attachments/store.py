"""In-memory store of the files attached to a conversation, namespaced by owner and bounded like the chat history."""

import threading
from collections import OrderedDict
from dataclasses import dataclass, replace

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ...config.settings import (
    ATTACHMENT_CHUNK_CHARS, ATTACHMENT_MAX_CHARS, ATTACHMENT_MAX_PER_SESSION, RAG_CHUNK_OVERLAP, SESSION_MAX_COUNT,
)

OwnerUid = int | str
ATTACHMENT_TYPE = 'attachment'



@dataclass(frozen=True)
class Attachment:
    """Content of an attached file: the text of a document, or the data URL of an image."""
    text: str = ''
    image_url: str = ''
    is_new: bool = True


_ATTACHMENTS: "OrderedDict[tuple[OwnerUid, str], dict[str, Attachment]]" = OrderedDict()
_LOCK = threading.Lock()
_SPLITTER = RecursiveCharacterTextSplitter(chunk_size=ATTACHMENT_CHUNK_CHARS, chunk_overlap=RAG_CHUNK_OVERLAP)


class AttachmentLimitReached(Exception):
    pass


def _key(session_id: str, owner_uid: OwnerUid) -> tuple[OwnerUid, str]:
    if owner_uid is None or str(owner_uid).strip() == '':
        raise ValueError('owner_uid is required')
    return owner_uid, session_id


def add_attachment(session_id: str, name: str, content: Attachment, *, owner_uid: OwnerUid) -> bool:
    """Store a file, its text cut to the limit; True when it was cut. Re-adding a name replaces it."""
    key = _key(session_id, owner_uid)
    with _LOCK:
        files = _ATTACHMENTS.setdefault(key, {})
        if name not in files and len(files) >= ATTACHMENT_MAX_PER_SESSION:
            raise AttachmentLimitReached(name)
        files[name] = replace(content, text=content.text[:ATTACHMENT_MAX_CHARS])
        _ATTACHMENTS.move_to_end(key)
        while len(_ATTACHMENTS) > SESSION_MAX_COUNT:
            _ATTACHMENTS.popitem(last=False)
    return len(content.text) > ATTACHMENT_MAX_CHARS


def remove_attachment(session_id: str, name: str, *, owner_uid: OwnerUid) -> None:
    with _LOCK:
        _ATTACHMENTS.get(_key(session_id, owner_uid), {}).pop(name, None)


def mark_attachments_sent(session_id: str, *, owner_uid: OwnerUid) -> None:
    """Record that the files went with an answered question."""
    with _LOCK:
        files = _ATTACHMENTS.get(_key(session_id, owner_uid), {})
        for name, content in files.items():
            files[name] = replace(content, is_new=False)


def attachment_chunks(session_id: str, *, owner_uid: OwnerUid) -> list[dict]:
    """The attached files as retrieval chunks, ready to join the passages of the documentary answer."""
    with _LOCK:
        files = dict(_ATTACHMENTS.get(_key(session_id, owner_uid), {}))
    return [
        {'id': f'attachment:{name}:{index}', 'document': piece, 'score': 1.0,
         'image_url': content.image_url, 'is_new': content.is_new,
         'metadata': {'source': name, 'title': name, 'type': ATTACHMENT_TYPE}}
        for name, content in files.items()
        for index, piece in enumerate(_SPLITTER.split_text(content.text) or [''])
    ]

"""In-memory store of the files attached to a conversation, namespaced by owner and bounded like the chat history."""

import threading
from collections import OrderedDict

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ...config.settings import (
    ATTACHMENT_CHUNK_CHARS, ATTACHMENT_MAX_CHARS, ATTACHMENT_MAX_PER_SESSION, RAG_CHUNK_OVERLAP, SESSION_MAX_COUNT,
)

OwnerUid = int | str
ATTACHMENT_TYPE = 'attachment'

_ATTACHMENTS: "OrderedDict[tuple[OwnerUid, str], dict[str, str]]" = OrderedDict()
_LOCK = threading.Lock()
_SPLITTER = RecursiveCharacterTextSplitter(chunk_size=ATTACHMENT_CHUNK_CHARS, chunk_overlap=RAG_CHUNK_OVERLAP)


class AttachmentLimitReached(Exception):
    pass


def _key(session_id: str, owner_uid: OwnerUid) -> tuple[OwnerUid, str]:
    if owner_uid is None or str(owner_uid).strip() == '':
        raise ValueError('owner_uid is required')
    return owner_uid, session_id


def add_attachment(session_id: str, name: str, text: str, *, owner_uid: OwnerUid) -> bool:
    """Store the text of a file, cut to the limit; True when it was cut. Re-adding a name replaces it."""
    key = _key(session_id, owner_uid)
    with _LOCK:
        files = _ATTACHMENTS.setdefault(key, {})
        if name not in files and len(files) >= ATTACHMENT_MAX_PER_SESSION:
            raise AttachmentLimitReached(name)
        files[name] = text[:ATTACHMENT_MAX_CHARS]
        _ATTACHMENTS.move_to_end(key)
        while len(_ATTACHMENTS) > SESSION_MAX_COUNT:
            _ATTACHMENTS.popitem(last=False)
    return len(text) > ATTACHMENT_MAX_CHARS


def remove_attachment(session_id: str, name: str, *, owner_uid: OwnerUid) -> None:
    with _LOCK:
        _ATTACHMENTS.get(_key(session_id, owner_uid), {}).pop(name, None)


def attachment_chunks(session_id: str, *, owner_uid: OwnerUid) -> list[dict]:
    """The attached files as retrieval chunks, ready to join the passages of the documentary answer."""
    with _LOCK:
        files = dict(_ATTACHMENTS.get(_key(session_id, owner_uid), {}))
    return [
        {'id': f'attachment:{name}:{index}', 'document': piece, 'score': 1.0,
         'metadata': {'source': name, 'title': name, 'type': ATTACHMENT_TYPE}}
        for name, text in files.items()
        for index, piece in enumerate(_SPLITTER.split_text(text))
    ]

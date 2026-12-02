"""The files attached to a conversation, as retrieval chunks; they are stored by `miro.ai.attachment`."""

from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ...config.settings import ATTACHMENT_CHUNK_CHARS, RAG_CHUNK_OVERLAP

ATTACHMENT_TYPE = 'attachment'


@dataclass(frozen=True)
class Attachment:
    """Content of an attached file: the text of a document, or the data URL of an image."""
    text: str = ''
    image_url: str = ''
    is_new: bool = True


class AttachmentLimitReached(Exception):
    pass


_SPLITTER = RecursiveCharacterTextSplitter(chunk_size=ATTACHMENT_CHUNK_CHARS, chunk_overlap=RAG_CHUNK_OVERLAP)


def attachment_chunks(attachments: list[tuple[str, Attachment]]) -> list[dict]:
    """The attached (name, content) pairs as retrieval chunks, ready to join the passages of the documentary answer."""
    return [
        {'id': f'attachment:{name}:{index}', 'document': piece, 'score': 1.0,
         'image_url': content.image_url, 'is_new': content.is_new,
         'metadata': {'source': name, 'title': name, 'type': ATTACHMENT_TYPE}}
        for name, content in attachments
        for index, piece in enumerate(_SPLITTER.split_text(content.text) or [''])
    ]

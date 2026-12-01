"""Attach a file received as base64 to a conversation."""

import base64
import binascii
from pathlib import PurePosixPath

from .reader import read_attachment
from .store import add_attachment
from ...config.settings import ATTACHMENT_MAX_BYTES, ATTACHMENT_MAX_CHARS


class AttachmentTooLarge(ValueError):
    pass


class InvalidAttachment(ValueError):
    pass


def attach_file(session_id: str, filename: str, content_base64: str, *, owner_uid: int) -> dict:
    """Read a file and keep its content for the documentary answers of this conversation only."""
    if len(content_base64) > ATTACHMENT_MAX_BYTES * 4 // 3 + 4:
        raise AttachmentTooLarge(filename)
    try:
        content = base64.b64decode(content_base64, validate=True)
    except binascii.Error:
        raise InvalidAttachment(filename) from None
    name = PurePosixPath(filename.replace('\\', '/')).name
    attachment = read_attachment(name, content)
    truncated = add_attachment(session_id, name, attachment, owner_uid=owner_uid)
    return {'name': name, 'characters': min(len(attachment.text), ATTACHMENT_MAX_CHARS), 'truncated': truncated}

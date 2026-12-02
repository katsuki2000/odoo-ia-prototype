"""Read a file received as base64 for a conversation."""

import base64
import binascii
from dataclasses import replace
from pathlib import PurePosixPath

from .reader import read_attachment
from .store import Attachment
from ...config.settings import ATTACHMENT_MAX_BYTES, ATTACHMENT_MAX_CHARS


class AttachmentTooLarge(ValueError):
    pass


class InvalidAttachment(ValueError):
    pass


def read_upload(filename: str, content_base64: str) -> tuple[str, Attachment, bool]:
    """Read a file: its name, its content cut to the limit, and whether it was cut."""
    if len(content_base64) > ATTACHMENT_MAX_BYTES * 4 // 3 + 4:
        raise AttachmentTooLarge(filename)
    try:
        content = base64.b64decode(content_base64, validate=True)
    except binascii.Error:
        raise InvalidAttachment(filename) from None
    name = PurePosixPath(filename.replace('\\', '/')).name
    attachment = read_attachment(name, content)
    return name, replace(attachment, text=attachment.text[:ATTACHMENT_MAX_CHARS]), len(attachment.text) > ATTACHMENT_MAX_CHARS

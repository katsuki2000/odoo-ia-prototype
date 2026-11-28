"""Decoding of base64 uploads with a size limit."""

import base64
import binascii

from fastapi import HTTPException


def decode_upload(content_base64: str, max_bytes: int) -> bytes:
    if len(content_base64) > max_bytes * 4 // 3 + 4:
        raise HTTPException(status_code=413, detail='Upload too large.')
    try:
        return base64.b64decode(content_base64, validate=True)
    except binascii.Error:
        raise HTTPException(status_code=400, detail='Invalid base64 content.') from None

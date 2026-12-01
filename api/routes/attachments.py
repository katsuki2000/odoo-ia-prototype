"""Files attached to a conversation (/api/v1/sessions/{session_id}/attachments)."""

from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException, Response

from api.auth import get_current_user
from api.schemas import AttachmentUploadV1, AttachmentV1
from api.uploads import decode_upload
from config.settings import ATTACHMENT_MAX_BYTES, ATTACHMENT_MAX_CHARS
from document_rag.attachments.reader import UnreadableAttachment, UnsupportedAttachment, read_attachment
from document_rag.attachments.store import AttachmentLimitReached, add_attachment, remove_attachment

router = APIRouter(prefix='/api/v1')


@router.post('/sessions/{session_id}/attachments', response_model=AttachmentV1)
def attach_file(session_id: str, upload: AttachmentUploadV1, user: dict = Depends(get_current_user)):
    """Read a file and keep its content for the documentary answers of this conversation only."""
    content = decode_upload(upload.content_base64, ATTACHMENT_MAX_BYTES)
    name = PurePosixPath(upload.filename.replace('\\', '/')).name
    try:
        attachment = read_attachment(name, content)
    except UnsupportedAttachment:
        raise HTTPException(status_code=415, detail='Unsupported file type.') from None
    except UnreadableAttachment:
        raise HTTPException(status_code=422, detail='No readable text in this file.') from None
    try:
        truncated = add_attachment(session_id, name, attachment, owner_uid=user['uid'])
    except AttachmentLimitReached:
        raise HTTPException(status_code=409, detail='Too many files attached.') from None
    return AttachmentV1(name=name, characters=min(len(attachment.text), ATTACHMENT_MAX_CHARS), truncated=truncated)


@router.delete('/sessions/{session_id}/attachments/{name}', status_code=204)
def detach_file(session_id: str, name: str, user: dict = Depends(get_current_user)):
    remove_attachment(session_id, name, owner_uid=user['uid'])
    return Response(status_code=204)

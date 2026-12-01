"""Voice dictation (/api/v1/transcriptions)."""

from fastapi import APIRouter, Depends, HTTPException, Request

from api.auth import get_current_user
from api.language import request_language
from api.schemas import TranscriptionRequestV1, TranscriptionV1
from api.uploads import decode_upload
from engine.config.settings import STT_MAX_AUDIO_BYTES
from engine.core.speech import transcribe

router = APIRouter(prefix='/api/v1')


@router.post('/transcriptions', response_model=TranscriptionV1, dependencies=[Depends(get_current_user)])
def transcribe_audio(request: TranscriptionRequestV1, http_request: Request):
    """Text of a recorded question, to be reviewed by the user before it is sent."""
    audio = decode_upload(request.audio_base64, STT_MAX_AUDIO_BYTES)
    language = request_language(request.language, http_request.headers.get('accept-language'))
    try:
        return TranscriptionV1(text=transcribe(audio, language and language.split('_')[0].lower()))
    except ValueError:
        raise HTTPException(status_code=422, detail='Unreadable audio or unsupported language.') from None

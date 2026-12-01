"""Local speech-to-text (faster-whisper): audio never leaves the server."""

import io
from functools import lru_cache

from ..config.settings import STT_MODEL


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel
    return WhisperModel(STT_MODEL, device='auto', compute_type='default')


def transcribe(audio: bytes, language: str | None = None) -> str:
    """Text spoken in the audio; the language is detected when not given."""
    segments, _ = _model().transcribe(io.BytesIO(audio), language=language, vad_filter=True)
    return ' '.join(segment.text.strip() for segment in segments).strip()

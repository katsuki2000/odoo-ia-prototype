"""Text of an image, read by the vision model."""

import base64
import io

from langchain_core.messages import HumanMessage
from PIL import Image

import config.settings as settings
from core.llm import get_chat_llm, invoke_llm

IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.webp'})

TRANSCRIPTION_PROMPT = (
    'Transcribe all the text visible in this image exactly as written, in reading order, '
    'one table row per line. If it contains no text, describe it in one or two sentences. '
    'Reply with the transcription only.'
)


def _png_data_url(image: Image.Image) -> str:
    image = image.convert('RGB')
    image.thumbnail((settings.ATTACHMENT_IMAGE_MAX_SIDE, settings.ATTACHMENT_IMAGE_MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


def read_image(image: Image.Image) -> str:
    llm = get_chat_llm(temperature=0.0, max_tokens=settings.ATTACHMENT_VISION_MAX_TOKENS,
                       reasoning_effort=settings.RAG_REASONING_EFFORT)
    message = HumanMessage(content=[
        {'type': 'text', 'text': TRANSCRIPTION_PROMPT},
        {'type': 'image_url', 'image_url': {'url': _png_data_url(image)}},
    ])
    return invoke_llm(llm, [message]).content.strip()

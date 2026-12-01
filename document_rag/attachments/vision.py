"""Attached images, sent as they are to the vision model with the question."""

import base64
import io

from PIL import Image

import config.settings as settings

IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.webp'})


def image_data_url(image: Image.Image) -> str:
    image = image.convert('RGB')
    image.thumbnail((settings.ATTACHMENT_IMAGE_MAX_SIDE, settings.ATTACHMENT_IMAGE_MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()

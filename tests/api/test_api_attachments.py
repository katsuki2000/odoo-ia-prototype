"""Attachment and transcription endpoints."""

import base64
import time
from unittest.mock import patch

import jwt
import pytest
from fastapi.testclient import TestClient

from api.main import app
from engine.config import settings
from engine.document_rag.attachments import store

SECRET = "s" * 40


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "JWT_SECRET", SECRET)
    store._ATTACHMENTS.clear()
    yield TestClient(app)
    store._ATTACHMENTS.clear()


@pytest.fixture
def headers():
    token = jwt.encode({"uid": 7, "exp": int(time.time()) + 60}, SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


def _upload(client, headers, filename, content=b"hello", session="s1"):
    return client.post(
        f"/api/v1/sessions/{session}/attachments", headers=headers,
        json={"filename": filename, "content_base64": base64.b64encode(content).decode()},
    )


def test_attached_file_is_stored_under_its_base_name(client, headers):
    response = _upload(client, headers, "C:\\docs\\note.txt")
    assert response.status_code == 200
    assert response.json() == {"name": "note.txt", "characters": 5, "truncated": False}
    assert store.attachment_chunks("s1", owner_uid=7)[0]["document"] == "hello"


@pytest.mark.parametrize("filename,content,status", [("a.zip", b"x", 415), ("a.txt", b"  ", 422)])
def test_unusable_files_are_refused(client, headers, filename, content, status):
    assert _upload(client, headers, filename, content).status_code == status


def test_invalid_base64_and_oversized_upload_are_refused(client, headers, monkeypatch):
    bad = client.post("/api/v1/sessions/s1/attachments", headers=headers, json={"filename": "a.txt", "content_base64": "%%%"})
    assert bad.status_code == 400
    monkeypatch.setattr("api.routes.attachments.ATTACHMENT_MAX_BYTES", 3)
    assert _upload(client, headers, "a.txt", b"x" * 100).status_code == 413


def test_too_many_files_are_refused(client, headers):
    for index in range(settings.ATTACHMENT_MAX_PER_SESSION):
        assert _upload(client, headers, f"{index}.txt").status_code == 200
    assert _upload(client, headers, "extra.txt").status_code == 409


def test_detached_file_is_forgotten(client, headers):
    _upload(client, headers, "a.txt")
    assert client.delete("/api/v1/sessions/s1/attachments/a.txt", headers=headers).status_code == 204
    assert store.attachment_chunks("s1", owner_uid=7) == []


def test_speech_is_transcribed_in_the_interface_language(client, headers):
    audio = base64.b64encode(b"audio").decode()
    with patch("api.routes.transcriptions.transcribe", return_value="bonjour") as transcribe:
        response = client.post("/api/v1/transcriptions", headers=headers, json={"audio_base64": audio, "language": "fr_FR"})
    assert response.json() == {"text": "bonjour"}
    transcribe.assert_called_once_with(b"audio", "fr")


def test_unreadable_audio_is_refused(client, headers):
    audio = base64.b64encode(b"audio").decode()
    with patch("api.routes.transcriptions.transcribe", side_effect=ValueError):
        response = client.post("/api/v1/transcriptions", headers=headers, json={"audio_base64": audio})
    assert response.status_code == 422

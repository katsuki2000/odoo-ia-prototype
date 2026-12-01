"""Pydantic request and response schemas for the MIRO API."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from engine.core.schemas import QueryRoute


class AskRequestV1(BaseModel):
    """Question asked to the assistant."""
    question: str = Field(..., min_length=1)
    session_id: str
    company_id: int
    language: str | None = Field(
        default=None,
        description='Request language tag (BCP 47, e.g. fr or fr-CA); falls back to Accept-Language.',
    )
    source_mode: QueryRoute = Field(
        description=(
            "Source chosen by the user: 'documents' searches the internal documents, "
            "'system' investigates this Odoo instance."
        ),
    )


class AskResponseV1(BaseModel):
    """Answer returned once an ask job is done."""
    answer: str
    question: str
    session_id: str
    sources: list[dict] = Field(default_factory=list)
    confidence: float = 1.0
    ocr_warning: bool = False
    route: str | None = None
    evidence_dossier: list[dict] = Field(
        default_factory=list,
        description='Facts produced by the tools during this turn, each with its provenance.',
    )


class AskJobRequestV1(AskRequestV1):
    """Request body for POST /api/v1/ask/jobs; the caller chooses the job id."""
    job_id: str = Field(..., pattern=r'^[0-9a-f]{32}$')


class AskJobAcceptedV1(BaseModel):
    job_id: str


class AskJobStatusV1(BaseModel):
    """State of an asynchronous ask job; result or error is set once it is no longer pending."""
    status: Literal['pending', 'done', 'error']
    question: str
    elapsed_ms: int
    result: AskResponseV1 | None = None
    error_status: int | None = None
    error_detail: str | None = None


class AttachmentUploadV1(BaseModel):
    """File attached to a conversation, base64-encoded."""
    filename: str = Field(..., min_length=1, max_length=255)
    content_base64: str = Field(..., min_length=1)


class AttachmentV1(BaseModel):
    name: str
    characters: int
    truncated: bool


class TranscriptionRequestV1(BaseModel):
    """Recorded speech, base64-encoded."""
    audio_base64: str = Field(..., min_length=1)
    language: str | None = Field(default=None, description='Spoken language tag (BCP 47); detected when absent.')


class TranscriptionV1(BaseModel):
    text: str


class IngestionStatusResponseV1(BaseModel):
    """Response body for /api/v1/ingestion/status."""
    last_ingestion_time: str | None
    total_chunks: int
    scheduler_status: dict[str, Any] | None = None

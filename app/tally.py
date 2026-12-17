"""Tally webhook signature verification and payload validation."""

from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Any

from pydantic import BaseModel, Field, field_validator


class TallySignatureError(Exception):
    """Raised when a Tally webhook signature is missing or invalid."""


class TallyField(BaseModel):
    """A single field entry inside a Tally `FORM_RESPONSE` payload."""

    key: str | None = None
    label: str | None = None
    type: str | None = None
    value: Any = None
    options: list[dict[str, Any]] | None = None


class TallyFormData(BaseModel):
    """The `data` object inside a Tally `FORM_RESPONSE` webhook payload."""

    responseId: str | None = None
    submissionId: str | None = None
    respondentId: str | None = None
    formId: str | None = None
    formName: str | None = None
    createdAt: str | None = None
    fields: list[TallyField] = Field(default_factory=list)


class TallyWebhookPayload(BaseModel):
    """Validated Tally webhook envelope."""

    eventId: str
    eventType: str
    createdAt: str | None = None
    data: TallyFormData

    @field_validator("eventId", "eventType")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Must not be empty")
        return cleaned


def compute_tally_signature(raw_body: bytes, signing_secret: str) -> str:
    """Compute Base64-encoded HMAC-SHA256 signature for a raw request body."""
    digest = hmac.new(
        signing_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_tally_signature(
    raw_body: bytes,
    signature_header: str | None,
    signing_secret: str,
) -> None:
    """Verify the `Tally-Signature` header against the raw request body."""
    if not signing_secret:
        raise TallySignatureError("Tally signing secret is not configured")
    if not signature_header:
        raise TallySignatureError("Missing Tally-Signature header")

    expected = compute_tally_signature(raw_body, signing_secret)
    if not hmac.compare_digest(signature_header.strip(), expected):
        raise TallySignatureError("Invalid Tally-Signature header")

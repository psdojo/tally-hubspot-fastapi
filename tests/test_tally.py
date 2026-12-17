"""Unit tests for Tally signature verification, payload parsing, and field mapping."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import DEFAULT_FIELD_MAPPING
from app.mapping import map_tally_fields_to_hubspot
from app.tally import (
    TallyField,
    TallySignatureError,
    TallyWebhookPayload,
    compute_tally_signature,
    verify_tally_signature,
)


def test_verify_tally_signature_accepts_valid_hmac() -> None:
    secret = "test-signing-secret"
    raw_body = b'{"eventId":"evt_1","eventType":"FORM_RESPONSE","data":{"fields":[]}}'
    signature = compute_tally_signature(raw_body, secret)

    verify_tally_signature(raw_body, signature, secret)


def test_verify_tally_signature_rejects_invalid_or_missing_signature() -> None:
    raw_body = b'{"eventId":"evt_1"}'
    with pytest.raises(TallySignatureError, match="Missing"):
        verify_tally_signature(raw_body, None, "secret")

    with pytest.raises(TallySignatureError, match="Invalid"):
        verify_tally_signature(raw_body, "bad-signature", "secret")


def test_payload_validation_rejects_malformed_envelope() -> None:
    with pytest.raises(ValidationError):
        TallyWebhookPayload.model_validate({"eventType": "FORM_RESPONSE", "data": {}})


def test_mapping_handles_missing_optional_fields_and_option_types() -> None:
    fields = [
        TallyField(key="q_email", label="Email", type="INPUT_EMAIL", value="  ada@example.com  "),
        TallyField(key="q_first", label="First Name", type="INPUT_TEXT", value="Ada"),
        TallyField(key="q_empty", label="Company", type="INPUT_TEXT", value="   "),
        TallyField(
            key="q_role",
            label="Role",
            type="CHECKBOXES",
            value=["opt_1", "opt_2"],
            options=[{"id": "opt_1", "text": "Developer"}, {"id": "opt_2", "text": "Founder"}],
        ),
    ]
    mapping = {**DEFAULT_FIELD_MAPPING, "role": "jobtitle"}
    mapped = map_tally_fields_to_hubspot(fields, mapping)

    assert mapped == {
        "email": "ada@example.com",
        "firstname": "Ada",
        "jobtitle": "Developer, Founder",
    }

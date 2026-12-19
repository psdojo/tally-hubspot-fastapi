"""Unit tests for Tally signature verification, payload parsing, and field mapping."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.tally import (
    TallyField,
    TallyWebhookPayload,
    map_tally_fields_to_hubspot,
)
from app.utils import SignatureError, compute_signature, verify_signature


def test_verify_tally_signature_accepts_valid_hmac() -> None:
    secret = "test-signing-secret"
    raw_body = b'{"eventId":"evt_1","eventType":"FORM_RESPONSE","data":{"fields":[]}}'
    signature = compute_signature(raw_body, secret)

    verify_signature(raw_body, signature, secret)


def test_verify_tally_signature_rejects_invalid_or_missing_signature() -> None:
    raw_body = b'{"eventId":"evt_1"}'
    with pytest.raises(SignatureError, match="Missing"):
        verify_signature(raw_body, None, "secret")

    with pytest.raises(SignatureError, match="Invalid"):
        verify_signature(raw_body, "bad-signature", "secret")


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
    mapping = {"email": "email", "first name": "firstname", "role": "jobtitle"}
    mapped = map_tally_fields_to_hubspot(fields, mapping)

    assert mapped == {
        "email": "ada@example.com",
        "firstname": "Ada",
        "jobtitle": "Developer, Founder",
    }

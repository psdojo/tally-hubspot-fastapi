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


def test_payload_preserves_unknown_fields_and_flexible_values() -> None:
    payload = TallyWebhookPayload.model_validate(
        {
            "eventId": "evt_1",
            "eventType": "FORM_RESPONSE",
            "webhookVersion": "2",
            "data": {
                "responseId": "resp_1",
                "formId": "form_1",
                "submissionUrl": "https://tally.so/r/form_1?response=resp_1",
                "fields": [
                    {
                        "key": "q_name",
                        "label": "Name",
                        "type": "INPUT_TEXT",
                        "value": "Ada",
                    },
                    {
                        "key": "q_role",
                        "label": "Role",
                        "type": "MULTIPLE_CHOICE",
                        "value": "opt_2",
                        "options": [
                            {"id": "opt_1", "text": "Developer"},
                            {"id": "opt_2", "text": "Founder"},
                        ],
                    },
                    {
                        "key": "q_cv",
                        "label": "CV",
                        "type": "FILE_UPLOAD",
                        "value": [
                            {
                                "url": "https://files.tally.so/cv.pdf",
                                "name": "cv.pdf",
                                "mimeType": "application/pdf",
                            }
                        ],
                    },
                    {
                        "key": "q_skills",
                        "label": "Skills",
                        "type": "MATRIX",
                        "value": [{"row": "Frontend", "column": "Expert"}],
                        "rows": [{"id": "r1", "text": "Frontend"}],
                        "columns": [{"id": "c1", "text": "Expert"}],
                    },
                    {
                        "key": "q_custom",
                        "label": "Custom",
                        "type": "INPUT_TEXT",
                        "value": "kept",
                        "unexpectedField": {"nested": True},
                    },
                ],
            },
        }
    )

    assert payload.model_extra == {"webhookVersion": "2"}
    assert payload.data.model_extra == {
        "submissionUrl": "https://tally.so/r/form_1?response=resp_1"
    }

    name, role, cv, matrix, custom = payload.data.fields
    assert name.value == "Ada"
    assert role.value == "opt_2"
    assert role.options == [
        {"id": "opt_1", "text": "Developer"},
        {"id": "opt_2", "text": "Founder"},
    ]
    assert cv.value == [
        {
            "url": "https://files.tally.so/cv.pdf",
            "name": "cv.pdf",
            "mimeType": "application/pdf",
        }
    ]
    assert matrix.value == [{"row": "Frontend", "column": "Expert"}]
    assert matrix.model_extra == {
        "rows": [{"id": "r1", "text": "Frontend"}],
        "columns": [{"id": "c1", "text": "Expert"}],
    }
    assert custom.model_extra == {"unexpectedField": {"nested": True}}


def test_mapping_only_uses_mapped_fields_not_preserved_extras() -> None:
    payload = TallyWebhookPayload.model_validate(
        {
            "eventId": "evt_1",
            "eventType": "FORM_RESPONSE",
            "data": {
                "fields": [
                    {
                        "key": "q_email",
                        "label": "Email",
                        "type": "INPUT_EMAIL",
                        "value": "ada@example.com",
                        "unexpectedField": "ignored",
                    }
                ]
            },
        }
    )

    mapped = map_tally_fields_to_hubspot(payload.data.fields, {"email": "email"})

    assert mapped == {"email": "ada@example.com"}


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

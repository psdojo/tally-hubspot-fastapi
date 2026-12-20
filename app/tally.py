"""Tally webhook payloads, field mapping, and value normalization."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TallyField(BaseModel):
    """A single field entry inside a Tally `FORM_RESPONSE` payload.

    Unknown Tally keys (for example matrix rows/columns) are preserved in
    `model_extra` so no submission data is lost during validation.
    """

    model_config = ConfigDict(extra="allow")

    key: str | None = None
    label: str | None = None
    type: str | None = None
    value: Any = None
    options: list[dict[str, Any]] | None = None


class TallyFormData(BaseModel):
    """The `data` object inside a Tally `FORM_RESPONSE` webhook payload."""

    model_config = ConfigDict(extra="allow")

    responseId: str | None = None
    submissionId: str | None = None
    respondentId: str | None = None
    formId: str | None = None
    formName: str | None = None
    createdAt: str | None = None
    fields: list[TallyField] = Field(default_factory=list)


class TallyWebhookPayload(BaseModel):
    """Validated Tally webhook envelope."""

    model_config = ConfigDict(extra="allow")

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


def _resolve_option_text(value: Any, options: list[dict[str, Any]] | None) -> Any:
    """Resolve Tally option IDs to their display text when `options` metadata is present."""
    if not options:
        return value

    id_to_text = {
        str(opt["id"]): str(opt["text"])
        for opt in options
        if isinstance(opt, dict) and "id" in opt and "text" in opt
    }
    if not id_to_text:
        return value

    if isinstance(value, list):
        return [id_to_text.get(str(item), item) for item in value]
    if isinstance(value, str):
        return id_to_text.get(value, value)
    return value


def normalize_field_value(field: TallyField) -> str | None:
    """Convert any Tally field value into a clean string for HubSpot, or None if empty."""
    value = _resolve_option_text(field.value, field.options)
    if value is None:
        return None

    if isinstance(value, bool):
        return "true" if value else "false"

    if isinstance(value, (int, float)):
        return str(value)

    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None

    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if item is None:
                continue
            if isinstance(item, dict):
                text = item.get("url") or item.get("name") or item.get("text")
                parts.append(str(text) if text is not None else json.dumps(item))
            else:
                text = str(item).strip()
                if text:
                    parts.append(text)
        return ", ".join(parts) if parts else None

    if isinstance(value, dict):
        text = value.get("url") or value.get("name") or value.get("text")
        if text is not None:
            cleaned = str(text).strip()
            return cleaned if cleaned else None
        return json.dumps(value)

    cleaned = str(value).strip()
    return cleaned if cleaned else None


def map_tally_fields_to_hubspot(
    fields: list[TallyField],
    field_mapping: Mapping[str, str],
) -> dict[str, str]:
    """Map Tally `FORM_RESPONSE` fields to HubSpot contact properties.

    Matches each field's `key` or `label` (case-insensitive) against `field_mapping`.
    """
    normalized_mapping = {
        k.strip().lower(): v.strip() for k, v in field_mapping.items()
    }
    properties: dict[str, str] = {}

    for field in fields:
        target_property: str | None = None
        if field.key:
            target_property = normalized_mapping.get(field.key.strip().lower())
        if not target_property and field.label:
            target_property = normalized_mapping.get(field.label.strip().lower())
        if not target_property:
            continue

        normalized_value = normalize_field_value(field)
        if normalized_value is not None:
            properties[target_property] = normalized_value

    return properties


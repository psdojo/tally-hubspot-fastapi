"""Tally webhook payloads, field mapping, and form template registry."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, Field, field_validator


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


LEAD_GEN_FIELD_MAPPING: dict[str, str] = {
    "first name": "firstname",
    "last name": "lastname",
    "email": "email",
    "company": "company",
    "phone": "phone",
    "message": "message",
}


@dataclass(frozen=True)
class FormConfig:
    """Integration configuration for a single registered Tally form.

    `field_mapping` maps Tally field keys or labels (case-insensitive) to
    HubSpot contact property names. `required_fields` contains HubSpot
    property names that must be present after mapping. Email is always
    required because HubSpot contact upserts are matched by email.
    `static_properties` are always sent to HubSpot, with mapped form values
    taking precedence over them.
    """

    name: str
    field_mapping: Mapping[str, str]
    required_fields: tuple[str, ...] = ("email",)
    static_properties: Mapping[str, str] = MappingProxyType({})

    def __post_init__(self) -> None:
        name = self.name.strip()
        if not name:
            raise ValueError("FormConfig.name must not be empty")

        if not self.field_mapping:
            raise ValueError(f"FormConfig({name!r}) must define a field_mapping")

        if not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in self.field_mapping.items()
        ):
            raise ValueError(
                f"FormConfig({name!r}) field_mapping must map strings to strings"
            )

        normalized_mapping = {
            key.strip().lower(): value.strip()
            for key, value in self.field_mapping.items()
            if key.strip() and value.strip()
        }
        if not normalized_mapping:
            raise ValueError(f"FormConfig({name!r}) maps no valid Tally fields")

        required_fields = tuple(
            dict.fromkeys(
                field.strip() for field in self.required_fields if field.strip()
            )
        )
        if "email" not in required_fields:
            required_fields = ("email", *required_fields)

        unmapped = [
            field
            for field in required_fields
            if field not in normalized_mapping.values()
        ]
        if unmapped:
            raise ValueError(
                f"FormConfig({name!r}) requires HubSpot properties that are not mapped: "
                f"{', '.join(unmapped)}"
            )

        if not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in self.static_properties.items()
        ):
            raise ValueError(
                f"FormConfig({name!r}) static_properties must map strings to strings"
            )

        normalized_static = {
            key.strip(): value.strip()
            for key, value in self.static_properties.items()
            if key.strip() and value.strip()
        }

        object.__setattr__(self, "name", name)
        object.__setattr__(self, "field_mapping", MappingProxyType(normalized_mapping))
        object.__setattr__(self, "required_fields", required_fields)
        object.__setattr__(
            self, "static_properties", MappingProxyType(normalized_static)
        )


# Active Lead Generation template: inbound sales qualification.
LEAD_GEN_TEMPLATE = FormConfig(
    name="Lead Generation",
    field_mapping=LEAD_GEN_FIELD_MAPPING,
    required_fields=("email",),
    static_properties={"lifecyclestage": "lead"},
)

# Applied when a webhook's formId has no explicit FormConfig entry.
DEFAULT_FORM_CONFIG = LEAD_GEN_TEMPLATE

# Optional explicit per-form registry for future templates. Leave empty to use
# the default Lead Generation template for every form.
FORM_CONFIGS: dict[str, FormConfig] = {}


def get_form_config(
    form_id: str | None,
    configs: Mapping[str, FormConfig] | None = None,
) -> FormConfig | None:
    """Look up a registered form configuration by Tally `formId`."""
    if not form_id or not form_id.strip():
        return None
    registry = FORM_CONFIGS if configs is None else configs
    return registry.get(form_id.strip())

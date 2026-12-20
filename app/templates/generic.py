"""Generic template: best-effort default for any Tally form.

Uses common field labels and HubSpot's standard contact properties. Unknown
labels are ignored, so custom forms still sync their recognizable fields.
"""

from __future__ import annotations

from app.templates.config import FormConfig

GENERIC_FIELD_MAPPING: dict[str, str] = {
    "first name": "firstname",
    "last name": "lastname",
    "email": "email",
    "company": "company",
    "phone": "phone",
    "message": "message",
}

GENERIC_TEMPLATE = FormConfig(
    name="Generic",
    field_mapping=GENERIC_FIELD_MAPPING,
    required_fields=("email",),
)

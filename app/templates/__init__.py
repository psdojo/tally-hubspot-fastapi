"""Pluggable Tally -> HubSpot template registry.

Add a template by creating a module in this folder and mapping a Tally
`formId` to its `FormConfig`. Forms without a specific mapping (including a
missing `formId`) fall back to `GENERIC_TEMPLATE`.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.templates.config import FormConfig
from app.templates.generic import GENERIC_TEMPLATE
from app.templates.lead_gen import LEAD_GEN_TEMPLATE


def build_form_configs(lead_gen_form_id: str | None) -> dict[str, FormConfig]:
    """Build the formId registry using the configured lead-gen form ID."""
    form_id = (lead_gen_form_id or "").strip()
    return {form_id: LEAD_GEN_TEMPLATE} if form_id else {}


def get_form_config(
    form_id: str | None,
    configs: Mapping[str, FormConfig],
) -> FormConfig | None:
    """Look up an explicit per-form configuration by Tally `formId`."""
    if not form_id or not form_id.strip():
        return None
    return configs.get(form_id.strip())


__all__ = [
    "GENERIC_TEMPLATE",
    "LEAD_GEN_TEMPLATE",
    "FormConfig",
    "build_form_configs",
    "get_form_config",
]

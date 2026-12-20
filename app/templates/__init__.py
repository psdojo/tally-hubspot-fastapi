"""Pluggable Tally -> HubSpot template registry.

Add a template by creating a module in this folder and mapping a Tally
`formId` to its `FormConfig` in `FORM_CONFIGS`. Forms without a specific
mapping (including a missing `formId`) fall back to `GENERIC_TEMPLATE`.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.templates.config import FormConfig
from app.templates.generic import GENERIC_TEMPLATE
from app.templates.lead_gen import LEAD_GEN_TEMPLATE

# Hardcoded Tally formId -> template mappings. Forms without a specific
# mapping (including missing formId) fall back to GENERIC_TEMPLATE.
FORM_CONFIGS: dict[str, FormConfig] = {
    "RW4NkK": LEAD_GEN_TEMPLATE,
}


def get_form_config(
    form_id: str | None,
    configs: Mapping[str, FormConfig] | None = None,
) -> FormConfig | None:
    """Look up an explicit per-form configuration by Tally `formId`."""
    if not form_id or not form_id.strip():
        return None
    registry = FORM_CONFIGS if configs is None else configs
    return registry.get(form_id.strip())


__all__ = [
    "FORM_CONFIGS",
    "GENERIC_TEMPLATE",
    "LEAD_GEN_TEMPLATE",
    "FormConfig",
    "get_form_config",
]

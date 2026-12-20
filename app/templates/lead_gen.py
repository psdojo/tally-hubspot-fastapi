"""Lead Generation template: optimized child of the Generic template."""

from __future__ import annotations

from dataclasses import replace

from app.templates.generic import GENERIC_FIELD_MAPPING, GENERIC_TEMPLATE

LEAD_GEN_FIELD_MAPPING: dict[str, str] = {
    **GENERIC_FIELD_MAPPING,
    "company name": "company",
    "job title": "jobtitle",
    "company size": "company_size",
    "untitled dropdown field": "company_size",
    "newsletter opt-in": "newsletter_opt_in",
    "untitled checkboxes field": "newsletter_opt_in",
}

# HubSpot contact properties that must be present after mapping. `email` is
# always added automatically by FormConfig. The newsletter checkbox is optional.
LEAD_GEN_REQUIRED_FIELDS: tuple[str, ...] = (
    "email",
    "firstname",
    "lastname",
    "company",
    "jobtitle",
    "company_size",
)

LEAD_GEN_TEMPLATE = replace(
    GENERIC_TEMPLATE,
    name="Lead Generation",
    field_mapping=LEAD_GEN_FIELD_MAPPING,
    required_fields=LEAD_GEN_REQUIRED_FIELDS,
    static_properties={"lifecyclestage": "lead"},
)

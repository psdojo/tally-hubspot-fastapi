"""Unit tests for per-form configuration and lookup."""

from __future__ import annotations

import pytest

from app.templates import (
    GENERIC_TEMPLATE,
    LEAD_GEN_TEMPLATE,
    FormConfig,
    build_form_configs,
    get_form_config,
)


def test_form_config_normalizes_mapping_and_always_requires_email() -> None:
    config = FormConfig(
        name="  Lead Gen  ",
        field_mapping={" Email ": "email", "First Name": "firstname"},
        required_fields=("firstname",),
    )

    assert config.name == "Lead Gen"
    assert dict(config.field_mapping) == {"email": "email", "first name": "firstname"}
    assert config.required_fields == ("email", "firstname")


def test_form_config_rejects_invalid_definitions() -> None:
    with pytest.raises(ValueError, match="name"):
        FormConfig(name=" ", field_mapping={"email": "email"})

    with pytest.raises(ValueError, match="field_mapping"):
        FormConfig(name="Empty", field_mapping={})

    with pytest.raises(ValueError, match="not mapped"):
        FormConfig(
            name="Missing company mapping",
            field_mapping={"email": "email"},
            required_fields=("company",),
        )

    with pytest.raises(ValueError, match="strings"):
        FormConfig(name="Bad mapping", field_mapping={"email": 1})  # type: ignore[dict-item]


def test_form_config_mapping_is_read_only() -> None:
    config = FormConfig(name="Lead", field_mapping={"email": "email"})

    with pytest.raises(TypeError):
        config.field_mapping["email"] = "other"  # type: ignore[index]


def test_get_form_config_handles_unknown_missing_and_whitespace() -> None:
    config = FormConfig(name="Lead", field_mapping={"email": "email"})
    registry = {"form_1": config}

    assert get_form_config("form_1", registry) is config
    assert get_form_config("  form_1  ", registry) is config
    assert get_form_config("form_2", registry) is None
    assert get_form_config(None, registry) is None
    assert get_form_config("   ", registry) is None


def test_registry_uses_configured_lead_gen_form_id() -> None:
    registry = build_form_configs("  CopiedForm123  ")

    assert registry == {"CopiedForm123": LEAD_GEN_TEMPLATE}
    assert get_form_config("CopiedForm123", registry) is LEAD_GEN_TEMPLATE
    assert get_form_config("  CopiedForm123  ", registry) is LEAD_GEN_TEMPLATE
    assert get_form_config("RW4NkK", registry) is None
    assert build_form_configs("") == {}
    assert build_form_configs(None) == {}

    assert GENERIC_TEMPLATE.name == "Generic"
    assert GENERIC_TEMPLATE.required_fields == ("email",)
    assert GENERIC_TEMPLATE.field_mapping["email"] == "email"
    assert GENERIC_TEMPLATE.static_properties == {}

    # Lead Generation is a specialized child of Generic.
    assert LEAD_GEN_TEMPLATE.name == "Lead Generation"
    assert LEAD_GEN_TEMPLATE.static_properties == {"lifecyclestage": "lead"}
    assert LEAD_GEN_TEMPLATE.required_fields == (
        "email",
        "firstname",
        "lastname",
        "company",
        "jobtitle",
        "company_size",
    )
    assert dict(GENERIC_TEMPLATE.field_mapping).items() <= dict(
        LEAD_GEN_TEMPLATE.field_mapping
    ).items()
    assert LEAD_GEN_TEMPLATE.field_mapping["company name"] == "company"
    assert LEAD_GEN_TEMPLATE.field_mapping["job title"] == "jobtitle"
    assert LEAD_GEN_TEMPLATE.field_mapping["company size"] == "company_size"
    assert LEAD_GEN_TEMPLATE.field_mapping["newsletter opt-in"] == "newsletter_opt_in"
    assert "newsletter_opt_in" not in LEAD_GEN_TEMPLATE.required_fields


def test_form_config_normalizes_static_properties() -> None:
    config = FormConfig(
        name="Lead",
        field_mapping={"email": "email"},
        static_properties={" lifecyclestage ": " lead ", "empty": "  "},
    )

    assert dict(config.static_properties) == {"lifecyclestage": "lead"}
    with pytest.raises(TypeError):
        config.static_properties["lifecyclestage"] = "other"  # type: ignore[index]

    with pytest.raises(ValueError, match="static_properties"):
        FormConfig(
            name="Bad static",
            field_mapping={"email": "email"},
            static_properties={"lifecyclestage": 1},  # type: ignore[dict-item]
        )

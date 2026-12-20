"""Base template definition shared by all Tally -> HubSpot templates."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class FormConfig:
    """Integration configuration for a single Tally form template.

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
            raise ValueError(f"FormConfig({name!r}) field_mapping must map strings to strings")

        normalized_mapping = {
            key.strip().lower(): value.strip()
            for key, value in self.field_mapping.items()
            if key.strip() and value.strip()
        }
        if not normalized_mapping:
            raise ValueError(f"FormConfig({name!r}) maps no valid Tally fields")

        required_fields = tuple(
            dict.fromkeys(field.strip() for field in self.required_fields if field.strip())
        )
        if "email" not in required_fields:
            required_fields = ("email", *required_fields)

        unmapped = [field for field in required_fields if field not in normalized_mapping.values()]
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
        object.__setattr__(self, "static_properties", MappingProxyType(normalized_static))

"""Application configuration loaded from environment variables."""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

DEFAULT_FIELD_MAPPING: dict[str, str] = {
    "first name": "firstname",
    "last name": "lastname",
    "email": "email",
    "company": "company",
    "phone": "phone",
}


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_field_mapping(raw: str | None) -> dict[str, str]:
    if not raw or not raw.strip():
        return dict(DEFAULT_FIELD_MAPPING)
    parsed: Any = json.loads(raw)
    if not isinstance(parsed, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
        for k, v in parsed.items()
    ):
        raise ValueError("FIELD_MAPPING must be a JSON object mapping non-empty strings to non-empty strings")
    return {k.strip().lower(): v.strip() for k, v in parsed.items()}


class Settings(BaseModel):
    """Runtime configuration for the Tally -> HubSpot integration."""

    hubspot_access_token: str = ""
    hubspot_base_url: str = "https://api.hubapi.com"
    tally_signing_secret: str = ""
    tally_require_signature: bool = True
    field_mapping: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_FIELD_MAPPING))
    database_path: str = "data/events.db"
    hubspot_timeout_seconds: float = 4.0
    hubspot_max_retries: int = 2
    hubspot_retry_base_delay: float = 0.5
    log_level: str = "INFO"

    @field_validator("hubspot_timeout_seconds", "hubspot_retry_base_delay")
    @classmethod
    def _positive_float(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("Value must be positive")
        return value

    @field_validator("hubspot_max_retries")
    @classmethod
    def _non_negative_int(cls, value: int) -> int:
        if value < 0:
            raise ValueError("Value must be non-negative")
        return value


def load_settings(*, load_env_file: bool = True) -> Settings:
    """Load settings from environment variables (and optionally `.env`)."""
    if load_env_file:
        load_dotenv()

    return Settings(
        hubspot_access_token=os.getenv("HUBSPOT_ACCESS_TOKEN", "").strip(),
        hubspot_base_url=os.getenv("HUBSPOT_BASE_URL", "https://api.hubapi.com").strip().rstrip("/"),
        tally_signing_secret=os.getenv("TALLY_SIGNING_SECRET", "").strip(),
        tally_require_signature=_parse_bool(os.getenv("TALLY_REQUIRE_SIGNATURE"), True),
        field_mapping=_parse_field_mapping(os.getenv("FIELD_MAPPING")),
        database_path=os.getenv("DATABASE_PATH", "data/events.db").strip() or "data/events.db",
        hubspot_timeout_seconds=float(os.getenv("HUBSPOT_TIMEOUT_SECONDS", "4.0")),
        hubspot_max_retries=int(os.getenv("HUBSPOT_MAX_RETRIES", "2")),
        hubspot_retry_base_delay=float(os.getenv("HUBSPOT_RETRY_BASE_DELAY", "0.5")),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )

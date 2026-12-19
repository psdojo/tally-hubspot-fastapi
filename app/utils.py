"""Generic helpers: settings, HMAC signature verification, JSON logging."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, field_validator


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings(BaseModel):
    """Runtime configuration for the Tally -> HubSpot integration."""

    hubspot_access_token: str = ""
    hubspot_base_url: str = "https://api.hubapi.com"
    tally_signing_secret: str = ""
    tally_require_signature: bool = True
    database_path: str = "data/events.db"
    hubspot_timeout_seconds: float = 4.0
    hubspot_max_retries: int = 2
    hubspot_retry_base_delay: float = 0.5
    webhook_timeout_seconds: float = 8.0
    log_level: str = "INFO"

    @field_validator("hubspot_base_url")
    @classmethod
    def _normalize_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        return cleaned or "https://api.hubapi.com"

    @field_validator(
        "hubspot_timeout_seconds",
        "hubspot_retry_base_delay",
        "webhook_timeout_seconds",
    )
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
        hubspot_base_url=(
            os.getenv("HUBSPOT_BASE_URL", "").strip().rstrip("/") or "https://api.hubapi.com"
        ),
        tally_signing_secret=os.getenv("TALLY_SIGNING_SECRET", "").strip(),
        tally_require_signature=_parse_bool(os.getenv("TALLY_REQUIRE_SIGNATURE"), True),
        database_path=os.getenv("DATABASE_PATH", "data/events.db").strip() or "data/events.db",
        hubspot_timeout_seconds=float(os.getenv("HUBSPOT_TIMEOUT_SECONDS", "4.0")),
        hubspot_max_retries=int(os.getenv("HUBSPOT_MAX_RETRIES", "2")),
        hubspot_retry_base_delay=float(os.getenv("HUBSPOT_RETRY_BASE_DELAY", "0.5")),
        webhook_timeout_seconds=float(os.getenv("WEBHOOK_TIMEOUT_SECONDS", "8.0")),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


class SignatureError(Exception):
    """Raised when a webhook signature is missing or invalid."""


def compute_signature(raw_body: bytes, signing_secret: str) -> str:
    """Compute Base64-encoded HMAC-SHA256 signature for a raw request body."""
    digest = hmac.new(
        signing_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_signature(
    raw_body: bytes,
    signature_header: str | None,
    signing_secret: str,
) -> None:
    """Verify a signature header against the raw request body."""
    if not signing_secret:
        raise SignatureError("Signing secret is not configured")
    if not signature_header:
        raise SignatureError("Missing signature header")

    expected = compute_signature(raw_body, signing_secret)
    if not hmac.compare_digest(signature_header.strip(), expected):
        raise SignatureError("Invalid signature header")


class JsonFormatter(logging.Formatter):
    """Minimal structured JSON log formatter."""

    converter = time.gmtime

    def format(self, record: logging.LogRecord) -> str:
        log_entry: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            log_entry.update(extra_fields)
        return json.dumps(log_entry)

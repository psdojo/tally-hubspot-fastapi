"""Unit tests for environment-based settings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.utils import Settings, load_settings


def test_settings_defaults() -> None:
    settings = Settings()

    assert settings.webhook_timeout_seconds == 8.0
    assert settings.database_path == "data/events.db"
    assert settings.lead_gen_form_id == "RW4NkK"


def test_settings_reject_invalid_webhook_timeout() -> None:
    with pytest.raises(ValidationError):
        Settings(webhook_timeout_seconds=0)


def test_load_settings_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUBSPOT_ACCESS_TOKEN", "  token  ")
    monkeypatch.setenv("TALLY_SIGNING_SECRET", "  secret  ")
    monkeypatch.setenv("LEAD_GEN_FORM_ID", "  CopiedForm123  ")
    monkeypatch.setenv("WEBHOOK_TIMEOUT_SECONDS", "5")

    settings = load_settings(load_env_file=False)

    assert settings.hubspot_access_token == "token"
    assert settings.tally_signing_secret == "secret"
    assert settings.lead_gen_form_id == "CopiedForm123"
    assert settings.webhook_timeout_seconds == 5.0

"""Unit tests for environment-based settings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.utils import Settings, load_settings


def test_settings_normalize_base_url_and_defaults() -> None:
    settings = Settings(hubspot_base_url=" https://api.hubapi.com/ ")

    assert settings.hubspot_base_url == "https://api.hubapi.com"
    assert settings.webhook_timeout_seconds == 8.0
    assert settings.tally_require_signature is True


def test_settings_reject_invalid_timeouts_and_retries() -> None:
    with pytest.raises(ValidationError):
        Settings(webhook_timeout_seconds=0)

    with pytest.raises(ValidationError):
        Settings(hubspot_timeout_seconds=0)

    with pytest.raises(ValidationError):
        Settings(hubspot_max_retries=-1)


def test_load_settings_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUBSPOT_ACCESS_TOKEN", "  token  ")
    monkeypatch.setenv("WEBHOOK_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("TALLY_REQUIRE_SIGNATURE", "false")

    settings = load_settings(load_env_file=False)

    assert settings.hubspot_access_token == "token"
    assert settings.webhook_timeout_seconds == 5.0
    assert settings.tally_require_signature is False

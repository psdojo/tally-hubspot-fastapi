"""Unit tests for the HubSpot CRM Contacts v3 client."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.hubspot import (
    HubSpotAuthError,
    HubSpotClient,
    HubSpotClientError,
    HubSpotRateLimitError,
    HubSpotTransientError,
)


def _make_client(handler) -> HubSpotClient:
    transport = httpx.MockTransport(handler)
    return HubSpotClient(
        access_token="test-token",
        timeout_seconds=1.0,
        max_retries=2,
        retry_base_delay=0.01,
        transport=transport,
    )


def test_upsert_creates_contact_when_not_found() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": []})
        if request.url.path == "/crm/v3/objects/contacts":
            body = json.loads(request.content)
            assert body["properties"]["email"] == "new@example.com"
            return httpx.Response(201, json={"id": "101"})
        raise AssertionError(f"Unexpected path: {request.url.path}")

    client = _make_client(handler)
    result = asyncio.run(client.upsert_contact({"email": "new@example.com", "firstname": "New"}))

    assert result == {"action": "created", "id": "101"}
    assert calls == [
        ("POST", "/crm/v3/objects/contacts/search"),
        ("POST", "/crm/v3/objects/contacts"),
    ]


def test_upsert_updates_existing_contact() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": [{"id": "202"}]})
        if request.url.path == "/crm/v3/objects/contacts/202":
            return httpx.Response(200, json={"id": "202"})
        raise AssertionError(f"Unexpected path: {request.url.path}")

    client = _make_client(handler)
    result = asyncio.run(client.upsert_contact({"email": "existing@example.com", "company": "Acme"}))

    assert result == {"action": "updated", "id": "202"}
    assert calls == [
        ("POST", "/crm/v3/objects/contacts/search"),
        ("PATCH", "/crm/v3/objects/contacts/202"),
    ]


def test_upsert_only_sends_provided_properties() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": [{"id": "202"}]})
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"id": "202"})

    client = _make_client(handler)
    asyncio.run(
        client.upsert_contact(
            {"email": "existing@example.com", "company": "Acme", "firstname": ""}
        )
    )

    assert captured["properties"] == {"email": "existing@example.com", "company": "Acme"}
    assert "firstname" not in captured["properties"]


def test_upsert_requires_email() -> None:
    client = _make_client(lambda request: httpx.Response(200))

    with pytest.raises(ValueError, match="email"):
        asyncio.run(client.upsert_contact({"firstname": "No Email"}))


def test_upsert_raises_auth_error_without_retrying() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(401, json={"message": "Invalid token"})

    client = _make_client(handler)
    with pytest.raises(HubSpotAuthError):
        asyncio.run(client.upsert_contact({"email": "ada@example.com"}))

    assert attempts == 1


def test_upsert_raises_client_error_for_non_retryable_4xx() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(400, json={"message": "Invalid property"})

    client = _make_client(handler)
    with pytest.raises(HubSpotClientError):
        asyncio.run(client.upsert_contact({"email": "bad@example.com"}))

    assert attempts == 1


def test_upsert_retries_on_rate_limit_and_succeeds() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path == "/crm/v3/objects/contacts/search":
            attempts += 1
            if attempts < 3:
                return httpx.Response(429, headers={"Retry-After": "0.01"})
            return httpx.Response(200, json={"results": []})
        return httpx.Response(201, json={"id": "303"})

    client = _make_client(handler)
    result = asyncio.run(client.upsert_contact({"email": "retry@example.com"}))

    assert result == {"action": "created", "id": "303"}
    assert attempts == 3


def test_upsert_raises_rate_limit_when_retries_exhausted() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429, headers={"Retry-After": "0.01"})

    client = _make_client(handler)
    with pytest.raises(HubSpotRateLimitError):
        asyncio.run(client.upsert_contact({"email": "limited@example.com"}))

    assert attempts == 3  # initial attempt + 2 retries


def test_upsert_retries_on_server_error_and_raises_when_exhausted() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(503, json={"message": "Service unavailable"})

    client = _make_client(handler)
    with pytest.raises(HubSpotTransientError):
        asyncio.run(client.upsert_contact({"email": "down@example.com"}))

    assert attempts == 3


def test_upsert_retries_on_network_error_and_raises_when_exhausted() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("connection failed", request=request)

    client = _make_client(handler)
    with pytest.raises(HubSpotTransientError):
        asyncio.run(client.upsert_contact({"email": "down@example.com"}))

    assert attempts == 3

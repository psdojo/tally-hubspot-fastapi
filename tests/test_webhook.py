"""End-to-end FastAPI webhook tests using mocked HubSpot HTTP responses."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.hubspot import HubSpotClient
from app.main import create_app
from app.storage import EventStore
from app.tally import compute_tally_signature

SIGNING_SECRET = "super-secret-tally-key"


def _sample_payload(
    *,
    event_id: str = "evt_123",
    submission_id: str = "sub_456",
    email: str | None = "grace@example.com",
) -> dict:
    fields = [
        {"key": "q_first", "label": "First Name", "type": "INPUT_TEXT", "value": "Grace"},
        {"key": "q_last", "label": "Last Name", "type": "INPUT_TEXT", "value": "Hopper"},
        {"key": "q_company", "label": "Company", "type": "INPUT_TEXT", "value": "Compiler Inc"},
        {"key": "q_phone", "label": "Phone", "type": "INPUT_PHONE_NUMBER", "value": "+15550100"},
    ]
    if email is not None:
        fields.append({"key": "q_email", "label": "Email", "type": "INPUT_EMAIL", "value": email})
    return {
        "eventId": event_id,
        "eventType": "FORM_RESPONSE",
        "createdAt": "2026-12-18T00:00:00.000Z",
        "data": {
            "responseId": submission_id,
            "submissionId": submission_id,
            "formId": "form_1",
            "formName": "Contact Us",
            "fields": fields,
        },
    }


def _build_test_client(tmp_path: Path, handler) -> tuple[TestClient, EventStore]:
    settings = Settings(
        hubspot_access_token="test-token",
        tally_signing_secret=SIGNING_SECRET,
        tally_require_signature=True,
        database_path=str(tmp_path / "events.db"),
        hubspot_timeout_seconds=1.0,
        hubspot_max_retries=1,
        hubspot_retry_base_delay=0.01,
    )
    store = EventStore(settings.database_path)
    hubspot = HubSpotClient(
        access_token=settings.hubspot_access_token,
        timeout_seconds=settings.hubspot_timeout_seconds,
        max_retries=settings.hubspot_max_retries,
        retry_base_delay=settings.hubspot_retry_base_delay,
        transport=httpx.MockTransport(handler),
    )
    app = create_app(settings=settings, hubspot_client=hubspot, event_store=store)
    return TestClient(app), store


def _signed_post(client: TestClient, payload: dict, *, signature: str | None = None):
    raw = json.dumps(payload).encode("utf-8")
    sig = signature if signature is not None else compute_tally_signature(raw, SIGNING_SECRET)
    return client.post(
        "/webhooks/tally",
        content=raw,
        headers={"Content-Type": "application/json", "Tally-Signature": sig},
    )


def test_health_endpoint(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, lambda r: httpx.Response(200))
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_valid_webhook_creates_contact_and_deduplicates(tmp_path: Path) -> None:
    hubspot_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal hubspot_calls
        hubspot_calls += 1
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(201, json={"id": "9001"})

    client, _ = _build_test_client(tmp_path, handler)
    payload = _sample_payload()

    first = _signed_post(client, payload)
    assert first.status_code == 200
    assert first.json() == {
        "received": True,
        "event_id": "evt_123",
        "hubspot": {"action": "created", "id": "9001"},
    }
    assert hubspot_calls == 2

    # Duplicate delivery of the same eventId must not call HubSpot again.
    duplicate = _signed_post(client, payload)
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["hubspot"] == {"action": "created", "id": "9001"}
    assert hubspot_calls == 2


def test_invalid_signature_returns_401(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, lambda r: httpx.Response(200))
    resp = _signed_post(client, _sample_payload(), signature="wrong-signature")
    assert resp.status_code == 401


def test_malformed_payload_returns_400(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, lambda r: httpx.Response(200))
    raw = b'{"not": "valid-tally-payload"}'
    sig = compute_tally_signature(raw, SIGNING_SECRET)
    resp = client.post(
        "/webhooks/tally",
        content=raw,
        headers={"Content-Type": "application/json", "Tally-Signature": sig},
    )
    assert resp.status_code == 400


def test_missing_email_returns_400(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, lambda r: httpx.Response(200))
    resp = _signed_post(client, _sample_payload(email=None))
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Email is required"


def test_hubspot_failures_do_not_acknowledge_200_and_persist_for_recovery(tmp_path: Path) -> None:
    # 1. Auth failure -> 502 and recorded as failed
    client_auth, store_auth = _build_test_client(
        tmp_path / "auth",
        lambda r: httpx.Response(401, json={"message": "Unauthorized"}),
    )
    resp_auth = _signed_post(client_auth, _sample_payload(event_id="evt_auth"))
    assert resp_auth.status_code == 502
    assert len(store_auth.list_failed_events()) == 1

    # 2. Rate limit -> 503 and recorded as failed
    client_rl, store_rl = _build_test_client(
        tmp_path / "rl",
        lambda r: httpx.Response(429, headers={"Retry-After": "0.01"}),
    )
    resp_rl = _signed_post(client_rl, _sample_payload(event_id="evt_rl"))
    assert resp_rl.status_code == 503
    assert len(store_rl.list_failed_events()) == 1

    # 3. Server error -> 502 and recorded as failed
    client_5xx, store_5xx = _build_test_client(
        tmp_path / "5xx",
        lambda r: httpx.Response(500, json={"message": "Internal error"}),
    )
    resp_5xx = _signed_post(client_5xx, _sample_payload(event_id="evt_5xx"))
    assert resp_5xx.status_code == 502
    assert len(store_5xx.list_failed_events()) == 1

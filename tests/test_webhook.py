"""End-to-end FastAPI webhook tests using mocked HubSpot HTTP responses."""

from __future__ import annotations

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.hubspot import HubSpotClient
from app.main import create_app
from app.storage import EventStore
from app.templates import FORM_CONFIGS, FormConfig
from app.utils import Settings, compute_signature

SIGNING_SECRET = "super-secret-tally-key"
FORM_CONTACT = "form_contact"
FORM_LEAD = "form_lead"

TEST_FORM_CONFIGS: dict[str, FormConfig] = {
    FORM_CONTACT: FormConfig(
        name="Contact Us",
        field_mapping={
            "first name": "firstname",
            "last name": "lastname",
            "email": "email",
            "company": "company",
            "phone": "phone",
        },
        required_fields=("email",),
    ),
    FORM_LEAD: FormConfig(
        name="Lead Generation",
        field_mapping={
            "email": "email",
            "company": "company",
        },
        required_fields=("email", "company"),
        static_properties={"lifecyclestage": "lead"},
    ),
}


def _success_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/crm/v3/objects/contacts/search":
        return httpx.Response(200, json={"results": []})
    return httpx.Response(201, json={"id": "9001"})


def _sample_payload(
    *,
    event_id: str = "evt_123",
    submission_id: str = "sub_456",
    form_id: str | None = FORM_CONTACT,
    email: str | None = "grace@example.com",
    include_company: bool = True,
    event_type: str = "FORM_RESPONSE",
) -> dict:
    fields = [
        {"key": "q_first", "label": "First Name", "type": "INPUT_TEXT", "value": "Grace"},
        {"key": "q_last", "label": "Last Name", "type": "INPUT_TEXT", "value": "Hopper"},
        {"key": "q_phone", "label": "Phone", "type": "INPUT_PHONE_NUMBER", "value": "+15550100"},
    ]
    if include_company:
        fields.append(
            {
                "key": "q_company",
                "label": "Company",
                "type": "INPUT_TEXT",
                "value": "Compiler Inc",
            }
        )
    if email is not None:
        fields.append(
            {"key": "q_email", "label": "Email", "type": "INPUT_EMAIL", "value": email}
        )
    return {
        "eventId": event_id,
        "eventType": event_type,
        "createdAt": "2026-12-18T00:00:00.000Z",
        "data": {
            "responseId": submission_id,
            "submissionId": submission_id,
            "formId": form_id,
            "formName": "Contact Us",
            "fields": fields,
        },
    }


def _build_test_client(
    tmp_path: Path,
    handler,
    *,
    settings: Settings | None = None,
    form_configs: dict[str, FormConfig] | None = None,
) -> tuple[TestClient, EventStore]:
    settings = settings or Settings(
        hubspot_access_token="test-token",
        tally_signing_secret=SIGNING_SECRET,
        tally_require_signature=True,
        database_path=str(tmp_path / "events.db"),
        hubspot_timeout_seconds=1.0,
        hubspot_max_retries=1,
        hubspot_retry_base_delay=0.01,
        webhook_timeout_seconds=1.0,
    )
    store = EventStore(settings.database_path)
    hubspot = HubSpotClient(
        access_token=settings.hubspot_access_token,
        timeout_seconds=settings.hubspot_timeout_seconds,
        max_retries=settings.hubspot_max_retries,
        retry_base_delay=settings.hubspot_retry_base_delay,
        transport=httpx.MockTransport(handler),
    )
    app = create_app(
        settings=settings,
        hubspot_client=hubspot,
        event_store=store,
        form_configs=TEST_FORM_CONFIGS if form_configs is None else form_configs,
    )
    return TestClient(app), store


def _signed_post(client: TestClient, payload: dict, *, signature: str | None = None):
    raw = json.dumps(payload).encode("utf-8")
    sig = signature if signature is not None else compute_signature(raw, SIGNING_SECRET)
    return client.post(
        "/webhooks/tally",
        content=raw,
        headers={"Content-Type": "application/json", "Tally-Signature": sig},
    )


def test_health_and_ready_endpoints(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, _success_handler)

    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def _lead_gen_payload(
    event_id: str,
    *,
    include_company_size: bool = True,
    include_newsletter: bool = False,
) -> dict:
    fields = [
        {"key": "q_first", "label": "First name", "type": "INPUT_TEXT", "value": "Grace"},
        {"key": "q_last", "label": "Last name", "type": "INPUT_TEXT", "value": "Hopper"},
        {
            "key": "q_email",
            "label": "Email",
            "type": "INPUT_EMAIL",
            "value": "grace@example.com",
        },
        {
            "key": "q_title",
            "label": "Job title",
            "type": "INPUT_TEXT",
            "value": "Engineer",
        },
        {
            "key": "q_company",
            "label": "Company name",
            "type": "INPUT_TEXT",
            "value": "Compiler Inc",
        },
    ]
    if include_company_size:
        fields.append(
            {
                "key": "q_size",
                "label": "Company size",
                "type": "DROPDOWN",
                "value": "opt_2",
                "options": [
                    {"id": "opt_1", "text": "1-10"},
                    {"id": "opt_2", "text": "11-50"},
                ],
            }
        )
    if include_newsletter:
        fields.append(
            {
                "key": "q_newsletter",
                "label": "Newsletter opt-in",
                "type": "CHECKBOXES",
                "value": ["opt_yes"],
                "options": [{"id": "opt_yes", "text": "Yes"}],
            }
        )
    return {
        "eventId": event_id,
        "eventType": "FORM_RESPONSE",
        "createdAt": "2026-12-18T00:00:00.000Z",
        "data": {
            "responseId": f"{event_id}_sub",
            "submissionId": f"{event_id}_sub",
            "formId": "RW4NkK",
            "formName": "Lead generation form",
            "fields": fields,
        },
    }


def test_hardcoded_form_id_selects_lead_gen_template(tmp_path: Path) -> None:
    created_properties: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": []})
        created_properties.append(json.loads(request.content)["properties"])
        return httpx.Response(201, json={"id": "9001"})

    client, _ = _build_test_client(
        tmp_path,
        handler,
        form_configs=FORM_CONFIGS,
    )

    assert client.get("/ready").status_code == 200
    response = _signed_post(client, _lead_gen_payload("evt_lead_gen"))
    assert response.status_code == 200
    assert created_properties[-1] == {
        "lifecyclestage": "lead",
        "email": "grace@example.com",
        "firstname": "Grace",
        "lastname": "Hopper",
        "jobtitle": "Engineer",
        "company": "Compiler Inc",
        "company_size": "11-50",
    }

    # Optional newsletter checkbox is sent only when checked.
    newsletter = _signed_post(
        client,
        _lead_gen_payload("evt_lead_newsletter", include_newsletter=True),
    )
    assert newsletter.status_code == 200
    assert created_properties[-1]["newsletter_opt_in"] == "Yes"

    # Required mapped fields reject incomplete submissions.
    missing_size = _signed_post(
        client,
        _lead_gen_payload("evt_lead_missing_size", include_company_size=False),
    )
    assert missing_size.status_code == 400
    assert missing_size.json()["detail"] == "Missing required field: company_size"

    # Forms without a hardcoded mapping fall back to Generic (no lifecycle stage).
    fallback = _signed_post(
        client,
        _sample_payload(event_id="evt_scratch_form", form_id="scratch_form"),
    )
    assert fallback.status_code == 200
    assert "lifecyclestage" not in created_properties[-1]


def test_ready_reports_missing_configuration(tmp_path: Path) -> None:
    missing_token = Settings(
        hubspot_access_token="",
        tally_signing_secret=SIGNING_SECRET,
        database_path=str(tmp_path / "missing-token.db"),
    )
    app = create_app(
        settings=missing_token,
        event_store=EventStore(missing_token.database_path),
        form_configs=TEST_FORM_CONFIGS,
    )
    response = TestClient(app).get("/ready")
    assert response.status_code == 503
    assert "hubspot_access_token" in response.json()["detail"]

    missing_secret = Settings(
        hubspot_access_token="test-token",
        tally_signing_secret="",
        tally_require_signature=True,
        database_path=str(tmp_path / "missing-secret.db"),
    )
    app = create_app(
        settings=missing_secret,
        event_store=EventStore(missing_secret.database_path),
        form_configs=TEST_FORM_CONFIGS,
    )
    response = TestClient(app).get("/ready")
    assert response.status_code == 503
    assert "tally_signing_secret" in response.json()["detail"]

    empty_registry, _ = _build_test_client(
        tmp_path / "empty-registry",
        _success_handler,
        form_configs={},
    )
    # Generic fallback always provides a template for unknown/missing form IDs.
    assert empty_registry.get("/ready").status_code == 200

    unavailable_store, store = _build_test_client(tmp_path / "store-down", _success_handler)
    store.is_ready = lambda: False  # type: ignore[method-assign]
    response = unavailable_store.get("/ready")
    assert response.status_code == 503
    assert "event_store" in response.json()["detail"]


def test_valid_webhook_creates_contact_and_deduplicates(tmp_path: Path) -> None:
    hubspot_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal hubspot_calls
        hubspot_calls += 1
        return _success_handler(request)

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


def test_multi_form_routing_uses_form_specific_mapping(tmp_path: Path) -> None:
    created_properties: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": []})
        created_properties.append(json.loads(request.content)["properties"])
        return httpx.Response(201, json={"id": "9001"})

    client, _ = _build_test_client(tmp_path, handler)

    contact_response = _signed_post(
        client,
        _sample_payload(event_id="evt_contact", form_id=FORM_CONTACT),
    )
    assert contact_response.status_code == 200
    assert created_properties[-1]["firstname"] == "Grace"
    assert created_properties[-1]["company"] == "Compiler Inc"
    assert "lifecyclestage" not in created_properties[-1]

    lead_response = _signed_post(
        client,
        _sample_payload(event_id="evt_lead", form_id=FORM_LEAD),
    )
    assert lead_response.status_code == 200
    assert "firstname" not in created_properties[-1]
    assert created_properties[-1]["company"] == "Compiler Inc"
    assert created_properties[-1]["lifecyclestage"] == "lead"


def test_unknown_or_missing_form_id_uses_generic_template(tmp_path: Path) -> None:
    created_properties: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": []})
        created_properties.append(json.loads(request.content)["properties"])
        return httpx.Response(201, json={"id": "9001"})

    client, _ = _build_test_client(tmp_path, handler)

    unknown = _signed_post(
        client,
        _sample_payload(event_id="evt_unknown", form_id="not-registered"),
    )
    assert unknown.status_code == 200
    assert created_properties[-1]["firstname"] == "Grace"
    assert "lifecyclestage" not in created_properties[-1]

    missing = _signed_post(
        client,
        _sample_payload(event_id="evt_missing_form", form_id=None),
    )
    assert missing.status_code == 200
    assert "lifecyclestage" not in created_properties[-1]


def test_per_form_required_fields(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, _success_handler)

    missing_company = _signed_post(
        client,
        _sample_payload(
            event_id="evt_missing_company",
            form_id=FORM_LEAD,
            include_company=False,
        ),
    )
    assert missing_company.status_code == 400
    assert missing_company.json()["detail"] == "Missing required field: company"

    accepted = _signed_post(
        client,
        _sample_payload(
            event_id="evt_contact_no_company",
            form_id=FORM_CONTACT,
            include_company=False,
        ),
    )
    assert accepted.status_code == 200


def test_invalid_signature_returns_401(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, _success_handler)
    resp = _signed_post(client, _sample_payload(), signature="wrong-signature")
    assert resp.status_code == 401


def test_malformed_payload_returns_400(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, _success_handler)
    raw = b'{"not": "valid-tally-payload"}'
    sig = compute_signature(raw, SIGNING_SECRET)
    resp = client.post(
        "/webhooks/tally",
        content=raw,
        headers={"Content-Type": "application/json", "Tally-Signature": sig},
    )
    assert resp.status_code == 400


def test_unsupported_event_type_returns_400(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, _success_handler)
    resp = _signed_post(client, _sample_payload(event_type="FORM_VIEWED"))
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Unsupported event type"


def test_missing_email_returns_400(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path, _success_handler)
    resp = _signed_post(client, _sample_payload(email=None))
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Email is required"


def test_hubspot_failures_are_persisted_for_inspection(tmp_path: Path) -> None:
    # 1. Auth failure -> 502 and recorded as failed
    client_auth, store_auth = _build_test_client(
        tmp_path / "auth",
        lambda r: httpx.Response(401, json={"message": "Unauthorized"}),
    )
    resp_auth = _signed_post(client_auth, _sample_payload(event_id="evt_auth"))
    assert resp_auth.status_code == 502
    failed_auth = store_auth.list_failed_events()
    assert len(failed_auth) == 1
    assert failed_auth[0].error_message
    assert failed_auth[0].attempts == 1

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


def test_failed_event_can_be_retried_by_tally(tmp_path: Path) -> None:
    create_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal create_attempts
        if request.url.path == "/crm/v3/objects/contacts/search":
            return httpx.Response(200, json={"results": []})
        create_attempts += 1
        if create_attempts == 1:
            return httpx.Response(500, json={"message": "Temporary failure"})
        return httpx.Response(201, json={"id": "9001"})

    settings = Settings(
        hubspot_access_token="test-token",
        tally_signing_secret=SIGNING_SECRET,
        tally_require_signature=True,
        database_path=str(tmp_path / "events.db"),
        hubspot_timeout_seconds=1.0,
        hubspot_max_retries=0,
        hubspot_retry_base_delay=0.01,
        webhook_timeout_seconds=1.0,
    )
    client, store = _build_test_client(tmp_path, handler, settings=settings)
    payload = _sample_payload(event_id="evt_retry")

    first = _signed_post(client, payload)
    assert first.status_code == 502
    failed = store.list_failed_events()
    assert len(failed) == 1
    assert failed[0].attempts == 1

    second = _signed_post(client, payload)
    assert second.status_code == 200
    assert store.list_failed_events() == []


def test_hubspot_timeout_returns_504_and_persists_failure(tmp_path: Path) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={"results": []})

    settings = Settings(
        hubspot_access_token="test-token",
        tally_signing_secret=SIGNING_SECRET,
        tally_require_signature=True,
        database_path=str(tmp_path / "events.db"),
        hubspot_timeout_seconds=1.0,
        hubspot_max_retries=1,
        hubspot_retry_base_delay=0.01,
        webhook_timeout_seconds=0.05,
    )
    client, store = _build_test_client(tmp_path, handler, settings=settings)

    response = _signed_post(client, _sample_payload(event_id="evt_timeout"))
    assert response.status_code == 504
    failed = store.list_failed_events()
    assert len(failed) == 1
    assert "timed out" in (failed[0].error_message or "")


def test_concurrent_duplicate_deliveries_upsert_once(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []
    lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        with lock:
            calls.append((request.method, request.url.path))
        return _success_handler(request)

    client, _ = _build_test_client(tmp_path, handler)
    payload = _sample_payload(event_id="evt_concurrent")

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: _signed_post(client, payload), range(2)))

    assert all(response.status_code in (200, 409) for response in responses)
    assert sum(response.status_code == 200 for response in responses) >= 1
    assert calls.count(("POST", "/crm/v3/objects/contacts")) == 1

"""FastAPI application for receiving Tally webhooks and syncing contacts to HubSpot."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from typing import Any, NoReturn

from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError

from app.hubspot import HubSpotAuthError, HubSpotClient, HubSpotError, HubSpotRateLimitError
from app.storage import EventStore
from app.tally import (
    DEFAULT_FORM_CONFIG,
    FORM_CONFIGS,
    FormConfig,
    TallyWebhookPayload,
    get_form_config,
    map_tally_fields_to_hubspot,
)
from app.utils import JsonFormatter, Settings, SignatureError, load_settings, verify_signature


def _configure_logging(level: str) -> logging.Logger:
    logger = logging.getLogger("tally_hubspot")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def _missing_required_field(contact: dict[str, str], form_config: FormConfig) -> str | None:
    """Return the first required HubSpot property missing from the mapped contact."""
    for field in form_config.required_fields:
        if not contact.get(field):
            return field
    return None


def create_app(
    *,
    settings: Settings | None = None,
    hubspot_client: HubSpotClient | None = None,
    event_store: EventStore | None = None,
    form_configs: Mapping[str, FormConfig] | None = None,
    default_form_config: FormConfig | None = DEFAULT_FORM_CONFIG,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or load_settings()
    logger = _configure_logging(cfg.log_level)
    store = event_store or EventStore(cfg.database_path)
    configs = dict(FORM_CONFIGS if form_configs is None else form_configs)

    app = FastAPI(title="Tally to HubSpot Integration", version="1.0.0")

    def _get_hubspot_client() -> HubSpotClient:
        if hubspot_client is not None:
            return hubspot_client
        return HubSpotClient(
            access_token=cfg.hubspot_access_token,
            base_url=cfg.hubspot_base_url,
            timeout_seconds=cfg.hubspot_timeout_seconds,
            max_retries=cfg.hubspot_max_retries,
            retry_base_delay=cfg.hubspot_retry_base_delay,
        )

    def _log(level: int, message: str, **fields: Any) -> None:
        logger.log(level, message, extra={"extra_fields": fields})

    def _raise_hubspot_failure(exc: HubSpotError, event_id: str) -> NoReturn:
        store.mark_failed(event_id, str(exc))
        if isinstance(exc, HubSpotRateLimitError):
            level, status_code, detail = logging.WARNING, 503, "HubSpot rate limit exceeded"
        elif isinstance(exc, HubSpotAuthError):
            level, status_code, detail = logging.ERROR, 502, "HubSpot authentication error"
        else:
            level, status_code, detail = logging.ERROR, 502, "HubSpot upstream error"

        _log(
            level,
            "HubSpot contact upsert failed",
            event_id=event_id,
            status_code=exc.status_code,
        )
        raise HTTPException(status_code, detail) from exc

    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe: the process is accepting requests."""
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        """Readiness probe: credentials, form registry, and SQLite are usable."""
        checks = {
            "hubspot_access_token": bool(cfg.hubspot_access_token),
            "tally_signing_secret": bool(cfg.tally_signing_secret)
            or not cfg.tally_require_signature,
            "form_configs": bool(configs) or default_form_config is not None,
            "event_store": store.is_ready(),
        }
        failed = [name for name, ok in checks.items() if not ok]
        if failed:
            raise HTTPException(503, f"Not ready: {', '.join(failed)}")
        return {"status": "ready"}

    @app.post("/webhooks/tally")
    async def receive_tally_webhook(request: Request) -> dict[str, Any]:
        raw_body = await request.body()

        if cfg.tally_require_signature:
            if not cfg.tally_signing_secret:
                _log(
                    logging.ERROR,
                    "Tally signing secret missing while signature check is enabled",
                )
                raise HTTPException(500, "Webhook signature verification is not configured")
            try:
                verify_signature(
                    raw_body,
                    request.headers.get("tally-signature"),
                    cfg.tally_signing_secret,
                )
            except SignatureError as exc:
                _log(logging.WARNING, "Rejected Tally webhook signature", reason=str(exc))
                raise HTTPException(401, "Invalid webhook signature") from exc

        try:
            payload = TallyWebhookPayload.model_validate_json(raw_body)
        except (ValidationError, ValueError) as exc:
            _log(logging.WARNING, "Rejected malformed Tally webhook payload")
            raise HTTPException(400, "Malformed webhook payload") from exc

        if payload.eventType != "FORM_RESPONSE":
            _log(
                logging.INFO,
                "Ignored unsupported Tally event type",
                event_id=payload.eventId,
                event_type=payload.eventType,
            )
            raise HTTPException(400, "Unsupported event type")

        form_id = payload.data.formId
        form_config = get_form_config(form_id, configs) or default_form_config
        if form_config is None:
            _log(
                logging.WARNING,
                "Rejected Tally webhook for unregistered form",
                event_id=payload.eventId,
                form_id=form_id,
            )
            raise HTTPException(404, "Unknown form configuration")

        submission_id = payload.data.submissionId or payload.data.responseId
        mapped = map_tally_fields_to_hubspot(payload.data.fields, form_config.field_mapping)

        missing_field = _missing_required_field(mapped, form_config)
        if missing_field is not None:
            detail = (
                "Email is required"
                if missing_field == "email"
                else f"Missing required field: {missing_field}"
            )
            _log(
                logging.WARNING,
                "Rejected Tally submission missing required field",
                event_id=payload.eventId,
                submission_id=submission_id,
                form_id=form_id,
                missing_field=missing_field,
            )
            raise HTTPException(400, detail)

        contact = {**form_config.static_properties, **mapped}

        claim = store.claim_event(payload.eventId, submission_id)
        if claim.state == "duplicate_completed":
            _log(
                logging.INFO,
                "Ignored duplicate Tally webhook event",
                event_id=payload.eventId,
                submission_id=submission_id,
                hubspot_contact_id=claim.hubspot_contact_id,
            )
            return {
                "received": True,
                "duplicate": True,
                "event_id": payload.eventId,
                "hubspot": {
                    "action": claim.hubspot_action,
                    "id": claim.hubspot_contact_id,
                },
            }

        if claim.state == "in_progress":
            raise HTTPException(409, "Event is already being processed")

        try:
            async with asyncio.timeout(cfg.webhook_timeout_seconds):
                result = await _get_hubspot_client().upsert_contact(contact)
        except TimeoutError as exc:
            message = f"HubSpot upsert timed out after {cfg.webhook_timeout_seconds:g}s"
            store.mark_failed(payload.eventId, message)
            _log(
                logging.ERROR,
                "HubSpot contact upsert timed out",
                event_id=payload.eventId,
                timeout_seconds=cfg.webhook_timeout_seconds,
            )
            raise HTTPException(504, "HubSpot request timed out") from exc
        except HubSpotError as exc:
            _raise_hubspot_failure(exc, payload.eventId)

        store.mark_completed(payload.eventId, result["action"], result["id"])
        _log(
            logging.INFO,
            "Synced Tally submission to HubSpot",
            event_id=payload.eventId,
            submission_id=submission_id,
            form_id=form_id,
            form_name=form_config.name,
            hubspot_action=result["action"],
            hubspot_contact_id=result["id"],
        )

        return {
            "received": True,
            "event_id": payload.eventId,
            "hubspot": result,
        }

    return app


app = create_app()

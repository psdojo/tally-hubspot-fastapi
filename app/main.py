"""FastAPI application for receiving Tally webhooks and syncing contacts to HubSpot."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError

from app.config import Settings, load_settings
from app.hubspot import (
    HubSpotAuthError,
    HubSpotClient,
    HubSpotClientError,
    HubSpotRateLimitError,
    HubSpotTransientError,
)
from app.mapping import map_tally_fields_to_hubspot
from app.storage import EventStore
from app.tally import TallySignatureError, TallyWebhookPayload, verify_tally_signature


class _JsonFormatter(logging.Formatter):
    """Minimal structured JSON log formatter."""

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


def _configure_logging(level: str) -> logging.Logger:
    logger = logging.getLogger("tally_hubspot")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(_JsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def create_app(
    *,
    settings: Settings | None = None,
    hubspot_client: HubSpotClient | None = None,
    event_store: EventStore | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or load_settings()
    logger = _configure_logging(cfg.log_level)
    store = event_store or EventStore(cfg.database_path)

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

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhooks/tally")
    async def receive_tally_webhook(request: Request) -> dict[str, Any]:
        raw_body = await request.body()

        if cfg.tally_require_signature:
            if not cfg.tally_signing_secret:
                logger.error("Tally signing secret missing while signature check is enabled")
                raise HTTPException(500, "Webhook signature verification is not configured")
            try:
                verify_tally_signature(
                    raw_body,
                    request.headers.get("tally-signature"),
                    cfg.tally_signing_secret,
                )
            except TallySignatureError as exc:
                logger.warning(
                    "Rejected Tally webhook signature",
                    extra={"extra_fields": {"reason": str(exc)}},
                )
                raise HTTPException(401, "Invalid webhook signature") from exc

        try:
            payload = TallyWebhookPayload.model_validate_json(raw_body)
        except (ValidationError, ValueError) as exc:
            logger.warning("Rejected malformed Tally webhook payload")
            raise HTTPException(400, "Malformed webhook payload") from exc

        if payload.eventType != "FORM_RESPONSE":
            logger.info(
                "Ignored unsupported Tally event type",
                extra={"extra_fields": {"event_id": payload.eventId, "event_type": payload.eventType}},
            )
            raise HTTPException(400, "Unsupported event type")

        submission_id = payload.data.submissionId or payload.data.responseId
        contact = map_tally_fields_to_hubspot(payload.data.fields, cfg.field_mapping)

        if not contact.get("email"):
            logger.warning(
                "Rejected Tally submission missing email",
                extra={"extra_fields": {"event_id": payload.eventId, "submission_id": submission_id}},
            )
            raise HTTPException(400, "Email is required")

        claim = store.claim_event(payload.eventId, submission_id)
        if claim.state == "duplicate_completed":
            logger.info(
                "Ignored duplicate Tally webhook event",
                extra={
                    "extra_fields": {
                        "event_id": payload.eventId,
                        "submission_id": submission_id,
                        "hubspot_contact_id": claim.hubspot_contact_id,
                    }
                },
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

        raw_text = raw_body.decode("utf-8", errors="replace")
        try:
            client = _get_hubspot_client()
            result = await client.upsert_contact(contact)
        except HubSpotAuthError as exc:
            store.mark_failed(payload.eventId, str(exc), raw_text)
            logger.error(
                "HubSpot authentication failed",
                extra={"extra_fields": {"event_id": payload.eventId, "status_code": exc.status_code}},
            )
            raise HTTPException(502, "HubSpot authentication error") from exc
        except HubSpotRateLimitError as exc:
            store.mark_failed(payload.eventId, str(exc), raw_text)
            logger.warning(
                "HubSpot rate limit exceeded",
                extra={"extra_fields": {"event_id": payload.eventId, "status_code": exc.status_code}},
            )
            raise HTTPException(503, "HubSpot rate limit exceeded") from exc
        except (HubSpotTransientError, HubSpotClientError) as exc:
            store.mark_failed(payload.eventId, str(exc), raw_text)
            logger.error(
                "HubSpot contact upsert failed",
                extra={"extra_fields": {"event_id": payload.eventId, "status_code": exc.status_code}},
            )
            raise HTTPException(502, "HubSpot upstream error") from exc

        store.mark_completed(payload.eventId, result["action"], result["id"])
        logger.info(
            "Synced Tally submission to HubSpot",
            extra={
                "extra_fields": {
                    "event_id": payload.eventId,
                    "submission_id": submission_id,
                    "hubspot_action": result["action"],
                    "hubspot_contact_id": result["id"],
                }
            },
        )

        return {
            "received": True,
            "event_id": payload.eventId,
            "hubspot": result,
        }

    return app


app = create_app()

"""CLI utility to replay failed webhook events stored in SQLite."""

from __future__ import annotations

import asyncio
import json

from app.config import load_settings
from app.hubspot import HubSpotClient, HubSpotError
from app.mapping import map_tally_fields_to_hubspot
from app.storage import EventStore
from app.tally import TallyWebhookPayload


async def replay_failed_events(limit: int = 50) -> tuple[int, int]:
    """Replay failed events from the SQLite store. Returns (succeeded, failed)."""
    settings = load_settings()
    store = EventStore(settings.database_path)
    hubspot = HubSpotClient(
        access_token=settings.hubspot_access_token,
        base_url=settings.hubspot_base_url,
        timeout_seconds=settings.hubspot_timeout_seconds,
        max_retries=settings.hubspot_max_retries,
        retry_base_delay=settings.hubspot_retry_base_delay,
    )

    failed_events = store.list_failed_events(limit=limit)
    succeeded = 0
    failed = 0

    for item in failed_events:
        if not item.payload_json:
            failed += 1
            continue

        claim = store.claim_event(item.event_id, item.submission_id)
        if claim.state != "claimed":
            continue

        try:
            payload = TallyWebhookPayload.model_validate(json.loads(item.payload_json))
            contact = map_tally_fields_to_hubspot(payload.data.fields, settings.field_mapping)
            result = await hubspot.upsert_contact(contact)
            store.mark_completed(item.event_id, result["action"], result["id"])
            succeeded += 1
        except (HubSpotError, ValueError) as exc:
            store.mark_failed(item.event_id, str(exc), item.payload_json)
            failed += 1

    return succeeded, failed


def main() -> None:
    succeeded, failed = asyncio.run(replay_failed_events())
    print(json.dumps({"replayed_succeeded": succeeded, "replayed_failed": failed}))


if __name__ == "__main__":
    main()

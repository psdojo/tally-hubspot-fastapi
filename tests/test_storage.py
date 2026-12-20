"""Unit tests for the SQLite idempotency and failure-tracking store."""

from __future__ import annotations

import threading
from pathlib import Path

from app.storage import EventStore


def test_claim_complete_and_duplicate(tmp_path: Path) -> None:
    store = EventStore(str(tmp_path / "events.db"))

    assert store.claim_event("evt_1", "sub_1").state == "claimed"
    assert store.claim_event("evt_1", "sub_1").state == "in_progress"

    store.mark_completed("evt_1", "created", "contact_1")

    claim = store.claim_event("evt_1", "sub_1")
    assert claim.state == "duplicate_completed"
    assert claim.hubspot_action == "created"
    assert claim.hubspot_contact_id == "contact_1"


def test_failed_event_is_listed_and_can_be_reclaimed(tmp_path: Path) -> None:
    store = EventStore(str(tmp_path / "events.db"))
    store.claim_event("evt_1", "sub_1")
    store.mark_failed("evt_1", "HubSpot timeout")

    failed = store.list_failed_events()
    assert len(failed) == 1
    assert failed[0].event_id == "evt_1"
    assert failed[0].submission_id == "sub_1"
    assert failed[0].error_message == "HubSpot timeout"
    assert failed[0].attempts == 1

    assert store.claim_event("evt_1", "sub_1").state == "claimed"
    assert store.list_failed_events() == []


def test_concurrent_claims_allow_only_one_processor(tmp_path: Path) -> None:
    store = EventStore(str(tmp_path / "events.db"))
    barrier = threading.Barrier(8)
    states: list[str] = []
    lock = threading.Lock()

    def claim() -> None:
        barrier.wait()
        state = store.claim_event("evt_shared", "sub_shared").state
        with lock:
            states.append(state)

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert states.count("claimed") == 1
    assert states.count("in_progress") == 7


def test_store_reports_ready(tmp_path: Path) -> None:
    store = EventStore(str(tmp_path / "events.db"))

    assert store.is_ready()
    assert store.claim_event("evt_1").state == "claimed"


def test_mark_completed_clears_previous_failure(tmp_path: Path) -> None:
    store = EventStore(str(tmp_path / "events.db"))
    store.claim_event("evt_1", "sub_1")
    store.mark_failed("evt_1", "boom")
    store.mark_completed("evt_1", "updated", "contact_1")

    assert store.list_failed_events() == []

import json
from pathlib import Path

import pytest
from llm_materials.storage.event_store import (
    CorruptEventLog,
    EventStore,
    EventStoreRevisionConflict,
)
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.events import EventType, make_event


def store_at(root: Path) -> EventStore:
    return EventStore(StorageLayout(root))


def test_events_are_appended_and_read_in_revision_order(tmp_path: Path) -> None:
    store = store_at(tmp_path)
    first = make_event("project-1", 1, EventType.PROJECT_CREATED, "user", {"name": "Al"})
    second = make_event(
        "project-1",
        2,
        EventType.DESIGN_APPROVED,
        "user",
        {"artifact_hash": "a" * 64},
        previous_hash=first.event_hash,
    )

    assert store.append(first, expected_revision=0) == 1
    assert store.append(second, expected_revision=1) == 2
    assert store.read("project-1") == [first, second]
    assert store.read("project-1", after_revision=1) == [second]


def test_identical_duplicate_event_is_idempotent(tmp_path: Path) -> None:
    store = store_at(tmp_path)
    event = make_event("project-1", 1, EventType.PROJECT_CREATED, "user", {})

    store.append(event, expected_revision=0)

    assert store.append(event, expected_revision=0) == 1
    assert store.read("project-1") == [event]


def test_stale_expected_revision_is_rejected(tmp_path: Path) -> None:
    store = store_at(tmp_path)
    first = make_event("project-1", 1, EventType.PROJECT_CREATED, "user", {})
    store.append(first, expected_revision=0)
    second = make_event(
        "project-1",
        2,
        EventType.DESIGN_APPROVED,
        "user",
        {},
        previous_hash=first.event_hash,
    )

    with pytest.raises(EventStoreRevisionConflict):
        store.append(second, expected_revision=0)


def test_checksum_tampering_is_detected(tmp_path: Path) -> None:
    store = store_at(tmp_path)
    event = make_event("project-1", 1, EventType.PROJECT_CREATED, "user", {"name": "Al"})
    store.append(event, expected_revision=0)
    path = StorageLayout(tmp_path).events_file("project-1")
    record = json.loads(path.read_text(encoding="utf-8"))
    record["payload"]["name"] = "Mg"
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    with pytest.raises(CorruptEventLog, match="checksum"):
        store.read("project-1")


def test_damaged_tail_is_not_silently_ignored(tmp_path: Path) -> None:
    store = store_at(tmp_path)
    event = make_event("project-1", 1, EventType.PROJECT_CREATED, "user", {})
    store.append(event, expected_revision=0)
    path = StorageLayout(tmp_path).events_file("project-1")
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"event_id":"partial"')

    with pytest.raises(CorruptEventLog, match="tail"):
        store.read("project-1")


def test_layout_rejects_path_traversal(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path)

    with pytest.raises(ValueError, match="project_id"):
        layout.events_file("../outside")

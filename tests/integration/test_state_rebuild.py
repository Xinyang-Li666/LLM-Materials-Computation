from pathlib import Path

from llm_materials.storage.event_store import EventStore
from llm_materials.storage.index import StateIndex
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.states import WorkflowPhase, fold_events


def test_sqlite_index_can_be_deleted_and_rebuilt_from_events(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path)
    store = EventStore(layout)
    event_types = [
        EventType.PROJECT_CREATED,
        EventType.DESIGN_APPROVED,
        EventType.PLAN_APPROVED,
        EventType.START_AUTHORIZED,
    ]
    previous_hash = None
    for revision, event_type in enumerate(event_types, start=1):
        event = make_event(
            "project-1",
            revision,
            event_type,
            "user",
            {},
            previous_hash=previous_hash,
        )
        store.append(event, expected_revision=revision - 1)
        previous_hash = event.event_hash

    authoritative = fold_events(store.read("project-1"))
    index = StateIndex(layout)
    index.rebuild("project-1", store.read("project-1"))
    assert index.get("project-1") == authoritative

    layout.index_file.unlink()
    rebuilt_index = StateIndex(layout)
    rebuilt_index.rebuild("project-1", store.read("project-1"))

    rebuilt = rebuilt_index.get("project-1")
    assert rebuilt == authoritative
    assert rebuilt is not None
    assert rebuilt.phase is WorkflowPhase.READY

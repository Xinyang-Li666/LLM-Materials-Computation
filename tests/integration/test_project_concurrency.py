from __future__ import annotations

import multiprocessing
from pathlib import Path

from llm_materials.storage.event_store import EventStore, EventStoreRevisionConflict
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.events import EventType, make_event


def _append_competing_event(
    root: str,
    ready: multiprocessing.Queue[str],
    release: multiprocessing.synchronize.Event,
    results: multiprocessing.Queue[str],
    actor: str,
) -> None:
    store = EventStore(StorageLayout(Path(root)))
    current = store.read("project-1")[-1]
    event = make_event(
        "project-1",
        current.revision + 1,
        EventType.DESIGN_DRAFTED,
        actor,
        {"actor": actor},
        previous_hash=current.event_hash,
    )
    ready.put(actor)
    release.wait(10)
    try:
        store.append(event, expected_revision=current.revision)
    except EventStoreRevisionConflict:
        results.put("conflict")
    else:
        results.put("success")


def test_two_processes_cannot_append_the_same_project_revision(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path)
    store = EventStore(layout)
    created = make_event("project-1", 1, EventType.PROJECT_CREATED, "user", {})
    store.append(created, expected_revision=0)

    context = multiprocessing.get_context("spawn")
    ready = context.Queue()
    results = context.Queue()
    release = context.Event()
    workers = [
        context.Process(
            target=_append_competing_event,
            args=(str(tmp_path), ready, release, results, actor),
        )
        for actor in ("worker-a", "worker-b")
    ]
    for worker in workers:
        worker.start()
    assert {ready.get(timeout=15), ready.get(timeout=15)} == {"worker-a", "worker-b"}
    release.set()
    for worker in workers:
        worker.join(timeout=15)
        assert worker.exitcode == 0

    assert sorted((results.get(timeout=5), results.get(timeout=5))) == [
        "conflict",
        "success",
    ]
    assert len(store.read("project-1")) == 2


def test_write_next_allocates_unique_artifact_versions(tmp_path: Path) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))

    first = store.write_next("project-1", ResearchArtifactType.DESIGN, {"name": "one"})
    second = store.write_next("project-1", ResearchArtifactType.DESIGN, {"name": "two"})

    assert (first.version, second.version) == (1, 2)
    assert first.path != second.path

from types import SimpleNamespace

import pytest
from llm_materials.execution.models import NormalizedExecutionState
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactType
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.service import WorkflowService


@pytest.mark.parametrize("submitted", [False, True])
def test_unsubmitted_plan_revision_preserves_history(tmp_path, submitted):
    from llm_materials.workflow.prepared_package import reopen_unsubmitted_prepared_plan

    service = WorkflowService(EventStore(StorageLayout(tmp_path)))
    service.create_project("p", "user")
    service.approve_design("p", "a" * 64, "user")
    service.approve_plan("p", "b" * 64, "user")
    service.authorize_start("p", "user")
    for kind in (EventType.PREPARATION_STARTED, EventType.SUBMISSION_PACKAGE_READY):
        state = service.status("p")
        service.event_store.append(
            make_event(
                "p", state.revision + 1, kind, "test", {}, previous_hash=state.last_event_hash
            ),
            expected_revision=state.revision,
        )
    manifest = service.artifacts.write_next(
        "p", ResearchArtifactType.SUBMISSION, {"attempts": [{"attempt_id": "old"}]}
    )
    plan = service.artifacts.write_next("p", ResearchArtifactType.PLAN, {"revision": 2})

    def intent(_):
        if submitted:
            return object()
        raise KeyError("old")

    ledger = SimpleNamespace(
        get_submission_intent=intent,
        get_attempt=lambda _: SimpleNamespace(
            scheduler_job_id=None, normalized_state=NormalizedExecutionState.UNSUBMITTED
        ),
    )
    scopes = SimpleNamespace(execution_context=lambda _: SimpleNamespace(ledger=ledger))
    before = service.event_store.read("p")
    if submitted:
        with pytest.raises(ValueError, match="submission intent"):
            reopen_unsubmitted_prepared_plan(service, "p", plan, actor="user", scopes=scopes)
        assert service.event_store.read("p") == before
    else:
        reopen_unsubmitted_prepared_plan(service, "p", plan, actor="user", scopes=scopes)
        assert service.status("p").phase.value == "plan_review"
        assert service.event_store.read("p")[:-1] == before
        assert service.artifacts.read("p", ResearchArtifactType.SUBMISSION, 1) == manifest

from __future__ import annotations

import pytest

from llm_materials.contracts.execution import ApprovalStage
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.approval import ApprovalError
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.service import WorkflowService
from llm_materials.workflow.states import WorkflowPhase


def _service(tmp_path) -> WorkflowService:  # type: ignore[no-untyped-def]
    return WorkflowService(EventStore(StorageLayout(tmp_path)))


def _append(service: WorkflowService, event_type: EventType) -> None:
    state = service.status("elastic-project")
    service.event_store.append(
        make_event(
            state.project_id,
            state.revision + 1,
            event_type,
            "test",
            {},
            previous_hash=state.last_event_hash,
        ),
        expected_revision=state.revision,
    )


def _started_service(tmp_path) -> WorkflowService:  # type: ignore[no-untyped-def]
    service = _service(tmp_path)
    service.create_project("elastic-project", "researcher")
    service.approve_design("elastic-project", "a" * 64, "researcher")
    service.approve_plan("elastic-project", "b" * 64, "researcher")
    service.authorize_start("elastic-project", "researcher")
    return service


def test_completed_stage_can_prepare_and_approve_a_newer_submission(tmp_path) -> None:  # type: ignore[no-untyped-def]
    service = _started_service(tmp_path)
    _append(service, EventType.PREPARATION_STARTED)
    _append(service, EventType.SUBMISSION_PACKAGE_READY)
    first = service.approve_submission("elastic-project", 1, "c" * 64, "user")
    _append(service, EventType.EXECUTION_STARTED)
    _append(service, EventType.EXECUTION_COMPLETED)

    service.begin_next_submission_stage("elastic-project", "deterministic:reference-gate")
    assert service.status("elastic-project").phase is WorkflowPhase.PREPARING
    _append(service, EventType.SUBMISSION_PACKAGE_READY)
    second = service.approve_submission("elastic-project", 2, "d" * 64, "user")

    assert second.artifact_version == 2
    assert second.artifact_hash == "d" * 64
    assert second.approval_id != first.approval_id
    current = service.current_approval("elastic-project", ApprovalStage.SUBMISSION)
    assert current == second


def test_new_stage_rejects_version_reuse_hash_conflict_and_rollback(tmp_path) -> None:  # type: ignore[no-untyped-def]
    service = _started_service(tmp_path)
    _append(service, EventType.PREPARATION_STARTED)
    _append(service, EventType.SUBMISSION_PACKAGE_READY)
    service.approve_submission("elastic-project", 2, "c" * 64, "user")
    _append(service, EventType.EXECUTION_STARTED)
    _append(service, EventType.EXECUTION_COMPLETED)
    service.begin_next_submission_stage("elastic-project", "deterministic:reference-gate")
    _append(service, EventType.SUBMISSION_PACKAGE_READY)

    with pytest.raises(ApprovalError, match="same version"):
        service.approve_submission("elastic-project", 2, "d" * 64, "user")
    with pytest.raises(ApprovalError, match="increase monotonically"):
        service.approve_submission("elastic-project", 1, "e" * 64, "user")


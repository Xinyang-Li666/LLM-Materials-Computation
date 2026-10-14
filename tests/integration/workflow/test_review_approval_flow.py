from __future__ import annotations

from pathlib import Path

import pytest
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.approval import ApprovalError
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.service import WorkflowService
from llm_materials.workflow.states import WorkflowPhase


def setup_service(tmp_path: Path) -> tuple[WorkflowService, ResearchArtifactStore]:
    layout = StorageLayout(tmp_path)
    artifacts = ResearchArtifactStore(layout)
    return WorkflowService(EventStore(layout), artifacts=artifacts), artifacts


def draft(
    service: WorkflowService,
    project_id: str,
    event_type: EventType,
    artifact_type: ResearchArtifactType,
    version: int,
    digest: str,
) -> None:
    state = service.status(project_id)
    event = make_event(
        project_id,
        state.revision + 1,
        event_type,
        "planner",
        {
            "artifact_type": artifact_type.value,
            "artifact_version": version,
            "artifact_hash": digest,
        },
        previous_hash=state.last_event_hash,
    )
    service.event_store.append(event, expected_revision=state.revision)


def test_review_phases_approve_the_exact_persisted_artifacts(tmp_path: Path) -> None:
    service, artifacts = setup_service(tmp_path)
    service.create_project("project-1", "researcher")
    design = artifacts.write(
        "project-1", ResearchArtifactType.DESIGN, 1, {"objective": "elastic"}
    )
    draft(
        service,
        "project-1",
        EventType.DESIGN_DRAFTED,
        ResearchArtifactType.DESIGN,
        design.version,
        design.content_hash,
    )

    approved_design = service.approve_design(
        "project-1",
        design.content_hash,
        "researcher",
        artifact_version=design.version,
    )
    assert approved_design.artifact_version == design.version
    assert service.status("project-1").phase is WorkflowPhase.DESIGN_APPROVED

    plan = artifacts.write(
        "project-1", ResearchArtifactType.PLAN, 1, {"steps": ["prepare"]}
    )
    draft(
        service,
        "project-1",
        EventType.PLAN_DRAFTED,
        ResearchArtifactType.PLAN,
        plan.version,
        plan.content_hash,
    )
    approved_plan = service.approve_plan(
        "project-1",
        plan.content_hash,
        "researcher",
        artifact_version=plan.version,
    )
    assert approved_plan.artifact_version == plan.version
    assert service.status("project-1").phase is WorkflowPhase.PLAN_APPROVED

    start = service.authorize_start(
        "project-1",
        "researcher",
        plan_version=plan.version,
        plan_hash=plan.content_hash,
    )
    assert start.artifact_hash == plan.content_hash
    assert service.status("project-1").phase is WorkflowPhase.READY


@pytest.mark.parametrize(
    ("version", "digest"),
    [(2, "a" * 64), (1, "b" * 64)],
)
def test_design_approval_rejects_wrong_version_or_hash(
    tmp_path: Path, version: int, digest: str
) -> None:
    service, artifacts = setup_service(tmp_path)
    service.create_project("project-1", "researcher")
    design = artifacts.write(
        "project-1", ResearchArtifactType.DESIGN, 1, {"objective": "elastic"}
    )
    draft(
        service,
        "project-1",
        EventType.DESIGN_DRAFTED,
        ResearchArtifactType.DESIGN,
        design.version,
        design.content_hash,
    )

    with pytest.raises(ApprovalError, match="pending artifact"):
        service.approve_design(
            "project-1", digest, "researcher", artifact_version=version
        )


def test_review_approval_rejects_missing_persisted_artifact(tmp_path: Path) -> None:
    service, _ = setup_service(tmp_path)
    service.create_project("project-1", "researcher")
    draft(
        service,
        "project-1",
        EventType.DESIGN_DRAFTED,
        ResearchArtifactType.DESIGN,
        1,
        "a" * 64,
    )

    with pytest.raises(ApprovalError, match="persisted"):
        service.approve_design(
            "project-1", "a" * 64, "researcher", artifact_version=1
        )


def test_start_rejects_a_plan_binding_other_than_the_approved_plan(
    tmp_path: Path,
) -> None:
    service, artifacts = setup_service(tmp_path)
    service.create_project("project-1", "researcher")
    design = artifacts.write(
        "project-1", ResearchArtifactType.DESIGN, 1, {"objective": "elastic"}
    )
    draft(
        service,
        "project-1",
        EventType.DESIGN_DRAFTED,
        ResearchArtifactType.DESIGN,
        1,
        design.content_hash,
    )
    service.approve_design("project-1", design.content_hash, "researcher")
    plan = artifacts.write(
        "project-1", ResearchArtifactType.PLAN, 1, {"steps": ["prepare"]}
    )
    draft(
        service,
        "project-1",
        EventType.PLAN_DRAFTED,
        ResearchArtifactType.PLAN,
        1,
        plan.content_hash,
    )
    service.approve_plan("project-1", plan.content_hash, "researcher")

    with pytest.raises(ApprovalError, match="approved plan"):
        service.authorize_start(
            "project-1", "researcher", plan_version=1, plan_hash="f" * 64
        )


def test_review_approval_is_idempotent_for_the_same_binding(tmp_path: Path) -> None:
    service, artifacts = setup_service(tmp_path)
    service.create_project("project-1", "researcher")
    design = artifacts.write(
        "project-1", ResearchArtifactType.DESIGN, 1, {"objective": "elastic"}
    )
    draft(
        service,
        "project-1",
        EventType.DESIGN_DRAFTED,
        ResearchArtifactType.DESIGN,
        1,
        design.content_hash,
    )

    first = service.approve_design("project-1", design.content_hash, "researcher")
    repeated = service.approve_design("project-1", design.content_hash, "researcher")

    assert repeated == first
    assert service.status("project-1").revision == 3


def test_new_design_revision_invalidates_persisted_downstream_approvals(
    tmp_path: Path,
) -> None:
    service, artifacts = setup_service(tmp_path)
    service.create_project("project-1", "researcher")
    design_v1 = artifacts.write(
        "project-1", ResearchArtifactType.DESIGN, 1, {"objective": "elastic"}
    )
    draft(
        service,
        "project-1",
        EventType.DESIGN_DRAFTED,
        ResearchArtifactType.DESIGN,
        1,
        design_v1.content_hash,
    )
    service.approve_design("project-1", design_v1.content_hash, "researcher")
    plan = artifacts.write(
        "project-1", ResearchArtifactType.PLAN, 1, {"steps": ["prepare"]}
    )
    draft(
        service,
        "project-1",
        EventType.PLAN_DRAFTED,
        ResearchArtifactType.PLAN,
        1,
        plan.content_hash,
    )
    service.approve_plan("project-1", plan.content_hash, "researcher")
    service.authorize_start("project-1", "researcher")

    design_v2 = artifacts.write(
        "project-1",
        ResearchArtifactType.DESIGN,
        2,
        {"objective": "elastic", "temperature": "300 K"},
    )
    draft(
        service,
        "project-1",
        EventType.DESIGN_DRAFTED,
        ResearchArtifactType.DESIGN,
        2,
        design_v2.content_hash,
    )
    service.approve_design(
        "project-1",
        design_v2.content_hash,
        "researcher",
        artifact_version=2,
    )

    assert service.current_approval("project-1", ApprovalStage.DESIGN).artifact_version == 2
    assert service.current_approval("project-1", ApprovalStage.PLAN) is None
    assert service.current_approval("project-1", ApprovalStage.START) is None
    assert service.status("project-1").phase is WorkflowPhase.DESIGN_APPROVED

from pathlib import Path

import pytest
from llm_materials.codex_bridge import IntentKind, UserIntent, WorkflowCodexBackend
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.approval import ApprovalError
from llm_materials.workflow.approval_bundle import ApprovalBundleItem
from llm_materials.workflow.artifacts import ResearchArtifactType
from llm_materials.workflow.service import WorkflowService
from llm_materials.workflow.states import WorkflowPhase


def prepared(tmp_path: Path):
    workflow = WorkflowService(EventStore(StorageLayout(tmp_path)))
    workflow.create_project("example", "user")
    design = workflow.artifacts.write("example", ResearchArtifactType.DESIGN, 1, {"d": 1})
    plan = workflow.artifacts.write("example", ResearchArtifactType.PLAN, 1, {"p": 1})
    items = [
        ApprovalBundleItem(stage=stage, artifact_version=1, artifact_hash=digest)
        for stage, digest in [
            (ApprovalStage.DESIGN, design.content_hash),
            (ApprovalStage.PLAN, plan.content_hash),
            (ApprovalStage.START, plan.content_hash),
        ]
    ]
    return workflow, items


def test_one_explicit_confirmation_records_three_gates_and_resumes(tmp_path):
    workflow, items = prepared(tmp_path)
    result = WorkflowCodexBackend(workflow).execute(UserIntent(
        kind=IntentKind.APPROVE_BUNDLE, project_id="example", actor="researcher",
        payload={"items": [item.model_dump(mode="json") for item in items]},
    ))
    assert workflow.status("example").phase is WorkflowPhase.READY
    assert all(record.actor == "researcher" for record in result["approvals"])
    before = workflow.event_store.read("example")
    assert workflow.approve_bundle("example", items, "researcher") == result["approvals"]
    assert workflow.event_store.read("example") == before


def test_invalid_later_gate_does_not_partially_approve(tmp_path):
    workflow, items = prepared(tmp_path)
    # All artifacts exist, but START must use the same plan as PLAN.
    newer = workflow.artifacts.write("example", ResearchArtifactType.PLAN, 2, {"p": 2})
    items[-1] = ApprovalBundleItem(
        stage=ApprovalStage.START, artifact_version=2, artifact_hash=newer.content_hash
    )
    with pytest.raises(ApprovalError, match="does not match"):
        workflow.approve_bundle("example", items, "researcher")
    assert workflow.status("example").revision == 1


def test_missing_frozen_artifact_and_wrong_order_are_rejected(tmp_path):
    workflow, items = prepared(tmp_path)
    with pytest.raises(ApprovalError, match="dependency order"):
        workflow.approve_bundle("example", list(reversed(items)), "user")
    items[1] = items[1].model_copy(update={"artifact_hash": "a" * 64})
    with pytest.raises(ApprovalError, match="persisted artifact"):
        workflow.approve_bundle("example", items, "user")
    assert workflow.status("example").revision == 1


def test_resume_after_one_record_was_persisted(tmp_path):
    workflow, items = prepared(tmp_path)
    first = workflow.approve_design("example", items[0].artifact_hash, "user")
    records = workflow.approve_bundle("example", items, "user")
    assert records[0] == first
    assert workflow.status("example").revision == 4


def test_bundle_cannot_create_submission_preparation(tmp_path):
    workflow, items = prepared(tmp_path)
    submission = workflow.artifacts.write("example", ResearchArtifactType.SUBMISSION, 1, {})
    items.append(ApprovalBundleItem(
        stage=ApprovalStage.SUBMISSION, artifact_version=1, artifact_hash=submission.content_hash
    ))
    with pytest.raises(ApprovalError, match="pending artifact"):
        workflow.approve_bundle("example", items, "user")
    assert workflow.status("example").revision == 1

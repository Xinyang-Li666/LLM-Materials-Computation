import pytest
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.workflow.approval import ApprovalError, ApprovalService


def test_plan_cannot_be_approved_before_design() -> None:
    service = ApprovalService()

    with pytest.raises(ApprovalError, match="design"):
        service.approve_plan("project-1", 1, "b" * 64, "researcher")


def test_start_cannot_be_authorized_before_plan() -> None:
    service = ApprovalService()
    service.approve_design("project-1", 1, "a" * 64, "researcher")

    with pytest.raises(ApprovalError, match="plan"):
        service.authorize_start("project-1", "researcher")


def test_staged_approval_and_repeat_are_idempotent() -> None:
    service = ApprovalService()
    design = service.approve_design("project-1", 1, "a" * 64, "researcher")
    repeated = service.approve_design("project-1", 1, "a" * 64, "researcher")
    plan = service.approve_plan("project-1", 1, "b" * 64, "researcher")
    start = service.authorize_start("project-1", "researcher")

    assert repeated == design
    assert plan.stage is ApprovalStage.PLAN
    assert start.artifact_hash == plan.artifact_hash
    assert service.is_started("project-1")


def test_same_version_with_different_hash_is_rejected() -> None:
    service = ApprovalService()
    service.approve_design("project-1", 1, "a" * 64, "researcher")

    with pytest.raises(ApprovalError, match="same version"):
        service.approve_design("project-1", 1, "c" * 64, "researcher")


def test_new_design_revision_invalidates_downstream_approvals() -> None:
    service = ApprovalService()
    service.approve_design("project-1", 1, "a" * 64, "researcher")
    service.approve_plan("project-1", 1, "b" * 64, "researcher")
    service.authorize_start("project-1", "researcher")

    service.approve_design("project-1", 2, "c" * 64, "researcher")

    assert service.get("project-1", ApprovalStage.DESIGN) is not None
    assert service.get("project-1", ApprovalStage.PLAN) is None
    assert service.get("project-1", ApprovalStage.START) is None


def test_approval_records_defaults_and_warnings() -> None:
    service = ApprovalService()
    approval = service.approve_design(
        "project-1",
        1,
        "a" * 64,
        "researcher",
        accepted_defaults=["thermostat_damping"],
        warnings=["model citation pending"],
    )

    assert approval.accepted_defaults == ["thermostat_damping"]
    assert approval.warnings == ["model citation pending"]


def test_submission_approval_is_bound_to_manifest_version_and_hash() -> None:
    service = ApprovalService()
    service.approve_design("project-1", 1, "a" * 64, "researcher")
    service.approve_plan("project-1", 1, "b" * 64, "researcher")
    service.authorize_start("project-1", "researcher")

    approval = service.approve_submission(
        "project-1", 3, "c" * 64, "researcher"
    )

    assert approval.stage is ApprovalStage.SUBMISSION
    assert service.is_submission_approved("project-1", 3, "c" * 64)
    assert not service.is_submission_approved("project-1", 3, "d" * 64)
    assert not service.is_submission_approved("project-1", 4, "c" * 64)


def test_design_and_plan_reapproval_invalidate_submission_approval() -> None:
    service = ApprovalService()
    service.approve_design("project-1", 1, "a" * 64, "researcher")
    service.approve_plan("project-1", 1, "b" * 64, "researcher")
    service.authorize_start("project-1", "researcher")
    service.approve_submission("project-1", 1, "c" * 64, "researcher")

    service.approve_plan("project-1", 2, "d" * 64, "researcher")
    assert service.get("project-1", ApprovalStage.START) is None
    assert service.get("project-1", ApprovalStage.SUBMISSION) is None

    service.authorize_start("project-1", "researcher")
    service.approve_submission("project-1", 2, "e" * 64, "researcher")
    service.approve_design("project-1", 2, "f" * 64, "researcher")
    assert service.get("project-1", ApprovalStage.PLAN) is None
    assert service.get("project-1", ApprovalStage.START) is None
    assert service.get("project-1", ApprovalStage.SUBMISSION) is None

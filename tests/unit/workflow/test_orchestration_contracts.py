from pathlib import Path

import pytest
from llm_materials.workflow.ports import (
    AnalysisPort,
    CollectionPort,
    KnowledgePort,
    ModelingPort,
    MonitoringPort,
    PlanningPort,
    PreparationPort,
    ReasoningPort,
    ReportingPort,
    SubmissionPort,
)
from llm_materials.workflow.states import WorkflowPhase
from llm_materials.workflow.views import (
    EvidenceSourceSummary,
    ModelSourceSummary,
    OrchestrationResult,
    PauseCode,
    PendingApproval,
)
from pydantic import ValidationError


def test_all_unified_orchestration_ports_are_runtime_checkable() -> None:
    class CompleteAdapter:
        def assess_discussion(self, request): ...  # type: ignore[no-untyped-def]
        def generate_design(self, request): ...  # type: ignore[no-untyped-def]
        def generate_plan(self, request): ...  # type: ignore[no-untyped-def]
        def search(self, request): ...  # type: ignore[no-untyped-def]
        def build(self, request): ...  # type: ignore[no-untyped-def]
        def prepare(self, request): ...  # type: ignore[no-untyped-def]
        def submit(self, request): ...  # type: ignore[no-untyped-def]
        def monitor(self, request): ...  # type: ignore[no-untyped-def]
        def collect(self, request): ...  # type: ignore[no-untyped-def]
        def analyze(self, request): ...  # type: ignore[no-untyped-def]
        def reason(self, request): ...  # type: ignore[no-untyped-def]
        def report(self, request): ...  # type: ignore[no-untyped-def]

    adapter = CompleteAdapter()
    for protocol in (
        PlanningPort,
        KnowledgePort,
        ModelingPort,
        PreparationPort,
        SubmissionPort,
        MonitoringPort,
        CollectionPort,
        AnalysisPort,
        ReasoningPort,
        ReportingPort,
    ):
        assert isinstance(adapter, protocol)


@pytest.mark.parametrize("pause_code", list(PauseCode))
def test_every_pause_has_reason_options_and_user_action_flag(
    pause_code: PauseCode,
) -> None:
    result = OrchestrationResult(
        project_id="project-1",
        phase=WorkflowPhase.DRAFT,
        completed_steps=(),
        pause_code=pause_code,
        message="The workflow paused safely.",
        pending_approval=(
            PendingApproval(
                artifact_type="design",
                artifact_version=1,
                artifact_hash="a" * 64,
                proposed_action="approve design",
            )
            if pause_code is PauseCode.APPROVAL_REQUIRED
            else None
        ),
        unresolved_questions=("Choose the next option.",),
        next_safe_actions=("provide input",),
        requires_user_action=True,
        model_sources=(),
        evidence_sources=(),
    )
    assert result.pause_code is pause_code


def test_approval_pause_requires_hash_bound_artifact_and_action() -> None:
    with pytest.raises(ValidationError, match="pending approval"):
        OrchestrationResult(
            project_id="project-1",
            phase=WorkflowPhase.DESIGN_REVIEW,
            completed_steps=("design",),
            pause_code=PauseCode.APPROVAL_REQUIRED,
            message="Review design.",
            pending_approval=None,
            unresolved_questions=(),
            next_safe_actions=("approve design",),
            requires_user_action=True,
            model_sources=(),
            evidence_sources=(),
        )

    pending = PendingApproval(
        artifact_type="design",
        artifact_version=2,
        artifact_hash="a" * 64,
        proposed_action="approve research design version 2",
    )
    assert pending.artifact_version == 2


@pytest.mark.parametrize(
    "value",
    [
        "Bearer secret-token",
        "C:/private/model.pb",
        str(Path.home() / "private-paper-full-text.md"),
    ],
)
def test_source_summaries_reject_secrets_full_text_and_model_paths(value: str) -> None:
    with pytest.raises(ValidationError):
        ModelSourceSummary(model_id=value, role="planning", route_reason="HIGH_RISK_TASK")
    with pytest.raises(ValidationError):
        EvidenceSourceSummary(
            evidence_id="evidence-1",
            title="Evidence",
            grade="A",
            locator=value,
        )

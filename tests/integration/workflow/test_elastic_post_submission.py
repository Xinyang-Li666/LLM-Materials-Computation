from __future__ import annotations

from llm_materials.execution.models import NormalizedExecutionState
from llm_materials.workflow.approval import ApprovalService
from llm_materials.workflow.elastic_steps import (
    ElasticPostSubmissionRequest,
    ElasticPostSubmissionSteps,
)
from llm_materials.workflow.views import PauseCode
from scientific_reasoning.models import PermissionLevel


def approvals() -> ApprovalService:
    service = ApprovalService()
    service.approve_design("project-1", 1, "1" * 64, "user")
    service.approve_plan("project-1", 1, "2" * 64, "user")
    service.authorize_start("project-1", "user")
    return service


def request(level: PermissionLevel = PermissionLevel.L1) -> ElasticPostSubmissionRequest:
    return ElasticPostSubmissionRequest(
        project_id="project-1",
        attempt_id="attempt-1",
        manifest_version=1,
        manifest_hash="3" * 64,
        next_action_level=level,
        analysis_refs=("artifact://results/elastic",),
        web_evidence_refs=("https://docs.lammps.org/Howto_elastic.html",),
    )


def steps(service: ApprovalService, state: NormalizedExecutionState, calls: list[str]):
    return ElasticPostSubmissionSteps(
        approvals=service,
        submit=lambda attempt: calls.append("submit") or attempt,
        monitor=lambda attempt: calls.append("monitor") or state,
        collect=lambda attempt: calls.append("collect") or {"results": "elastic"},
        analyze=lambda data: calls.append("analyze") or {"facts": ["C11=500 GPa"]},
        knowledge_reason=lambda data: calls.append("reason")
        or {
            "evidence": ["knowledge://method/elastic"],
            "model_priors": ["mechanical stability should be checked"],
        },
        propose_next=lambda data: calls.append("propose") or {"action": "report"},
        report=lambda data: calls.append("report") or "artifact://reports/final",
    )


def test_worker_is_never_called_without_matching_submission_approval() -> None:
    calls: list[str] = []
    result = steps(approvals(), NormalizedExecutionState.FINISHED, calls).run(request())

    assert result.pause_code is PauseCode.APPROVAL_REQUIRED
    assert calls == []


def test_waiting_and_running_states_return_recoverable_monitor_pause() -> None:
    for state in (NormalizedExecutionState.WAITING, NormalizedExecutionState.RUNNING):
        service = approvals()
        service.approve_submission("project-1", 1, "3" * 64, "user")
        calls: list[str] = []

        result = steps(service, state, calls).run(request())

        assert result.pause_code is PauseCode.EXTERNAL_STATE_UNCERTAIN
        assert result.requires_user_action is False
        assert calls == ["submit", "monitor"]


def test_finished_job_collects_analyzes_reasons_proposes_and_reports_in_order() -> None:
    service = approvals()
    service.approve_submission("project-1", 1, "3" * 64, "user")
    calls: list[str] = []

    result = steps(service, NormalizedExecutionState.FINISHED, calls).run(request())

    assert calls == ["submit", "monitor", "collect", "analyze", "reason", "propose", "report"]
    assert result.pause_code is None
    assert result.layers.simulation_facts == ("C11=500 GPa",)
    assert result.layers.knowledge_evidence == ("knowledge://method/elastic",)
    assert result.layers.web_evidence == ("https://docs.lammps.org/Howto_elastic.html",)
    assert result.layers.model_priors == ("mechanical stability should be checked",)
    assert result.report_ref == "artifact://reports/final"


def test_failed_job_stops_before_collection_and_requires_user_action() -> None:
    service = approvals()
    service.approve_submission("project-1", 1, "3" * 64, "user")
    calls: list[str] = []

    result = steps(service, NormalizedExecutionState.FAILED, calls).run(request())

    assert result.pause_code is PauseCode.VALIDATION_FAILED
    assert result.requires_user_action is True
    assert calls == ["submit", "monitor"]


def test_l3_next_action_requires_separate_approval() -> None:
    service = approvals()
    service.approve_submission("project-1", 1, "3" * 64, "user")
    calls: list[str] = []

    result = steps(service, NormalizedExecutionState.FINISHED, calls).run(
        request(PermissionLevel.L3)
    )

    assert result.pause_code is PauseCode.APPROVAL_REQUIRED
    assert result.requires_user_action is True

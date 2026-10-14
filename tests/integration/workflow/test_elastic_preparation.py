from __future__ import annotations

import pytest
from llm_materials.validation.static import (
    IssueSeverity,
    StaticIssue,
    StaticValidationReport,
)
from llm_materials.workflow.approval import ApprovalService
from llm_materials.workflow.elastic_steps import (
    ElasticPreparationRequest,
    ElasticPreparationSteps,
)
from llm_materials.workflow.orchestration import CapabilityUnavailable
from llm_materials.workflow.states import WorkflowPhase


def request(property_kind: str = "elastic_constants") -> ElasticPreparationRequest:
    return ElasticPreparationRequest(
        project_id="project-1",
        property_kind=property_kind,
        structure_request={"source": "llm-matgen"},
        builder_inputs={"state": "300K"},
        task_inputs={"command": "lmp -in in.elastic.lammps"},
        resource_inputs={"queue": "normal"},
        potential_hash="a" * 64,
        structure_hash="b" * 64,
        recipe_hash="c" * 64,
        profile_hash="d" * 64,
        model_contract_hash="e" * 64,
    )


def static_report(*, valid: bool = True) -> StaticValidationReport:
    issues = ()
    if not valid:
        issues = (
            StaticIssue(
                code="INVALID_INPUT",
                severity=IssueSeverity.ERROR,
                message="invalid generated input",
                file="in.elastic",
                line=1,
            ),
        )
    return StaticValidationReport(
        validator_version="test-validator-v1",
        entrypoint="in.elastic",
        command_count=1,
        issues=issues,
        can_generate_preflight=valid,
    )


def test_elastic_entrypoint_rejects_other_properties_with_current_scope() -> None:
    steps = ElasticPreparationSteps(
        matgen=lambda value: value,
        input_builder=lambda value: value,
        static_validator=lambda value: value,
        preflight_builder=lambda value: value,
        dispatcher_prepare=lambda task, resources: {"attempt_id": "unused"},
    )

    with pytest.raises(CapabilityUnavailable, match="diffusion has staged recipes"):
        steps.prepare(request("diffusion"))
    with pytest.raises(CapabilityUnavailable, match="supports elastic constants only"):
        steps.prepare(request("green_kubo_thermal_conductivity"))


def test_elastic_preparation_reuses_components_and_stops_before_submission() -> None:
    calls: list[str] = []
    submitted: list[str] = []

    def stage(name: str, output: object):
        def run(value):  # type: ignore[no-untyped-def]
            calls.append(name)
            assert value is not None
            return output

        return run

    steps = ElasticPreparationSteps(
        matgen=stage("matgen", {"structure_ref": "artifact://structure/1"}),
        input_builder=stage(
            "build_elastic_inputs",
            {"potential_mod": "include potential.mod", "inputs": ["in.elastic"]},
        ),
        static_validator=stage("static_validation", static_report()),
        preflight_builder=stage(
            "preflight",
            {"preflight_hash": "f" * 64, "task": {"id": "preflight"}, "resources": {}},
        ),
        dispatcher_prepare=lambda task, resources: calls.append("dispatcher_prepare")
        or {"attempt_id": "attempt-1", "state": "UNSUBMITTED"},
        submitter=lambda attempt: submitted.append(str(attempt)),
    )

    result = steps.prepare(request())

    assert calls == [
        "matgen",
        "build_elastic_inputs",
        "static_validation",
        "preflight",
        "dispatcher_prepare",
    ]
    assert result.phase is WorkflowPhase.SUBMISSION_REVIEW
    assert submitted == []
    assert result.manifest.potential_hash == "a" * 64
    assert result.manifest.structure_hash == "b" * 64
    assert result.manifest.recipe_hash == "c" * 64
    assert result.manifest.profile_hash == "d" * 64
    assert result.manifest.model_contract_hash == "e" * 64
    assert result.manifest.preflight_hash == "f" * 64


@pytest.mark.parametrize("invalid_report", [None, {"authorized": True}])
def test_invalid_static_validator_result_never_reaches_preflight(
    invalid_report: object,
) -> None:
    called: list[str] = []
    steps = ElasticPreparationSteps(
        matgen=lambda value: value,
        input_builder=lambda value: value,
        static_validator=lambda value: invalid_report,
        preflight_builder=lambda value: called.append("preflight") or value,
        dispatcher_prepare=lambda task, resources: called.append("dispatcher"),
    )

    with pytest.raises(Exception, match="static validation"):
        steps.prepare(request())

    assert called == []


def test_failed_static_report_never_reaches_preflight_or_dispatcher() -> None:
    called: list[str] = []
    steps = ElasticPreparationSteps(
        matgen=lambda value: value,
        input_builder=lambda value: value,
        static_validator=lambda value: static_report(valid=False),
        preflight_builder=lambda value: called.append("preflight") or value,
        dispatcher_prepare=lambda task, resources: called.append("dispatcher"),
    )

    with pytest.raises(Exception, match="authorize preflight"):
        steps.prepare(request())

    assert called == []


def test_any_manifest_hash_change_invalidates_old_submission_approval() -> None:
    approvals = ApprovalService()
    approvals.approve_design("project-1", 1, "1" * 64, "user")
    approvals.approve_plan("project-1", 1, "2" * 64, "user")
    approvals.authorize_start("project-1", "user")
    approvals.approve_submission("project-1", 1, "3" * 64, "user")

    assert approvals.is_submission_approved("project-1", 1, "3" * 64)
    assert not approvals.is_submission_approved("project-1", 1, "4" * 64)

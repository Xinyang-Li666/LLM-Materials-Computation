"""Planning is not invocation evidence."""

import pytest
from llm_materials.config.models import CodexConfig
from llm_materials.routing.codex_policy import CodexModelPolicy, ScientificRole
from llm_materials.routing.dispatch import (
    CodexDispatchResult,
    DispatchLedger,
    DispatchPlanningError,
    ScientificTaskSpec,
    plan_codex_dispatch,
)
from llm_materials.routing.provenance import model_source_from_route


def test_uninvoked_route_never_claims_actual_or_different_model():
    policy = CodexModelPolicy(CodexConfig())
    for primary in (None, "gpt-5.6-sol", "unverified-alias"):
        route = policy.resolve(ScientificRole.REVIEW, primary_model=primary)
        assert route.actual_model is None
        assert route.actual_effort is None
        assert route.review_independence == "unverified"
        summary = model_source_from_route(route, invocation_id="not-proof")
        assert summary.actual_model is None
        assert summary.reported_model_id is None
        assert summary.model_id == "unknown"


@pytest.mark.parametrize("changes", [{"actual_model": "wrong-model"}, {"actual_effort": "high"}])
def test_ledger_rejects_wrong_model_or_effort(tmp_path, changes):
    task = ScientificTaskSpec(
        task_id="x",
        role=ScientificRole.RESEARCH_PLANNING,
        prompt="bounded",
        expected_contract="proposal-v1",
    )
    plan = plan_codex_dispatch((task,), CodexModelPolicy(CodexConfig()), root_context=())
    request = plan.batches[0][0]
    ledger = DispatchLedger(tmp_path)
    ledger.record_plan("project", plan)
    result = CodexDispatchResult.model_validate(
        dict(
            dispatch_id=request.dispatch_id,
            task_id=request.task_id,
            actual_model=request.model,
            actual_effort=request.reasoning_effort,
            expected_contract=request.expected_contract,
            output={},
        )
        | changes
    )
    with pytest.raises(DispatchPlanningError, match="DISPATCH_RESULT_INVALID"):
        ledger.complete("project", result, validator=lambda _: True)


def test_schema_valid_result_without_host_evidence_is_not_verified(tmp_path):
    import json

    task = ScientificTaskSpec(
        task_id="x",
        role=ScientificRole.RESEARCH_PLANNING,
        prompt="bounded",
        expected_contract="proposal-v1",
    )
    plan = plan_codex_dispatch((task,), CodexModelPolicy(CodexConfig()), root_context=())
    request = plan.batches[0][0]
    ledger = DispatchLedger(tmp_path)
    ledger.record_plan("project", plan)
    result = CodexDispatchResult(
        dispatch_id=request.dispatch_id,
        task_id=request.task_id,
        actual_model=request.model,
        actual_effort=request.reasoning_effort,
        expected_contract=request.expected_contract,
        output={},
    )
    ledger.complete("project", result, validator=lambda _: True)
    payload = json.loads(ledger._path("project", request.dispatch_id).read_text())
    assert payload["status"] == "returned_unverified"

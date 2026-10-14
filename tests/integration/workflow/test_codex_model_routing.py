from __future__ import annotations

from pathlib import Path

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


def test_dispatch_intent_recovers_after_restart_and_does_not_duplicate(tmp_path: Path) -> None:
    task = ScientificTaskSpec(
        task_id="expert-plan",
        role=ScientificRole.RESEARCH_PLANNING,
        prompt="Design the bounded elastic workflow.",
        allowed_paths=("artifacts/design/",),
        expected_contract="design-v1",
        parent_artifact_refs=("artifact://research-contract/v1",),
    )
    plan = plan_codex_dispatch(
        (task,), CodexModelPolicy(CodexConfig()), root_context=("selected evidence",)
    )
    first = DispatchLedger(tmp_path)
    first.record_plan("project-1", plan)
    first.record_plan("project-1", plan)

    recovered = DispatchLedger(tmp_path).pending("project-1")

    assert len(recovered) == 1
    assert recovered[0].model == "gpt-5.6-sol"
    assert recovered[0].reasoning_effort.value == "medium"


def test_result_must_pass_schema_validation_before_completion(tmp_path: Path) -> None:
    task = ScientificTaskSpec(
        task_id="critical-analysis",
        role=ScientificRole.CRITICAL_ANALYSIS,
        prompt="Analyze validated calculation artifacts.",
        expected_contract="analysis-v1",
    )
    plan = plan_codex_dispatch((task,), CodexModelPolicy(CodexConfig()), root_context=())
    request = plan.batches[0][0]
    ledger = DispatchLedger(tmp_path)
    ledger.record_plan("project-1", plan)
    result = CodexDispatchResult(
        dispatch_id=request.dispatch_id,
        task_id=request.task_id,
        actual_model=request.model,
        actual_effort=request.reasoning_effort,
        expected_contract=request.expected_contract,
        output={"conclusion": "bounded"},
    )
    with pytest.raises(DispatchPlanningError, match="DISPATCH_RESULT_INVALID"):
        ledger.complete("project-1", result, validator=lambda _value: False)
    assert len(ledger.pending("project-1")) == 1

    ledger.complete("project-1", result, validator=lambda value: "conclusion" in value)
    ledger.complete("project-1", result, validator=lambda value: "conclusion" in value)
    assert ledger.pending("project-1") == ()

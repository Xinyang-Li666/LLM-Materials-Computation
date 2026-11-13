from __future__ import annotations

import pytest
from llm_materials.config.models import CodexConfig
from llm_materials.routing.codex_policy import CodexModelPolicy, ScientificRole
from llm_materials.routing.dispatch import (
    DispatchPlanningError,
    ScientificTaskSpec,
    plan_codex_dispatch,
)


def task(task_id: str, role: ScientificRole, **values: object) -> ScientificTaskSpec:
    return ScientificTaskSpec(
        task_id=task_id,
        role=role,
        prompt=f"Perform bounded task {task_id}",
        allowed_paths=("artifacts/",),
        expected_contract="analysis-result-v1",
        **values,
    )


def test_one_routine_task_stays_with_root() -> None:
    plan = plan_codex_dispatch(
        (task("extract", ScientificRole.TEXT_EXTRACTION),),
        CodexModelPolicy(CodexConfig()),
        root_context=("selected excerpt",),
    )
    assert plan.root_task_ids == ("extract",)
    assert plan.batches == ()


def test_independent_batch_is_capped_and_routes_by_role() -> None:
    tasks = tuple(task(f"format-{index}", ScientificRole.FORMAT_CONVERSION) for index in range(4))
    plan = plan_codex_dispatch(
        tasks,
        CodexModelPolicy(CodexConfig(max_parallel_workers=3)),
        root_context=("selected excerpt",),
    )
    assert [len(batch) for batch in plan.batches] == [3, 1]
    assert all(item.model == "gpt-5.6-luna" for batch in plan.batches for item in batch)


def test_expert_and_critical_tasks_create_bounded_auditable_requests() -> None:
    plan = plan_codex_dispatch(
        (
            task("plan", ScientificRole.RESEARCH_PLANNING),
            task("analyze", ScientificRole.CRITICAL_ANALYSIS),
        ),
        CodexModelPolicy(CodexConfig()),
        root_context=("evidence://selected/1",),
    )
    requests = [item for batch in plan.batches for item in batch]
    assert [item.model for item in requests] == ["gpt-5.6-sol", "gpt-6-astra"]
    assert all("evidence://selected/1" in item.bounded_prompt for item in requests)
    assert all(item.cannot_approve_or_submit for item in requests)


def test_dependent_or_writing_tasks_are_serialized() -> None:
    plan = plan_codex_dispatch(
        (
            task("first", ScientificRole.INPUT_GENERATION, read_only=False),
            task(
                "second",
                ScientificRole.STRUCTURE_CHECK,
                dependencies=("first",),
            ),
        ),
        CodexModelPolicy(CodexConfig()),
        root_context=(),
    )
    assert [len(batch) for batch in plan.batches] == [1, 1]


def test_full_config_secrets_and_oversized_context_are_rejected() -> None:
    policy = CodexModelPolicy(CodexConfig())
    with pytest.raises(DispatchPlanningError, match="PRIVATE_CONTEXT_FORBIDDEN"):
        plan_codex_dispatch(
            (task("plan", ScientificRole.RESEARCH_PLANNING),),
            policy,
            root_context=('api_key="secret"',),
        )
    with pytest.raises(DispatchPlanningError, match="CONTEXT_BUDGET_EXCEEDED"):
        plan_codex_dispatch(
            (task("plan", ScientificRole.RESEARCH_PLANNING),),
            policy,
            root_context=("x" * 4001,),
        )


def test_engineer_execution_scope_keeps_existing_authority_checks() -> None:
    from llm_materials.routing.dispatch import CodexDispatchRequest

    scoped = task(
        "engineer",
        ScientificRole.INPUT_GENERATION,
        read_only=False,
        execution_scope_ref="artifact://approved-submission/v1",
        execution_manifest_hash="a" * 64,
    )
    request = plan_codex_dispatch(
        (scoped,), CodexModelPolicy(CodexConfig()), root_context=()
    ).batches[0][0]
    assert request.cannot_approve_or_submit is True
    assert request.execution_manifest_hash == "a" * 64
    for update in (
        {"cannot_approve_or_submit": False},
        {"allowed_paths": ["C:/private"]},
        {"execution_manifest_hash": None},
    ):
        with pytest.raises(ValueError):
            CodexDispatchRequest.model_validate({**request.model_dump(), **update})

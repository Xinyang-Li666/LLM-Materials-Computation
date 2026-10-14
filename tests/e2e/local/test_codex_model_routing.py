from __future__ import annotations

from datetime import UTC, datetime, timedelta

from llm_materials.config.models import CodexConfig, ReasoningEffort
from llm_materials.routing.approval import (
    ModelOverrideApproval,
    ModelOverrideProposal,
    authorize_override,
)
from llm_materials.routing.codex_policy import CodexModelPolicy, ScientificRole
from llm_materials.routing.dispatch import ScientificTaskSpec, plan_codex_dispatch
from llm_materials.routing.provenance import model_source_from_route


def spec(task_id: str, role: ScientificRole) -> ScientificTaskSpec:
    return ScientificTaskSpec(
        task_id=task_id,
        role=role,
        prompt=f"Bounded {task_id}",
        expected_contract="result-v1",
    )


def test_configured_routes_override_gate_and_report_provenance() -> None:
    policy = CodexModelPolicy(CodexConfig())
    tasks = (
        spec("routine-1", ScientificRole.TEXT_EXTRACTION),
        spec("routine-2", ScientificRole.FORMAT_CONVERSION),
        spec("expert", ScientificRole.RESEARCH_PLANNING),
        spec("critical", ScientificRole.CRITICAL_ANALYSIS),
    )
    plan = plan_codex_dispatch(tasks, policy, root_context=("selected evidence",))
    models = [item.model for batch in plan.batches for item in batch]
    assert models == [
        "gpt-5.6-luna",
        "gpt-5.6-luna",
        "gpt-5.6-sol",
        "gpt-6-astra",
    ]
    assert (
        policy.resolve(ScientificRole.REVIEW, primary_model="gpt-5.6-sol").actual_model
        == "gpt-6-astra"
    )
    assert (
        policy.resolve(ScientificRole.REVIEW, primary_model="gpt-6-astra").actual_model
        == "gpt-5.6-sol"
    )

    limited = CodexModelPolicy(CodexConfig(), available_models={"gpt-5.6-sol", "gpt-5.6-terra"})
    unavailable = limited.resolve(ScientificRole.CRITICAL_ANALYSIS)
    assert unavailable.actual_model is None and unavailable.approval_required
    fallback = limited.resolve(
        ScientificRole.CRITICAL_ANALYSIS,
        requested_model="gpt-5.6-sol",
        requested_effort=ReasoningEffort.MEDIUM,
    )
    proposal = ModelOverrideProposal.create(
        project_id="project-routing",
        task_id="critical",
        phase="analysis",
        config_hash="a" * 64,
        original_route=unavailable,
        proposed_route=fallback,
        reason="configured model unavailable",
        impact="lower-capability fallback",
        scope="task",
        expires_at=datetime.now(UTC) + timedelta(minutes=30),
    )
    approved = ModelOverrideApproval(
        proposal_hash=proposal.proposal_hash,
        project_id=proposal.project_id,
        task_id=proposal.task_id,
        config_hash=proposal.config_hash,
        actor="researcher",
        approved_at=datetime.now(UTC),
    )
    route = authorize_override(
        proposal,
        approved,
        config_hash=proposal.config_hash,
        task_id=proposal.task_id,
    )
    summary = model_source_from_route(route, dispatch_id="dispatch-safe-id")
    rendered = summary.model_dump_json()
    assert summary.actual_model == "gpt-5.6-sol"
    assert summary.fallback is True
    assert summary.actual_effort == "medium"
    assert "api_key" not in rendered.casefold()
    assert ".local" not in rendered

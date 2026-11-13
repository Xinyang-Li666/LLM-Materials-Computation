from __future__ import annotations

import pytest
from llm_materials.config.models import CodexConfig, ModelRoute, ReasoningEffort
from llm_materials.routing.codex_policy import (
    CodexModelPolicy,
    ModelPolicyError,
    ModelTier,
    ScientificRole,
)
from pydantic import ValidationError


def test_approved_role_mapping_and_review_independence() -> None:
    policy = CodexModelPolicy(CodexConfig())
    expected = {
        ScientificRole.ROOT_ORCHESTRATION: ("gpt-5.6-sol", ModelTier.ROOT),
        ScientificRole.TEXT_EXTRACTION: ("gpt-5.6-luna", ModelTier.ROUTINE),
        ScientificRole.INPUT_GENERATION: ("gpt-5.6-terra", ModelTier.STANDARD),
        ScientificRole.RESEARCH_PLANNING: ("gpt-5.6-sol", ModelTier.EXPERT),
        ScientificRole.CRITICAL_ANALYSIS: ("gpt-6-astra", ModelTier.CRITICAL),
    }
    for role, (model, tier) in expected.items():
        route = policy.resolve(role)
        assert (route.desired_model, route.tier) == (model, tier)
        assert route.desired_effort is ReasoningEffort.MEDIUM
        assert route.actual_model is None and route.actual_effort is None
        assert route.approved_by_policy and not route.approval_required

    sol_review = policy.resolve(ScientificRole.REVIEW, primary_model="gpt-5.6-sol")
    astra_review = policy.resolve(ScientificRole.REVIEW, primary_model="gpt-6-astra")
    assert sol_review.desired_model == "gpt-6-astra"
    assert astra_review.desired_model == "gpt-5.6-sol"
    assert sol_review.review_independence == "unverified"


def test_any_model_or_effort_difference_requires_approval() -> None:
    policy = CodexModelPolicy(CodexConfig())
    raised = policy.resolve(
        ScientificRole.RESEARCH_PLANNING,
        requested_effort=ReasoningEffort.HIGH,
    )
    lowered = policy.resolve(
        ScientificRole.RESEARCH_PLANNING,
        requested_effort=ReasoningEffort.LOW,
    )
    replaced = policy.resolve(
        ScientificRole.RESEARCH_PLANNING,
        requested_model="gpt-6-astra",
    )
    assert all(route.approval_required for route in (raised, lowered, replaced))
    assert all(not route.approved_by_policy for route in (raised, lowered, replaced))


def test_unavailable_critical_model_pauses_without_silent_fallback() -> None:
    route = CodexModelPolicy(
        CodexConfig(), available_models={"gpt-5.6-sol", "gpt-5.6-terra"}
    ).resolve(ScientificRole.CRITICAL_ANALYSIS)

    assert route.approval_required
    assert route.actual_model is None
    assert route.reason == "CONFIGURED_MODEL_UNAVAILABLE"


def test_policy_rejects_unknown_model_and_bad_concurrency() -> None:
    config = CodexConfig()
    bad = config.model_copy(
        update={
            "root": ModelRoute(model="unknown-model"),
        }
    )
    with pytest.raises(ModelPolicyError, match="MODEL_NOT_ALLOWED"):
        CodexModelPolicy(bad)
    with pytest.raises(ValidationError):
        CodexConfig(max_parallel_workers=4)

"""Deterministic role-to-model policy for Codex logical agents."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from ..config.models import CodexConfig, ModelRoute, ReasoningEffort
from ..contracts.common import NonEmptyStr, StrictContract


class ModelTier(StrEnum):
    ROOT = "root"
    ROUTINE = "routine"
    STANDARD = "standard"
    EXPERT = "expert"
    CRITICAL = "critical"
    REVIEW = "review"


class ScientificRole(StrEnum):
    ROOT_ORCHESTRATION = "root_orchestration"
    TEXT_EXTRACTION = "text_extraction"
    FORMAT_CONVERSION = "format_conversion"
    STATUS_SUMMARY = "status_summary"
    INPUT_GENERATION = "input_generation"
    STRUCTURE_CHECK = "structure_check"
    TASK_ORGANIZATION = "task_organization"
    RESEARCH_PLANNING = "research_planning"
    MODELING_DECISION = "modeling_decision"
    LAMMPS_DESIGN = "lammps_design"
    FAILURE_DIAGNOSIS = "failure_diagnosis"
    CRITICAL_ANALYSIS = "critical_analysis"
    EVIDENCE_CONFLICT = "evidence_conflict"
    NEXT_STEP_DECISION = "next_step_decision"
    REVIEW = "review"


_ROLE_TIER = {
    ScientificRole.ROOT_ORCHESTRATION: ModelTier.ROOT,
    ScientificRole.TEXT_EXTRACTION: ModelTier.ROUTINE,
    ScientificRole.FORMAT_CONVERSION: ModelTier.ROUTINE,
    ScientificRole.STATUS_SUMMARY: ModelTier.ROUTINE,
    ScientificRole.INPUT_GENERATION: ModelTier.STANDARD,
    ScientificRole.STRUCTURE_CHECK: ModelTier.STANDARD,
    ScientificRole.TASK_ORGANIZATION: ModelTier.STANDARD,
    ScientificRole.RESEARCH_PLANNING: ModelTier.EXPERT,
    ScientificRole.MODELING_DECISION: ModelTier.EXPERT,
    ScientificRole.LAMMPS_DESIGN: ModelTier.EXPERT,
    ScientificRole.FAILURE_DIAGNOSIS: ModelTier.EXPERT,
    ScientificRole.CRITICAL_ANALYSIS: ModelTier.CRITICAL,
    ScientificRole.EVIDENCE_CONFLICT: ModelTier.CRITICAL,
    ScientificRole.NEXT_STEP_DECISION: ModelTier.CRITICAL,
    ScientificRole.REVIEW: ModelTier.REVIEW,
}
_ALLOWED_MODELS = {"gpt-5.6-luna", "gpt-5.6-terra", "gpt-5.6-sol", "gpt-6-astra"}


class ResolvedModelRoute(StrictContract):
    role: ScientificRole
    tier: ModelTier
    desired_model: NonEmptyStr
    actual_model: NonEmptyStr | None
    desired_effort: ReasoningEffort
    actual_effort: ReasoningEffort | None
    reason: NonEmptyStr
    fallback: bool = False
    review_independence: Literal["not_applicable", "different_model", "role_separated_only"]
    approved_by_policy: bool
    approval_required: bool


class ModelPolicyError(ValueError):
    pass


class CodexModelPolicy:
    def __init__(
        self,
        config: CodexConfig,
        *,
        available_models: set[str] | None = None,
    ) -> None:
        routes = (config.root, *config.model_policy.values())
        if any(route.model not in _ALLOWED_MODELS for route in routes):
            raise ModelPolicyError("MODEL_NOT_ALLOWED")
        self.config = config
        self.available_models = available_models

    def resolve(
        self,
        role: ScientificRole,
        *,
        requested_model: str | None = None,
        requested_effort: ReasoningEffort | None = None,
        primary_model: str | None = None,
    ) -> ResolvedModelRoute:
        tier = _ROLE_TIER[role]
        configured = self._configured(tier)
        desired_model = configured.model
        independence: Literal["not_applicable", "different_model", "role_separated_only"] = (
            "not_applicable"
        )
        if tier is ModelTier.REVIEW:
            if primary_model == desired_model and configured.alternate_model is not None:
                desired_model = configured.alternate_model
            independence = (
                "different_model" if primary_model != desired_model else "role_separated_only"
            )
        proposed_model = requested_model or desired_model
        proposed_effort = requested_effort or configured.reasoning_effort
        changed = (
            proposed_model != desired_model or proposed_effort is not configured.reasoning_effort
        )
        unavailable = (
            self.available_models is not None and proposed_model not in self.available_models
        )
        if unavailable:
            return ResolvedModelRoute(
                role=role,
                tier=tier,
                desired_model=proposed_model,
                actual_model=None,
                desired_effort=proposed_effort,
                actual_effort=None,
                reason="CONFIGURED_MODEL_UNAVAILABLE",
                review_independence=independence,
                approved_by_policy=False,
                approval_required=True,
            )
        return ResolvedModelRoute(
            role=role,
            tier=tier,
            desired_model=proposed_model,
            actual_model=proposed_model,
            desired_effort=proposed_effort,
            actual_effort=proposed_effort,
            reason="OVERRIDE_PROPOSED" if changed else "CONFIGURED_POLICY",
            fallback=changed,
            review_independence=independence,
            approved_by_policy=not changed,
            approval_required=changed,
        )

    def _configured(self, tier: ModelTier) -> ModelRoute:
        if tier is ModelTier.ROOT:
            return self.config.root
        return self.config.model_policy[tier.value]

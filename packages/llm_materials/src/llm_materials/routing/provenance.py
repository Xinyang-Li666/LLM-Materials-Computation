"""Safe conversion of resolved routes into report-visible model provenance."""

from __future__ import annotations

from ..workflow.views import ModelSourceSummary
from .codex_policy import ResolvedModelRoute


def model_source_from_route(
    route: ResolvedModelRoute,
    *,
    dispatch_id: str | None = None,
    invocation_id: str | None = None,
) -> ModelSourceSummary:
    actual = route.actual_model or route.desired_model
    return ModelSourceSummary(
        model_id=actual,
        role=route.role.value,
        route_reason=route.reason,
        reported_model_id=actual,
        review_independence=route.review_independence,
        desired_model=route.desired_model,
        actual_model=route.actual_model,
        desired_effort=route.desired_effort.value,
        actual_effort=(route.actual_effort.value if route.actual_effort is not None else None),
        fallback=route.fallback,
        invocation_id=invocation_id,
        dispatch_id=dispatch_id,
    )

from __future__ import annotations

import json

import httpx
from scientific_reasoning import (
    CostSource,
    LLMOutput,
    OutputValidation,
    PermissionLevel,
    ReviewIndependence,
    RoutingRequest,
    RoutingStatus,
    ScientificTask,
    build_model_router,
)
from scientific_reasoning.clients import OpenAICompatibleSettings, ProviderCapabilities


class PrefixValidator:
    def validate(self, task: ScientificTask, output: LLMOutput) -> OutputValidation:
        valid = output.content.startswith("VALID:")
        return OutputValidation(
            valid=valid,
            failure_codes=() if valid else ("BAD_FORMAT",),
        )


def settings(*, retries: int = 0) -> OpenAICompatibleSettings:
    return OpenAICompatibleSettings(
        base_url="https://llm.example.test/v1",
        api_key="integration-secret",
        low_cost_model="economy",
        strong_model="strong",
        reviewer_model="reviewer",
        timeout_seconds=5,
        max_retries=retries,
        capabilities=ProviderCapabilities(),
    )


def response(model: str, content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": f"request-{model}",
            "model": f"{model}-reported",
            "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        },
    )


def request(
    task: ScientificTask,
    *,
    require_independent_review: bool = False,
) -> RoutingRequest:
    return RoutingRequest(
        request_id=f"route-{task.value}",
        task=task,
        role="planning",
        prompt="Use only the supplied evidence.",
        contract_ref="contract://test/v1",
        evidence_refs=("artifact://input/1",),
        permission_level=PermissionLevel.L1,
        require_independent_review=require_independent_review,
    )


def requested_model(http_request: httpx.Request) -> str:
    payload = json.loads(http_request.content)
    return str(payload["model"])


def test_routine_task_uses_low_cost_model_and_preserves_unknown_cost() -> None:
    observed: list[str] = []

    def handler(http_request: httpx.Request) -> httpx.Response:
        model = requested_model(http_request)
        observed.append(model)
        return response(model, "VALID: extracted")

    router = build_model_router(
        settings(),
        PrefixValidator(),
        transport=httpx.MockTransport(handler),
    )

    result = router.run(request(ScientificTask.EXTRACTION))

    assert observed == ["economy"]
    assert result.status is RoutingStatus.COMPLETED
    assert result.records[0].reported_model_id == "economy-reported"
    assert result.records[0].cost_usd is None
    assert result.records[0].cost_source is CostSource.UNKNOWN


def test_invalid_low_cost_output_retries_then_escalates_to_strong_model() -> None:
    observed: list[str] = []

    def handler(http_request: httpx.Request) -> httpx.Response:
        model = requested_model(http_request)
        observed.append(model)
        content = "VALID: corrected" if model == "strong" else "invalid"
        return response(model, content)

    router = build_model_router(
        settings(),
        PrefixValidator(),
        transport=httpx.MockTransport(handler),
    )

    result = router.run(request(ScientificTask.FORMATTING))

    assert observed == ["economy", "economy", "strong"]
    assert [record.route_reason for record in result.records] == [
        "ROUTINE_TASK",
        "ROUTINE_TASK",
        "LOW_COST_VALIDATION_FAILED",
    ]


def test_strong_model_failure_returns_diagnostic_pause() -> None:
    def handler(http_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"message": "temporarily unavailable"}})

    router = build_model_router(
        settings(),
        PrefixValidator(),
        transport=httpx.MockTransport(handler),
    )

    result = router.run(request(ScientificTask.PLANNING))

    assert result.status is RoutingStatus.PAUSED
    assert result.pause_reason == "STRONG_MODEL_UNAVAILABLE"


def test_publication_conclusion_uses_independent_reviewer() -> None:
    observed: list[str] = []

    def handler(http_request: httpx.Request) -> httpx.Response:
        model = requested_model(http_request)
        observed.append(model)
        return response(model, f"VALID: {model}")

    router = build_model_router(
        settings(),
        PrefixValidator(),
        transport=httpx.MockTransport(handler),
    )

    result = router.run(request(ScientificTask.PUBLICATION_CONCLUSION))

    assert observed == ["strong", "reviewer"]
    assert result.status is RoutingStatus.COMPLETED
    assert result.review_independence is ReviewIndependence.INDEPENDENT
    assert [record.review_mode for record in result.records] == [False, True]

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from scientific_reasoning.clients import (
    LLMAuthenticationError,
    LLMRateLimitError,
    LLMRequestError,
    LLMResponseFormatError,
    LLMServerError,
    LLMTimeoutError,
    LLMTransportError,
    OpenAICompatibleClient,
    OpenAICompatibleSettings,
    ProviderCapabilities,
)
from scientific_reasoning.models import PermissionLevel
from scientific_reasoning.routing import (
    CostSource,
    ModelInvocation,
    ModelUnavailableError,
    ScientificTask,
)


def settings(
    *,
    capabilities: ProviderCapabilities | None = None,
    max_retries: int = 0,
) -> OpenAICompatibleSettings:
    return OpenAICompatibleSettings(
        base_url="https://llm.example.test/v1",
        api_key="super-secret-api-key",
        low_cost_model="economy",
        strong_model="strong",
        reviewer_model="reviewer",
        timeout_seconds=12,
        max_retries=max_retries,
        capabilities=capabilities or ProviderCapabilities(),
    )


def invocation(*, schema: dict[str, object] | None = None) -> ModelInvocation:
    return ModelInvocation(
        request_id="request-1",
        model_id="strong",
        role="analysis",
        task=ScientificTask.SCIENTIFIC_INTERPRETATION,
        prompt="Explain the elastic result from the supplied evidence.",
        contract_ref="contract://elastic/v1",
        evidence_refs=("artifact://analysis/elastic.json",),
        permission_level=PermissionLevel.L1,
        correction_number=0,
        review_mode=False,
        output_schema=schema,
    )


def response_payload() -> dict[str, object]:
    return {
        "id": "chatcmpl-123",
        "model": "provider-strong-2026-09",
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": '{"answer":"stable"}'},
            }
        ],
        "usage": {
            "prompt_tokens": 120,
            "completion_tokens": 25,
            "prompt_tokens_details": {"cached_tokens": 20},
        },
    }


def client_with_handler(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    configured: OpenAICompatibleSettings | None = None,
    clock_values: list[float] | None = None,
) -> OpenAICompatibleClient:
    values = iter(clock_values or [10.0, 10.25])
    return OpenAICompatibleClient(
        configured or settings(),
        transport=httpx.MockTransport(handler),
        clock=lambda: next(values),
        sleeper=lambda _: None,
    )


def test_client_posts_minimal_compatible_chat_completion_without_secret_in_body() -> None:
    observed: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        observed["url"] = str(request.url)
        observed["authorization"] = request.headers["authorization"]
        observed["body"] = json.loads(request.content)
        return httpx.Response(200, json=response_payload(), headers={"x-request-id": "req-abc"})

    result = client_with_handler(handler).complete(invocation())

    body = observed["body"]
    assert observed["url"] == "https://llm.example.test/v1/chat/completions"
    assert observed["authorization"] == "Bearer super-secret-api-key"
    assert isinstance(body, dict)
    assert body["model"] == "strong"
    assert [message["role"] for message in body["messages"]] == ["developer", "user"]
    assert "super-secret-api-key" not in json.dumps(body)
    assert result.provider_request_id == "req-abc"
    assert result.reported_model_id == "provider-strong-2026-09"
    assert result.input_tokens == 120
    assert result.output_tokens == 25
    assert result.cached_tokens == 20
    assert result.finish_reason == "stop"
    assert result.latency_ms == 250
    assert result.attempt_count == 1
    assert result.cost_usd is None
    assert result.cost_source is CostSource.UNKNOWN


def test_system_role_is_used_when_developer_role_is_not_supported() -> None:
    roles: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        roles.extend(message["role"] for message in json.loads(request.content)["messages"])
        return httpx.Response(200, json=response_payload())

    configured = settings(
        capabilities=ProviderCapabilities(supports_developer_role=False)
    )
    client_with_handler(handler, configured=configured).complete(invocation())

    assert roles == ["system", "user"]


def test_json_schema_is_sent_only_when_supported_and_supplied() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=response_payload())

    schema = {
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
        "additionalProperties": False,
    }
    configured = settings(
        capabilities=ProviderCapabilities(supports_json_schema=True)
    )
    client_with_handler(handler, configured=configured).complete(invocation(schema=schema))

    response_format = bodies[0]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["schema"] == schema


def test_json_object_fallback_and_capability_off_behavior() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=response_payload())

    client_with_handler(handler).complete(invocation())
    off = settings(
        capabilities=ProviderCapabilities(
            supports_json_object=False,
            supports_json_schema=False,
        )
    )
    client_with_handler(handler, configured=off).complete(invocation())

    assert bodies[0]["response_format"] == {"type": "json_object"}
    assert "response_format" not in bodies[1]


@pytest.mark.parametrize(
    ("status", "cause_type"),
    [
        (400, LLMRequestError),
        (401, LLMAuthenticationError),
        (403, LLMAuthenticationError),
        (429, LLMRateLimitError),
        (500, LLMServerError),
    ],
)
def test_http_failures_are_classified(status: int, cause_type: type[Exception]) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, json={"error": {"message": "provider failed"}})

    with pytest.raises(ModelUnavailableError) as raised:
        client_with_handler(handler).complete(invocation())

    assert isinstance(raised.value.__cause__, cause_type)
    assert calls == 1


@pytest.mark.parametrize("status", [429, 500, 503])
def test_retryable_http_failures_use_the_configured_attempt_budget(status: int) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(status, json={"error": {"message": "try again"}})
        return httpx.Response(200, json=response_payload())

    result = client_with_handler(handler, configured=settings(max_retries=2)).complete(invocation())

    assert calls == 3
    assert result.attempt_count == 3


def test_authentication_failure_is_never_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with pytest.raises(ModelUnavailableError) as raised:
        client_with_handler(handler, configured=settings(max_retries=5)).complete(invocation())

    assert isinstance(raised.value.__cause__, LLMAuthenticationError)
    assert calls == 1


@pytest.mark.parametrize(
    ("transport_error", "cause_type"),
    [
        (httpx.ReadTimeout("timeout"), LLMTimeoutError),
        (httpx.ConnectError("offline"), LLMTransportError),
    ],
)
def test_transport_failures_are_diagnosable_and_retryable(
    transport_error: Exception, cause_type: type[Exception]
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise transport_error

    with pytest.raises(ModelUnavailableError) as raised:
        client_with_handler(handler, configured=settings(max_retries=1)).complete(invocation())

    assert isinstance(raised.value.__cause__, cause_type)
    assert calls == 2


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {"content": ""}}]},
        {"choices": [{"message": {"content": None}}]},
    ],
)
def test_missing_assistant_text_is_a_response_format_error(payload: dict[str, object]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    with pytest.raises(ModelUnavailableError) as raised:
        client_with_handler(handler).complete(invocation())

    assert isinstance(raised.value.__cause__, LLMResponseFormatError)

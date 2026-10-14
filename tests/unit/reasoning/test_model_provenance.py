import json
from collections import deque
from pathlib import Path

import pytest
from scientific_reasoning.clients.provenance import (
    ModelProvenanceWriter,
    ProvenanceConflictError,
    summarize_model_sources,
)
from scientific_reasoning.models import PermissionLevel
from scientific_reasoning.routing import (
    CostSource,
    LLMOutput,
    ModelInvocation,
    ModelProfile,
    ModelRouter,
    ModelTier,
    OutputValidation,
    ReviewIndependence,
    RoleConfig,
    RoutingRequest,
    RoutingResult,
    RoutingStatus,
    ScientificTask,
)


class RecordingClient:
    def __init__(self, outputs: list[LLMOutput]) -> None:
        self.outputs = deque(outputs)
        self.invocations: list[ModelInvocation] = []

    def complete(self, invocation: ModelInvocation) -> LLMOutput:
        self.invocations.append(invocation)
        return self.outputs.popleft()


class AlwaysValid:
    def validate(self, task: ScientificTask, output: LLMOutput) -> OutputValidation:
        return OutputValidation(valid=True, failure_codes=())


def test_unknown_cost_serializes_as_json_null() -> None:
    output = LLMOutput(
        content="VALID: result",
        model_version=None,
        input_tokens=12,
        output_tokens=4,
        cost_usd=None,
    )

    payload = json.loads(output.model_dump_json())

    assert payload["cost_usd"] is None
    assert payload["cost_source"] == "unknown"


def test_legacy_minimal_output_gets_safe_provenance_defaults() -> None:
    output = LLMOutput(
        content="VALID: legacy",
        model_version="legacy-version",
        input_tokens=2,
        output_tokens=1,
        cost_usd=0.1,
    )

    assert output.provider_request_id is None
    assert output.reported_model_id is None
    assert output.cached_tokens == 0
    assert output.latency_ms == 0
    assert output.finish_reason is None
    assert output.attempt_count == 1


def test_router_propagates_complete_provider_provenance() -> None:
    output = LLMOutput(
        content="VALID: planned",
        model_version="provider-build-9",
        provider_request_id="req-123",
        reported_model_id="provider-strong-2026-09",
        input_tokens=120,
        output_tokens=30,
        cached_tokens=40,
        cost_usd=0.024,
        cost_source=CostSource.CONFIGURED_CATALOG,
        latency_ms=875,
        finish_reason="stop",
        attempt_count=2,
    )
    client = RecordingClient([output])
    router = ModelRouter(
        (ModelProfile(model_id="strong", tier=ModelTier.STRONG, available=True),),
        RoleConfig(
            role="planning",
            low_cost_model="strong",
            strong_model="strong",
            reviewer_model="strong",
        ),
        client,
        AlwaysValid(),
    )
    request = RoutingRequest(
        request_id="route-plan-1",
        task=ScientificTask.PLANNING,
        role="planning",
        prompt="Plan the approved elastic calculation.",
        contract_ref="contract://elastic/v1",
        evidence_refs=("artifact://brief/v1",),
        permission_level=PermissionLevel.L1,
    )

    result = router.run(request)
    record = result.records[0]

    assert record.model_id == "strong"
    assert record.reported_model_id == "provider-strong-2026-09"
    assert record.provider_request_id == "req-123"
    assert record.cached_tokens == 40
    assert record.latency_ms == 875
    assert record.finish_reason == "stop"
    assert record.attempt_count == 2
    assert record.cost_usd == 0.024
    assert record.cost_source is CostSource.CONFIGURED_CATALOG


def routed_call() -> tuple[RoutingRequest, RoutingResult]:
    request = RoutingRequest(
        request_id="route-plan-1",
        task=ScientificTask.PLANNING,
        role="planning",
        prompt="private source body and Authorization: Bearer secret-token",
        contract_ref="contract://elastic/v1",
        evidence_refs=("artifact://brief/v1", "manual://lammps/fix-box-relax"),
        permission_level=PermissionLevel.L1,
    )
    result = RoutingResult(
        request_id=request.request_id,
        status=RoutingStatus.COMPLETED,
        permission_level=PermissionLevel.L1,
        primary_output="private source body",
        review_output=None,
        records=(
            ModelRouter(
                (
                    ModelProfile(
                        model_id="strong",
                        tier=ModelTier.STRONG,
                        available=True,
                    ),
                ),
                RoleConfig(
                    role="planning",
                    low_cost_model="strong",
                    strong_model="strong",
                    reviewer_model="strong",
                ),
                RecordingClient(
                    [
                        LLMOutput(
                            content="private source body",
                            model_version="provider-build-9",
                            input_tokens=20,
                            output_tokens=10,
                            cost_usd=None,
                        )
                    ]
                ),
                AlwaysValid(),
            ).run(request).records[0],
        ),
        pause_reason=None,
        review_independence=ReviewIndependence.NOT_REVIEWED,
    )
    return request, result


def test_writer_atomically_appends_sanitized_complete_calls(tmp_path: Path) -> None:
    request, result = routed_call()

    path = ModelProvenanceWriter().append(tmp_path, request, result)
    payload = json.loads(path.read_text(encoding="utf-8").splitlines()[0])

    assert path == tmp_path / "audit" / "model-calls.jsonl"
    assert payload["request"]["request_id"] == "route-plan-1"
    assert payload["request"]["evidence_refs"] == [
        "artifact://brief/v1",
        "manual://lammps/fix-box-relax",
    ]
    assert payload["calls"][0]["model_id"] == "strong"
    assert len(payload["prompt_sha256"]) == 64
    assert len(payload["content_sha256"]) == 64
    serialized = json.dumps(payload)
    assert "private source body" not in serialized
    assert "secret-token" not in serialized
    assert "Authorization" not in serialized


def test_writer_is_idempotent_and_rejects_request_id_conflict(tmp_path: Path) -> None:
    request, result = routed_call()
    writer = ModelProvenanceWriter()

    writer.append(tmp_path, request, result)
    writer.append(tmp_path, request, result)
    path = tmp_path / "audit" / "model-calls.jsonl"
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1

    conflicting = result.model_copy(update={"primary_output": "different result"})
    with pytest.raises(ProvenanceConflictError):
        writer.append(tmp_path, request, conflicting)


def test_codex_summary_exposes_models_roles_routes_and_review_only() -> None:
    _, result = routed_call()

    summary = summarize_model_sources(result)

    assert summary == {
        "review_independence": "not_reviewed",
        "calls": [
            {
                "model_id": "strong",
                "reported_model_id": None,
                "role": "planning",
                "route_reason": "HIGH_RISK_TASK",
                "review_mode": False,
            }
        ],
    }

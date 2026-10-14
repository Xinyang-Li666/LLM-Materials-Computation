from collections import deque

import pytest
from scientific_reasoning.models import PermissionLevel
from scientific_reasoning.routing import (
    LLMOutput,
    ModelInvocation,
    ModelProfile,
    ModelRouter,
    ModelTier,
    ModelUnavailableError,
    OutputValidation,
    ReviewIndependence,
    RoleConfig,
    RoutingRequest,
    RoutingStatus,
    ScientificTask,
)


class FakeClient:
    def __init__(self, outputs: dict[str, list[LLMOutput]], unavailable: set[str] | None = None):
        self.outputs = {key: deque(value) for key, value in outputs.items()}
        self.unavailable = unavailable or set()
        self.invocations: list[ModelInvocation] = []

    def complete(self, invocation: ModelInvocation) -> LLMOutput:
        self.invocations.append(invocation)
        if invocation.model_id in self.unavailable:
            raise ModelUnavailableError(invocation.model_id)
        return self.outputs[invocation.model_id].popleft()


class ContentValidator:
    def validate(self, task: ScientificTask, output: LLMOutput) -> OutputValidation:
        if output.content.startswith("VALID:"):
            return OutputValidation(valid=True, failure_codes=())
        return OutputValidation(valid=False, failure_codes=("SCHEMA_INVALID",))


def profiles() -> tuple[ModelProfile, ...]:
    return (
        ModelProfile(model_id="cheap", tier=ModelTier.LOW_COST, available=True),
        ModelProfile(model_id="strong", tier=ModelTier.STRONG, available=True),
        ModelProfile(model_id="reviewer", tier=ModelTier.STRONG, available=True),
    )


def config() -> RoleConfig:
    return RoleConfig(
        role="analysis",
        low_cost_model="cheap",
        strong_model="strong",
        reviewer_model="reviewer",
    )


def request(
    task: ScientificTask,
    *,
    independent_review: bool = False,
    review: bool = False,
    signals: tuple[str, ...] = (),
) -> RoutingRequest:
    return RoutingRequest(
        request_id=f"route-{task.value}",
        task=task,
        role="analysis",
        prompt="Assess the supplied material evidence.",
        contract_ref="contract://hfc/v1",
        evidence_refs=("artifact://analysis/elastic.json",),
        permission_level=PermissionLevel.L1,
        escalation_signals=signals,
        require_review=review,
        require_independent_review=independent_review,
    )


def output(content: str) -> LLMOutput:
    return LLMOutput(
        content=content,
        model_version="2026-09",
        input_tokens=100,
        output_tokens=40,
        cost_usd=0.01,
    )


def test_explicit_and_formatting_tasks_route_to_low_cost_model() -> None:
    for task in (ScientificTask.EXTRACTION, ScientificTask.FORMATTING):
        client = FakeClient({"cheap": [output("VALID: done")]})

        result = ModelRouter(profiles(), config(), client, ContentValidator()).run(request(task))

        assert result.status is RoutingStatus.COMPLETED
        assert client.invocations[0].model_id == "cheap"
        assert result.records[0].route_reason == "ROUTINE_TASK"


def test_planning_anomaly_and_publication_tasks_route_to_strong_model() -> None:
    for task in (
        ScientificTask.PLANNING,
        ScientificTask.ANOMALY_EXPLANATION,
    ):
        client = FakeClient({"strong": [output("VALID: reviewed")]})

        result = ModelRouter(profiles(), config(), client, ContentValidator()).run(request(task))

        assert result.status is RoutingStatus.COMPLETED
        assert client.invocations[0].model_id == "strong"
        assert result.records[0].route_reason == "HIGH_RISK_TASK"


def test_publication_conclusion_automatically_receives_independent_review() -> None:
    client = FakeClient(
        {
            "strong": [output("VALID: publication conclusion")],
            "reviewer": [output("VALID: independently checked")],
        }
    )

    result = ModelRouter(profiles(), config(), client, ContentValidator()).run(
        request(ScientificTask.PUBLICATION_CONCLUSION)
    )

    assert result.status is RoutingStatus.COMPLETED
    assert [item.model_id for item in client.invocations] == ["strong", "reviewer"]
    assert result.records[-1].route_reason == "INDEPENDENT_REVIEW"


def test_low_cost_model_gets_one_correction_then_escalates_with_reason() -> None:
    client = FakeClient(
        {
            "cheap": [output("bad one"), output("bad two")],
            "strong": [output("VALID: corrected by strong model")],
        }
    )

    result = ModelRouter(profiles(), config(), client, ContentValidator()).run(
        request(ScientificTask.EXTRACTION)
    )

    assert [item.model_id for item in client.invocations] == ["cheap", "cheap", "strong"]
    assert [item.correction_number for item in client.invocations] == [0, 1, 0]
    assert result.records[-1].route_reason == "LOW_COST_VALIDATION_FAILED"
    assert result.records[-1].escalation_reason == "SCHEMA_INVALID"


def test_conflict_signal_routes_directly_to_strong_model() -> None:
    client = FakeClient(
        {
            "strong": [output("VALID: conflict assessed")],
            "reviewer": [output("VALID: conflict independently assessed")],
        }
    )

    result = ModelRouter(profiles(), config(), client, ContentValidator()).run(
        request(ScientificTask.EXTRACTION, signals=("EVIDENCE_CONFLICT",))
    )

    assert [item.model_id for item in client.invocations] == ["strong", "reviewer"]
    assert result.records[0].route_reason == "DIRECT_ESCALATION"
    assert result.records[0].escalation_reason == "EVIDENCE_CONFLICT"


def test_independent_reviewer_reads_original_sources_not_primary_conclusion() -> None:
    client = FakeClient(
        {
            "strong": [output("VALID: PRIMARY_SECRET_CONCLUSION")],
            "reviewer": [output("VALID: independent assessment")],
        }
    )

    result = ModelRouter(profiles(), config(), client, ContentValidator()).run(
        request(ScientificTask.PUBLICATION_CONCLUSION, independent_review=True)
    )

    assert result.review_output == "VALID: independent assessment"
    review_call = client.invocations[1]
    assert review_call.review_mode is True
    assert review_call.contract_ref == "contract://hfc/v1"
    assert review_call.evidence_refs == ("artifact://analysis/elastic.json",)
    assert "PRIMARY_SECRET_CONCLUSION" not in review_call.prompt


def test_model_switch_never_expands_permission_level() -> None:
    client = FakeClient(
        {
            "cheap": [output("invalid"), output("still invalid")],
            "strong": [output("VALID: safe")],
        }
    )

    result = ModelRouter(profiles(), config(), client, ContentValidator()).run(
        request(ScientificTask.FORMATTING)
    )

    assert result.permission_level is PermissionLevel.L1
    assert {item.permission_level for item in client.invocations} == {PermissionLevel.L1}


def test_unavailable_strong_model_pauses_high_risk_task_without_fallback() -> None:
    client = FakeClient({}, unavailable={"strong"})

    result = ModelRouter(profiles(), config(), client, ContentValidator()).run(
        request(ScientificTask.ANOMALY_EXPLANATION)
    )

    assert result.status is RoutingStatus.PAUSED
    assert result.pause_reason == "STRONG_MODEL_UNAVAILABLE"
    assert [item.model_id for item in client.invocations] == ["strong"]


def test_all_logical_roles_can_share_one_strong_model() -> None:
    shared = RoleConfig(
        role="analysis",
        low_cost_model="strong",
        strong_model="strong",
        reviewer_model="strong",
    )
    client = FakeClient({"strong": [output("VALID: routine result")]})

    result = ModelRouter(profiles(), shared, client, ContentValidator()).run(
        request(ScientificTask.FORMATTING)
    )

    assert result.status is RoutingStatus.COMPLETED
    assert [item.model_id for item in client.invocations] == ["strong"]


def test_requested_same_model_review_is_marked_non_independent() -> None:
    shared = RoleConfig(
        role="analysis",
        low_cost_model="strong",
        strong_model="strong",
        reviewer_model="strong",
    )
    client = FakeClient(
        {"strong": [output("VALID: primary"), output("VALID: same model review")]}
    )

    result = ModelRouter(profiles(), shared, client, ContentValidator()).run(
        request(ScientificTask.PLANNING, review=True)
    )

    assert result.status is RoutingStatus.COMPLETED
    assert result.review_output == "VALID: same model review"
    assert result.review_independence is ReviewIndependence.SAME_MODEL
    assert result.records[-1].route_reason == "SAME_MODEL_REVIEW"


@pytest.mark.parametrize(
    "routing_request",
    [
        request(ScientificTask.PLANNING, independent_review=True),
        request(ScientificTask.PUBLICATION_CONCLUSION),
    ],
)
def test_required_independent_review_pauses_when_models_are_shared(
    routing_request: RoutingRequest,
) -> None:
    shared = RoleConfig(
        role="analysis",
        low_cost_model="strong",
        strong_model="strong",
        reviewer_model="strong",
    )
    client = FakeClient({"strong": [output("VALID: primary")]})

    result = ModelRouter(profiles(), shared, client, ContentValidator()).run(routing_request)

    assert result.status is RoutingStatus.PAUSED
    assert result.pause_reason == "INDEPENDENT_REVIEW_MODEL_REQUIRED"
    assert result.review_independence is ReviewIndependence.NOT_REVIEWED
    assert [item.model_id for item in client.invocations] == ["strong"]


def test_role_configuration_rejects_model_tier_mismatch() -> None:
    wrong_profiles = (
        ModelProfile(model_id="cheap", tier=ModelTier.STRONG, available=True),
        ModelProfile(model_id="strong", tier=ModelTier.LOW_COST, available=True),
        ModelProfile(model_id="reviewer", tier=ModelTier.STRONG, available=True),
    )

    with pytest.raises(ValueError, match="tier"):
        ModelRouter(wrong_profiles, config(), FakeClient({}), ContentValidator())


def test_low_cost_role_can_reuse_the_strong_model() -> None:
    shared = RoleConfig(
        role="analysis",
        low_cost_model="strong",
        strong_model="strong",
        reviewer_model="reviewer",
    )
    client = FakeClient({"strong": [output("VALID: formatted")]})

    result = ModelRouter(profiles(), shared, client, ContentValidator()).run(
        request(ScientificTask.FORMATTING)
    )

    assert result.status is RoutingStatus.COMPLETED
    assert client.invocations[0].model_id == "strong"

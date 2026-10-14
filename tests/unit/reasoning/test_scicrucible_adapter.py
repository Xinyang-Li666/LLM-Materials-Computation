from datetime import UTC, datetime

from scientific_reasoning.adapter import (
    SciCrucibleAdapter,
    SciCrucibleHealthPayload,
    SciCrucibleHit,
    SciCrucibleReasoningPayload,
    SciCrucibleSearchPayload,
    SciCrucibleStatement,
    SciCrucibleToolError,
)
from scientific_reasoning.models import (
    KnowledgeScope,
    PermissionLevel,
    PublicationScope,
    ReasoningBudget,
    ReasoningRequest,
    SourceType,
)
from scientific_reasoning.port import KnowledgeHealthStatus, ScientificReasoningPort

NOW = datetime(2026, 9, 16, tzinfo=UTC)


class FakeBackend:
    def __init__(
        self,
        *,
        search_payload: SciCrucibleSearchPayload,
        reasoning_payload: SciCrucibleReasoningPayload | None = None,
        health_payload: SciCrucibleHealthPayload | None = None,
    ) -> None:
        self.search_payload = search_payload
        self.reasoning_payload = reasoning_payload or SciCrucibleReasoningPayload()
        self.health_payload = health_payload or SciCrucibleHealthPayload(
            metrics={"broken_links": 0, "indexed_pages": 2}, errors=()
        )
        self.reason_calls = 0

    def search(
        self, query: str, topic_paths: tuple[str, ...], limit: int
    ) -> SciCrucibleSearchPayload:
        return self.search_payload

    def reason(
        self, question: str, evidence_ids: tuple[str, ...]
    ) -> SciCrucibleReasoningPayload:
        self.reason_calls += 1
        return self.reasoning_payload

    def health(self, topic_paths: tuple[str, ...]) -> SciCrucibleHealthPayload:
        return self.health_payload


def scope() -> KnowledgeScope:
    return KnowledgeScope(
        project_id="study-hfc-elastic",
        topic_paths=("ultra-high-temperature-ceramics",),
        allowed_source_types=(
            SourceType.KNOWLEDGE_CONCEPT,
            SourceType.KNOWLEDGE_METHOD,
            SourceType.KNOWLEDGE_LITERATURE,
        ),
        allow_external_llm=False,
        allow_full_text_external=False,
        publication_scope=PublicationScope.PRIVATE_RESEARCH,
    )


def request() -> ReasoningRequest:
    return ReasoningRequest(
        request_id="reason-elastic-001",
        research_contract_ref="contract://study-hfc-elastic/v1",
        analysis_refs=("analysis://elastic-001",),
        question="What explains the elastic anisotropy?",
        knowledge_scope=scope(),
        permission_level=PermissionLevel.L1,
        budget=ReasoningBudget(max_search_hits=10, max_tool_calls=3, max_model_tokens=8000),
    )


def hit(page_id: str, page_kind: str) -> SciCrucibleHit:
    return SciCrucibleHit(
        page_id=page_id,
        page_kind=page_kind,
        title=f"Knowledge page {page_id}",
        locator=f"knowledge://scicrucible/{page_id}",
        content_hash=("a" if page_id == "elastic-concept" else "b") * 64,
        excerpt_ref=f"knowledge://scicrucible/{page_id}#approved-excerpt",
        retrieved_at=NOW,
    )


def test_adapter_satisfies_port_and_maps_concept_and_method_pages() -> None:
    backend = FakeBackend(
        search_payload=SciCrucibleSearchPayload(
            hits=(hit("elastic-concept", "concept"), hit("elastic-method", "method")),
            errors=(),
        )
    )
    adapter = SciCrucibleAdapter(backend)

    assert isinstance(adapter, ScientificReasoningPort)
    evidence = adapter.search("elasticity", scope())

    assert tuple(item.source_type for item in evidence) == (
        SourceType.KNOWLEDGE_CONCEPT,
        SourceType.KNOWLEDGE_METHOD,
    )
    assert all(item.project_id == scope().project_id for item in evidence)
    assert all(item.allow_external_processing is False for item in evidence)


def test_reasoning_uses_only_hits_allowed_by_knowledge_scope() -> None:
    restricted_scope = scope().model_copy(
        update={"allowed_source_types": (SourceType.KNOWLEDGE_METHOD,)}
    )
    restricted_request = request().model_copy(update={"knowledge_scope": restricted_scope})
    backend = FakeBackend(
        search_payload=SciCrucibleSearchPayload(
            hits=(hit("elastic-concept", "concept"), hit("elastic-method", "method")),
            errors=(),
        ),
        reasoning_payload=SciCrucibleReasoningPayload(
            observations=(
                SciCrucibleStatement(
                    statement="The approved method defines the strain window.",
                    evidence_ids=("elastic-method",),
                ),
            )
        ),
    )

    result = SciCrucibleAdapter(backend).reason(restricted_request)

    assert tuple(item.evidence_id for item in result.evidence_refs) == (
        "scicrucible:elastic-method",
    )
    assert result.observations[0].evidence_ids == ("scicrucible:elastic-method",)


def test_reasoning_categories_remain_distinct_and_evidence_bound() -> None:
    backend = FakeBackend(
        search_payload=SciCrucibleSearchPayload(
            hits=(hit("elastic-concept", "concept"), hit("elastic-method", "method")),
            errors=(),
        ),
        reasoning_payload=SciCrucibleReasoningPayload(
            observations=(
                SciCrucibleStatement(
                    statement="The knowledge base reports direction-dependent stiffness.",
                    evidence_ids=("elastic-concept",),
                ),
            ),
            supported_interpretations=(
                SciCrucibleStatement(
                    statement="Bond-direction effects can support the observed anisotropy.",
                    evidence_ids=("elastic-concept", "elastic-method"),
                ),
            ),
            hypotheses=(
                SciCrucibleStatement(
                    statement="Surface termination may amplify the anisotropy.",
                    evidence_ids=("elastic-concept",),
                ),
            ),
            conflicts=(
                SciCrucibleStatement(
                    statement="The concept and method pages use different strain windows.",
                    evidence_ids=("elastic-concept", "elastic-method"),
                ),
            ),
            knowledge_gaps=("No temperature-dependent reference is available.",),
            errors=(),
        ),
    )

    result = SciCrucibleAdapter(backend).reason(request())

    assert len(result.observations) == 1
    assert len(result.supported_interpretations) == 1
    assert len(result.hypotheses) == 1
    assert len(result.conflicts) == 1
    assert len(result.knowledge_gaps) == 1
    assert not result.tool_errors
    evidence_ids = {item.evidence_id for item in result.evidence_refs}
    for statement in (
        *result.observations,
        *result.supported_interpretations,
        *result.hypotheses,
        *result.conflicts,
    ):
        assert set(statement.evidence_ids) <= evidence_ids


def test_empty_search_returns_gap_without_calling_reasoner_or_inventing_citations() -> None:
    backend = FakeBackend(search_payload=SciCrucibleSearchPayload(hits=(), errors=()))

    result = SciCrucibleAdapter(backend).reason(request())

    assert backend.reason_calls == 0
    assert result.evidence_refs == ()
    assert result.observations == ()
    assert result.supported_interpretations == ()
    assert result.hypotheses == ()
    assert result.conflicts == ()
    assert len(result.knowledge_gaps) == 1
    assert result.knowledge_gaps[0].code == "NO_KNOWLEDGE_FOUND"


def test_tool_errors_and_unbound_references_are_explicit_not_evidence() -> None:
    search_error = SciCrucibleToolError(
        operation="search", code="INDEX_UNAVAILABLE", message="index is missing", retryable=True
    )
    failed_backend = FakeBackend(
        search_payload=SciCrucibleSearchPayload(hits=(), errors=(search_error,))
    )
    failed = SciCrucibleAdapter(failed_backend).reason(request())

    assert failed.tool_errors[0].code == "INDEX_UNAVAILABLE"
    assert failed.knowledge_gaps[0].code == "KNOWLEDGE_TOOL_UNAVAILABLE"

    unbound_backend = FakeBackend(
        search_payload=SciCrucibleSearchPayload(
            hits=(hit("elastic-concept", "concept"),), errors=()
        ),
        reasoning_payload=SciCrucibleReasoningPayload(
            observations=(
                SciCrucibleStatement(
                    statement="This must be rejected.", evidence_ids=("missing-page",)
                ),
            )
        ),
    )
    unbound = SciCrucibleAdapter(unbound_backend).reason(request())

    assert unbound.observations == ()
    assert unbound.tool_errors[0].code == "UNBOUND_EVIDENCE_REFERENCE"


def test_health_check_preserves_metrics_and_degraded_tool_state() -> None:
    backend = FakeBackend(
        search_payload=SciCrucibleSearchPayload(hits=(), errors=()),
        health_payload=SciCrucibleHealthPayload(
            metrics={"broken_links": 3, "indexed_pages": 40},
            errors=(
                SciCrucibleToolError(
                    operation="health",
                    code="STALE_INDEX",
                    message="index is older than the configured threshold",
                    retryable=True,
                ),
            ),
        ),
    )

    health = SciCrucibleAdapter(backend).health(scope())

    assert health.status is KnowledgeHealthStatus.DEGRADED
    assert health.metrics["broken_links"] == 3
    assert health.tool_errors[0].code == "STALE_INDEX"

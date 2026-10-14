from __future__ import annotations

from pathlib import Path

from scientific_reasoning.knowledge.backend import LocalKnowledgeBackend, ScientificKnowledgeBase
from scientific_reasoning.models import (
    KnowledgeScope,
    PermissionLevel,
    PublicationScope,
    ReasoningBudget,
    ReasoningRequest,
    SourceType,
)


def scope(topic_paths: tuple[str, ...] = ("超高温陶瓷",)) -> KnowledgeScope:
    return KnowledgeScope(
        project_id="project-1",
        topic_paths=topic_paths,
        allowed_source_types=(
            SourceType.KNOWLEDGE_CONCEPT,
            SourceType.KNOWLEDGE_METHOD,
            SourceType.KNOWLEDGE_LITERATURE,
        ),
        allow_external_llm=False,
        allow_full_text_external=False,
        publication_scope=PublicationScope.PRIVATE_RESEARCH,
    )


def request(question: str, requested_scope: KnowledgeScope) -> ReasoningRequest:
    return ReasoningRequest(
        request_id="reason-1",
        research_contract_ref="contract://research/v1",
        analysis_refs=("artifact://analysis/1",),
        question=question,
        knowledge_scope=requested_scope,
        permission_level=PermissionLevel.L1,
        budget=ReasoningBudget(max_search_hits=5, max_tool_calls=2, max_model_tokens=1000),
    )


def test_external_wiki_is_read_without_copy_and_falls_back_when_index_missing(
    tmp_path: Path,
) -> None:
    wiki = tmp_path / "wiki"
    page = wiki / "超高温陶瓷" / "literature" / "Dai2025-TMC通用深度势.md"
    page.parent.mkdir(parents=True)
    page.write_text(
        "# Dai2025 TMC 通用深度势\n覆盖 Hf C N O 元素并预测熔点。",
        encoding="utf-8",
    )
    before = page.read_bytes()

    hits = LocalKnowledgeBackend((wiki,)).search("Dai2025 HfCN 熔点", scope(), limit=5)

    assert hits
    assert hits[0].title == "Dai2025 TMC 通用深度势"
    assert hits[0].locator.startswith("knowledge://")
    assert len(hits[0].content_hash) == 64
    assert page.read_bytes() == before
    assert not (wiki / "index.md").exists()


def test_no_result_returns_gap_without_fabricated_citations(tmp_path: Path) -> None:
    knowledge = ScientificKnowledgeBase(LocalKnowledgeBackend((tmp_path,)))

    result = knowledge.reason(request("unknown phenomenon", scope(("unknown",))))

    assert result.evidence_refs == ()
    assert result.observations == ()
    assert result.knowledge_gaps[0].code == "NO_KNOWLEDGE_FOUND"


def test_every_reasoning_statement_is_bound_to_retrieved_evidence(tmp_path: Path) -> None:
    page = tmp_path / "methods" / "npt.md"
    page.parent.mkdir()
    page.write_text("# NPT equilibration\nTdamp controls thermostat damping.", encoding="utf-8")
    knowledge = ScientificKnowledgeBase(LocalKnowledgeBackend((tmp_path,)))

    result = knowledge.reason(request("NPT Tdamp", scope(("methods",))))

    known = {item.evidence_id for item in result.evidence_refs}
    statements = (
        *result.observations,
        *result.supported_interpretations,
        *result.hypotheses,
        *result.conflicts,
    )
    assert statements
    assert all(set(item.evidence_ids) <= known for item in statements)


def test_mixed_markdown_and_legacy_json_are_indexed_and_mirrors_deduplicate(
    tmp_path: Path,
) -> None:
    root = tmp_path / "knowledge"
    old = root / "wiki" / "concepts" / "npt.markdown"
    old.parent.mkdir(parents=True)
    old.write_text("# NPT damping\nTdamp controls thermostat damping.", encoding="utf-8")
    current = root / "pages" / "doc-npt" / "current.md"
    revision = root / "revisions" / "doc-npt" / "v1.md"
    current.parent.mkdir(parents=True)
    revision.parent.mkdir(parents=True)
    mirrored = "# Elastic workflow\nSmall strain stress fitting."
    current.write_text(mirrored, encoding="utf-8")
    revision.write_text(mirrored, encoding="utf-8")
    legacy = root / "pages" / "legacy.json"
    legacy.write_text(
        '{"title":"Legacy diffusion","summary":"MSD gives diffusion coefficient."}',
        encoding="utf-8",
    )
    backend = LocalKnowledgeBackend((root,), index_path=tmp_path / "index.sqlite3")

    elastic = backend.search(
        "elastic strain stress",
        scope(topic_paths=(".",)),
        limit=10,
        max_characters=500,
    )
    diffusion = backend.search(
        "diffusion MSD",
        scope(topic_paths=(".",)),
        limit=10,
        max_characters=500,
    )

    assert len(elastic) == 1
    assert diffusion and diffusion[0].title == "Legacy diffusion"
    assert backend.last_trace is not None
    assert backend.last_trace.selected_characters <= 500
    assert (tmp_path / "index.sqlite3").is_file()


def test_source_type_filter_applies_before_limit(tmp_path: Path) -> None:
    method = tmp_path / "methods" / "high.md"
    concept = tmp_path / "concepts" / "allowed.md"
    method.parent.mkdir()
    concept.parent.mkdir()
    method.write_text("# NPT NPT NPT\nTdamp", encoding="utf-8")
    concept.write_text("# NPT concept\nTdamp meaning", encoding="utf-8")
    concept_only = scope(topic_paths=(".",)).model_copy(
        update={"allowed_source_types": (SourceType.KNOWLEDGE_CONCEPT,)}
    )

    hits = LocalKnowledgeBackend(
        (tmp_path,), index_path=tmp_path / "index.sqlite3"
    ).search("NPT Tdamp", concept_only, limit=1)

    assert len(hits) == 1
    assert hits[0].source_type is SourceType.KNOWLEDGE_CONCEPT

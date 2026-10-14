from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from scientific_reasoning.knowledge.extractors import NoteExtraction
from scientific_reasoning.knowledge.ingest import (
    IngestCoordinator,
    IngestRequest,
    KnowledgePreparationCoordinator,
    PrepareRequest,
)
from scientific_reasoning.knowledge.models import (
    EvidenceGrade,
    IngestState,
    KnowledgeSource,
    KnowledgeSourceKind,
)
from scientific_reasoning.knowledge.store import KnowledgeStore
from scientific_reasoning.models import AccessScope, PermissionLevel

FIXTURES = Path(__file__).parents[2] / "fixtures" / "knowledge"


class RecordingExtractor:
    def __init__(self, *, fail: bool = False) -> None:
        self.excerpts: list[tuple[str, ...]] = []
        self.fail = fail

    def extract(self, **kwargs):  # type: ignore[no-untyped-def]
        if self.fail:
            raise ValueError("schema invalid")
        selected = tuple(kwargs["selected_excerpts"])
        self.excerpts.append(selected)
        return NoteExtraction(summary="validated draft", evidence_locations=("chunk-1",))


class CountingParsers:
    def __init__(self) -> None:
        from scientific_reasoning.knowledge.parsers import DocumentParserRegistry

        self._delegate = DocumentParserRegistry()
        self.calls = 0

    def parse(self, path: Path):  # type: ignore[no-untyped-def]
        self.calls += 1
        return self._delegate.parse(path)


def source_for(path: Path, kind: KnowledgeSourceKind) -> KnowledgeSource:
    content_hash = sha256(path.read_bytes()).hexdigest()
    values: dict[str, object] = {
        "source_id": f"source-{kind.value}",
        "logical_source_id": f"logical-{kind.value}",
        "kind": kind,
        "title": path.stem,
        "content_hash": content_hash,
        "evidence_grade": EvidenceGrade.B,
        "access_scope": AccessScope.LOCAL_PRIVATE,
        "allow_external_processing": False,
    }
    if kind is KnowledgeSourceKind.SOFTWARE_MANUAL:
        values.update(software="LAMMPS", software_version="10Sep2025")
    if kind is KnowledgeSourceKind.WEB_EVIDENCE:
        values.update(
            url="https://docs.example.test/lammps",
            accessed_at=datetime(2026, 9, 18, tzinfo=UTC),
        )
    return KnowledgeSource.model_validate(values)


def request_for(path: Path, kind: KnowledgeSourceKind) -> IngestRequest:
    return IngestRequest(
        request_id=f"ingest-{kind.value}",
        source=source_for(path, kind),
        path=path,
        query="NPT Tdamp",
        topic_paths=(),
        top_k=4,
        max_chunks=4,
        max_characters=800,
        permission_level=PermissionLevel.L0,
    )


@pytest.mark.parametrize(
    ("kind", "fixture"),
    [
        (KnowledgeSourceKind.RESEARCH_PAPER, "sample.pdf"),
        (KnowledgeSourceKind.SOFTWARE_MANUAL, "sample-manual.md"),
        (KnowledgeSourceKind.BOOK_CHAPTER, "sample-book.html"),
        (KnowledgeSourceKind.USER_NOTE, "sample-manual.md"),
        (KnowledgeSourceKind.WEB_EVIDENCE, "sample-manual.md"),
        (KnowledgeSourceKind.SIMULATION_ARTIFACT, "sample-manual.md"),
    ],
)
def test_source_types_complete_all_ingest_stages(
    tmp_path: Path,
    kind: KnowledgeSourceKind,
    fixture: str,
) -> None:
    extractor = RecordingExtractor()
    result = IngestCoordinator(KnowledgeStore(tmp_path / "knowledge"), extractor).ingest(
        request_for(FIXTURES / fixture, kind)
    )

    assert result.state is IngestState.COMMITTED
    assert result.state_history == (
        IngestState.PARSED,
        IngestState.INDEXED,
        IngestState.EXTRACTED,
        IngestState.VALIDATED,
        IngestState.COMMITTED,
    )
    assert result.ingest_id is not None
    assert extractor.excerpts
    current_pages = list((tmp_path / "knowledge" / "pages").rglob("current.md"))
    assert current_pages
    rendered = current_pages[0].read_text(encoding="utf-8")
    assert "validated draft" in rendered
    assert "document_id:" in rendered
    assert "source_id:" in rendered


def test_only_retrieved_chunks_are_sent_and_trace_records_budgets(tmp_path: Path) -> None:
    path = tmp_path / "manual.md"
    path.write_text(
        "# Unrelated\n" + "unrelated material " * 100 + "\n# NPT\nTdamp guidance",
        encoding="utf-8",
    )
    extractor = RecordingExtractor()

    result = IngestCoordinator(KnowledgeStore(tmp_path / "knowledge"), extractor).ingest(
        request_for(path, KnowledgeSourceKind.USER_NOTE)
    )

    assert result.retrieval_trace is not None
    assert result.retrieval_trace.candidate_count > result.retrieval_trace.selected_count
    assert sum(len(value) for value in extractor.excerpts[0]) <= 800
    assert any("Tdamp" in value or "NPT" in value for value in extractor.excerpts[0])


def test_schema_failure_does_not_update_manifest(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    coordinator = IngestCoordinator(KnowledgeStore(root), RecordingExtractor(fail=True))

    result = coordinator.ingest(
        request_for(FIXTURES / "sample-manual.md", KnowledgeSourceKind.USER_NOTE)
    )

    assert result.state is IngestState.FAILED
    assert result.failure_code == "EXTRACTION_VALIDATION_FAILED"
    assert not (root / "manifest.json").exists()


def test_duplicate_success_is_idempotent_without_second_model_call(tmp_path: Path) -> None:
    extractor = RecordingExtractor()
    coordinator = IngestCoordinator(KnowledgeStore(tmp_path / "knowledge"), extractor)
    request = request_for(FIXTURES / "sample-manual.md", KnowledgeSourceKind.USER_NOTE)

    first = coordinator.ingest(request)
    second = coordinator.ingest(request)

    assert second.ingest_id == first.ingest_id
    assert second.duplicate is True
    assert len(extractor.excerpts) == 1


def test_index_only_prepare_feeds_later_on_demand_extraction(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    path = FIXTURES / "sample.pdf"
    source = source_for(path, KnowledgeSourceKind.SOFTWARE_MANUAL)
    parsers = CountingParsers()
    store = KnowledgeStore(root)

    prepared = KnowledgePreparationCoordinator(
        store,
        parsers=parsers,  # type: ignore[arg-type]
    ).prepare(
        PrepareRequest(request_id="prepare-sample", source=source, path=path)
    )
    extractor = RecordingExtractor()
    extracted = IngestCoordinator(
        store,
        extractor,
        parsers=parsers,  # type: ignore[arg-type]
    ).ingest(request_for(path, KnowledgeSourceKind.SOFTWARE_MANUAL))

    assert prepared.state is IngestState.INDEXED
    assert extracted.state is IngestState.COMMITTED
    assert parsers.calls == 1
    assert len(extractor.excerpts) == 1
    assert sum(len(value) for value in extractor.excerpts[0]) <= 800
    assert any("NPT" in value or "Tdamp" in value for value in extractor.excerpts[0])
    assert len(list((root / "pages").rglob("current.md"))) == 1
    assert len(list((root / "extractions").glob("*.json"))) == 1

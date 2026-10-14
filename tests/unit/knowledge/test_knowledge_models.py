from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from scientific_reasoning.knowledge.models import (
    EvidenceGrade,
    IngestRecord,
    IngestState,
    KnowledgeChunk,
    KnowledgeSource,
    KnowledgeSourceKind,
)
from scientific_reasoning.models import AccessScope

NOW = datetime(2026, 9, 17, tzinfo=UTC)
HASH = "a" * 64


@pytest.mark.parametrize("kind", list(KnowledgeSourceKind))
@pytest.mark.parametrize("grade", list(EvidenceGrade))
def test_all_source_kinds_and_evidence_grades_are_supported(
    kind: KnowledgeSourceKind,
    grade: EvidenceGrade,
) -> None:
    kwargs: dict[str, object] = {}
    if kind is KnowledgeSourceKind.WEB_EVIDENCE:
        kwargs.update(url="https://example.test/evidence", accessed_at=NOW)
    if kind is KnowledgeSourceKind.SOFTWARE_MANUAL:
        kwargs.update(software="LAMMPS", software_version="unknown")

    source = KnowledgeSource(
        source_id=f"source-{kind.value}",
        logical_source_id="logical-1",
        kind=kind,
        title="Source title",
        content_hash=HASH,
        evidence_grade=grade,
        access_scope=AccessScope.LOCAL_PRIVATE,
        allow_external_processing=False,
        **kwargs,
    )

    assert source.kind is kind
    assert source.evidence_grade is grade
    assert source.allow_external_processing is False


def test_web_and_manual_sources_require_traceable_metadata() -> None:
    common = {
        "source_id": "source-1",
        "logical_source_id": "logical-1",
        "title": "Title",
        "content_hash": HASH,
        "evidence_grade": EvidenceGrade.B,
        "access_scope": AccessScope.PUBLIC,
        "allow_external_processing": True,
    }

    with pytest.raises(ValidationError, match="URL and access time"):
        KnowledgeSource(kind=KnowledgeSourceKind.WEB_EVIDENCE, **common)
    with pytest.raises(ValidationError, match="software and version"):
        KnowledgeSource(kind=KnowledgeSourceKind.SOFTWARE_MANUAL, **common)


def test_chunk_requires_location_hash_range_and_bidirectional_links() -> None:
    chunk = KnowledgeChunk(
        chunk_id="chunk-1",
        source_id="source-1",
        page_number=12,
        section_path=("NPT", "Damping"),
        text="Tdamp controls temperature damping.",
        text_hash="c" * 64,
        character_start=100,
        character_end=135,
        backlinks=("chunk-0",),
        forward_links=("chunk-2",),
    )

    assert chunk.page_number == 12
    assert chunk.backlinks == ("chunk-0",)
    with pytest.raises(ValidationError, match="page or section"):
        KnowledgeChunk(
            chunk_id="chunk-2",
            source_id="source-1",
            text="No location",
            text_hash="d" * 64,
            character_start=0,
            character_end=11,
        )


def test_ingest_state_follows_success_path_only() -> None:
    record = IngestRecord(
        ingest_id="ingest-1",
        source_id="source-1",
        state=IngestState.COMMITTED,
        state_history=(
            IngestState.PARSED,
            IngestState.INDEXED,
            IngestState.EXTRACTED,
            IngestState.VALIDATED,
            IngestState.COMMITTED,
        ),
    )
    assert record.state is IngestState.COMMITTED

    for branch in (IngestState.FAILED, IngestState.OCR_REQUIRED):
        with pytest.raises(ValidationError, match="invalid ingest state transition"):
            IngestRecord(
                ingest_id=f"ingest-{branch.value}",
                source_id="source-1",
                state=IngestState.COMMITTED,
                state_history=(IngestState.PARSED, branch, IngestState.COMMITTED),
            )

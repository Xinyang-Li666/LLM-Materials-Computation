from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from scientific_reasoning.knowledge.extractors import NoteExtraction
from scientific_reasoning.knowledge.ingest import IngestCoordinator, IngestRequest
from scientific_reasoning.knowledge.models import (
    EvidenceGrade,
    KnowledgeSource,
    KnowledgeSourceKind,
)
from scientific_reasoning.knowledge.store import KnowledgeStore
from scientific_reasoning.models import AccessScope, PermissionLevel


class TopicExtractor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def extract(self, **kwargs):  # type: ignore[no-untyped-def]
        excerpts = tuple(kwargs["selected_excerpts"])
        self.calls.append(excerpts)
        return NoteExtraction(
            summary=" | ".join(excerpts),
            evidence_locations=tuple(kwargs["evidence_refs"]),
        )


def request(path: Path, request_id: str, query: str) -> IngestRequest:
    digest = sha256(path.read_bytes()).hexdigest()
    return IngestRequest(
        request_id=request_id,
        source=KnowledgeSource(
            source_id="manual-source",
            logical_source_id="manual-lammps",
            kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
            title="LAMMPS manual",
            content_hash=digest,
            evidence_grade=EvidenceGrade.A,
            access_scope=AccessScope.LOCAL_PRIVATE,
            allow_external_processing=False,
            software="LAMMPS",
            software_version="10Sep2025",
        ),
        path=path,
        query=query,
        top_k=2,
        max_chunks=2,
        max_characters=500,
        permission_level=PermissionLevel.L0,
    )


def test_same_manual_supports_distinct_incremental_extractions(tmp_path: Path) -> None:
    manual = tmp_path / "manual.md"
    manual.write_text(
        "# NPT\nTdamp and Pdamp control equilibration.\n\n"
        "# Elastic constants\nApply small strains and fit stress response.\n",
        encoding="utf-8",
    )
    extractor = TopicExtractor()
    coordinator = IngestCoordinator(KnowledgeStore(tmp_path / "knowledge"), extractor)

    npt = coordinator.ingest(request(manual, "request-npt", "NPT Tdamp"))
    elastic = coordinator.ingest(
        request(manual, "request-elastic", "elastic strain stress")
    )
    duplicate = coordinator.ingest(request(manual, "request-npt-2", "NPT Tdamp"))

    assert npt.duplicate is False
    assert elastic.duplicate is False
    assert duplicate.duplicate is True
    assert len(extractor.calls) == 2
    assert len(list((tmp_path / "knowledge" / "extractions").glob("*.json"))) == 2
    assert len(list((tmp_path / "knowledge" / "pages").rglob("current.md"))) == 2

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest
from pypdf import PdfWriter
from scientific_reasoning.knowledge.ingest import (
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
from scientific_reasoning.models import AccessScope

FIXTURES = Path(__file__).parents[2] / "fixtures" / "knowledge"


def request_for(path: Path, *, content_hash: str | None = None) -> PrepareRequest:
    digest = content_hash
    if digest is None:
        digest = sha256(path.read_bytes()).hexdigest()
    return PrepareRequest(
        request_id=f"prepare-{path.stem}",
        source=KnowledgeSource(
            source_id=f"source-{path.stem}",
            logical_source_id=f"manual-{path.stem}",
            kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
            title=path.stem,
            content_hash=digest,
            evidence_grade=EvidenceGrade.A,
            access_scope=AccessScope.LOCAL_PRIVATE,
            allow_external_processing=False,
            software="Test software",
            software_version="1.0",
        ),
        path=path,
    )


def write_blank_pdf(path: Path) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    with path.open("wb") as stream:
        writer.write(stream)


class CountingParsers:
    def __init__(self) -> None:
        from scientific_reasoning.knowledge.parsers import DocumentParserRegistry

        self._delegate = DocumentParserRegistry()
        self.calls = 0

    def parse(self, path: Path):  # type: ignore[no-untyped-def]
        self.calls += 1
        return self._delegate.parse(path)


def test_prepare_pdf_stops_at_indexed_without_generated_pages(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    result = KnowledgePreparationCoordinator(KnowledgeStore(root)).prepare(
        request_for(FIXTURES / "sample.pdf")
    )

    assert result.state is IngestState.INDEXED
    assert result.state_history == (IngestState.PARSED, IngestState.INDEXED)
    assert result.ingest_id is not None
    assert result.chunk_count == 2
    assert (root / "chunks" / f"{result.ingest_id}.jsonl").is_file()
    assert not (root / "pages").exists()
    assert not (root / "extractions").exists()
    assert not (root / "method-cards").exists()


@pytest.mark.parametrize(
    ("name", "content", "failure_code"),
    [
        ("broken.pdf", b"%PDF-not-valid", "DAMAGED_DOCUMENT"),
        ("not-a-pdf.pdf", b"plain text", "CONTENT_TYPE_MISMATCH"),
    ],
)
def test_prepare_rejects_invalid_documents_without_manifest(
    tmp_path: Path,
    name: str,
    content: bytes,
    failure_code: str,
) -> None:
    path = tmp_path / name
    path.write_bytes(content)
    root = tmp_path / "knowledge"

    result = KnowledgePreparationCoordinator(KnowledgeStore(root)).prepare(request_for(path))

    assert result.state is IngestState.FAILED
    assert result.failure_code == failure_code
    assert not (root / "manifest.json").exists()


def test_prepare_rejects_hash_mismatch_and_unreadable_path(tmp_path: Path) -> None:
    path = tmp_path / "manual.md"
    path.write_text("# Manual\ncontent", encoding="utf-8")
    root = tmp_path / "knowledge"
    coordinator = KnowledgePreparationCoordinator(KnowledgeStore(root))

    mismatch = coordinator.prepare(request_for(path, content_hash="0" * 64))
    missing = tmp_path / "missing.pdf"
    unreadable = coordinator.prepare(request_for(missing, content_hash="0" * 64))

    assert mismatch.failure_code == "SOURCE_HASH_MISMATCH"
    assert unreadable.failure_code == "DOCUMENT_UNREADABLE"
    assert not (root / "manifest.json").exists()


def test_prepare_image_only_pdf_requires_ocr_without_manifest(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    write_blank_pdf(path)
    root = tmp_path / "knowledge"

    result = KnowledgePreparationCoordinator(KnowledgeStore(root)).prepare(request_for(path))

    assert result.state is IngestState.OCR_REQUIRED
    assert result.state_history == (IngestState.OCR_REQUIRED,)
    assert result.failure_code == "OCR_REQUIRED"
    assert not (root / "manifest.json").exists()


def test_repeated_prepare_reuses_chunks_without_reparsing(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    parsers = CountingParsers()
    coordinator = KnowledgePreparationCoordinator(
        KnowledgeStore(root),
        parsers=parsers,  # type: ignore[arg-type]
    )
    request = request_for(FIXTURES / "sample.pdf")

    first = coordinator.prepare(request)
    chunks_mtime = (root / "chunks" / f"{first.ingest_id}.jsonl").stat().st_mtime_ns
    second = coordinator.prepare(request)

    assert first.duplicate is False
    assert second.duplicate is True
    assert second.ingest_id == first.ingest_id
    assert second.chunk_count == first.chunk_count
    assert parsers.calls == 1
    assert (root / "chunks" / f"{first.ingest_id}.jsonl").stat().st_mtime_ns == chunks_mtime

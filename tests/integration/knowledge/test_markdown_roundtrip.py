from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

from scientific_reasoning.knowledge.markdown import (
    MarkdownKnowledgePage,
    load_markdown,
    render_markdown,
)
from scientific_reasoning.knowledge.models import (
    EvidenceGrade,
    KnowledgeSource,
    KnowledgeSourceKind,
)
from scientific_reasoning.knowledge.store import KnowledgeStore, KnowledgeSyncStatus
from scientific_reasoning.models import AccessScope


def _seed(root: Path) -> tuple[KnowledgeStore, Path, str]:
    body = "# Elasticity\n\nOriginal reviewed claim.\n"
    source = KnowledgeSource(
        source_id="manual-v1",
        logical_source_id="manual",
        kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
        title="Manual",
        content_hash=sha256(b"source").hexdigest(),
        evidence_grade=EvidenceGrade.A,
        access_scope=AccessScope.PUBLIC,
        allow_external_processing=True,
        software="LAMMPS",
        software_version="2025",
    )
    store = KnowledgeStore(root)
    result = store.commit(source, (), pages={"elastic.md": body}, method_cards={})
    current = result.page_paths[0]
    original = load_markdown(current, root=root)
    return store, current, original.body_hash


def _edit(current: Path, root: Path, body: str) -> str:
    page = load_markdown(current, root=root)
    updated = MarkdownKnowledgePage(
        document_id=page.document_id,
        metadata=page.metadata,
        body=body,
        body_hash=sha256(body.encode()).hexdigest(),
        path=current,
    )
    current.write_text(render_markdown(updated), encoding="utf-8")
    return updated.body_hash


def test_human_edit_creates_unapproved_revision_and_preserves_history(tmp_path: Path) -> None:
    store, current, original_hash = _seed(tmp_path)
    new_hash = _edit(current, tmp_path, "# Elasticity\n\nHuman changed claim.\n")

    result = store.sync_document(current, expected_body_hash=original_hash)

    assert result.status is KnowledgeSyncStatus.UPDATED
    assert result.body_hash == new_hash
    document_id = load_markdown(current, root=tmp_path).document_id
    assert store.resolve_revision(document_id, original_hash).is_file()  # type: ignore[union-attr]
    metadata = json.loads(
        (tmp_path / "metadata" / document_id / f"{result.revision}.json").read_text(
            encoding="utf-8"
        )
    )
    assert metadata["evidence_status"] == "needs_review"
    assert metadata["evidence_bindings"] == []
    assert metadata["execution_parameters_approved"] is False


def test_stale_editor_conflicts_and_generated_update_becomes_candidate(tmp_path: Path) -> None:
    store, current, original_hash = _seed(tmp_path)
    _edit(current, tmp_path, "# Elasticity\n\nFirst editor.\n")
    first = store.sync_document(current, expected_body_hash=original_hash)
    assert first.status is KnowledgeSyncStatus.UPDATED

    stale = store.sync_document(current, expected_body_hash=original_hash)
    assert stale.status is KnowledgeSyncStatus.CONFLICT
    before = current.read_text(encoding="utf-8")
    candidate = store.stage_generated_candidate(
        load_markdown(current, root=tmp_path).document_id,
        "# Elasticity\n\nMachine proposal.\n",
        expected_body_hash=original_hash,
    )
    assert candidate.status is KnowledgeSyncStatus.CONFLICT
    assert candidate.candidate_path is not None and candidate.candidate_path.is_file()
    assert current.read_text(encoding="utf-8") == before


def test_missing_current_does_not_delete_revision_history(tmp_path: Path) -> None:
    store, current, original_hash = _seed(tmp_path)
    document_id = load_markdown(current, root=tmp_path).document_id
    current.unlink()

    result = store.sync_document(current, expected_body_hash=original_hash)

    assert result.status is KnowledgeSyncStatus.INVALID
    assert store.resolve_revision(document_id, original_hash).is_file()  # type: ignore[union-attr]

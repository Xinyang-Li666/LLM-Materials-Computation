from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError
from scientific_reasoning.knowledge.assets import LocalKnowledgeLayout
from scientific_reasoning.knowledge.models import KnowledgeSourceKind
from scientific_reasoning.knowledge.source_registry import (
    RedistributionStatus,
    SourceAssetMetadata,
    SourceRegistry,
    SourceRegistryError,
    SourceStorageMode,
)
from scientific_reasoning.models import AccessScope


def metadata(path: Path, *, source_id: str = "lammps-manual-2025") -> SourceAssetMetadata:
    return SourceAssetMetadata(
        source_id=source_id,
        kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
        title="LAMMPS manual",
        content_hash=sha256(path.read_bytes()).hexdigest(),
        access_scope=AccessScope.LOCAL_PRIVATE,
        redistribution_status=RedistributionStatus.LOCAL_ONLY,
        software="LAMMPS",
        software_version="2025.09",
    )


def test_managed_copy_is_atomic_idempotent_and_publicly_redacted(tmp_path: Path) -> None:
    source = tmp_path / "input.md"
    source.write_text("# Manual\ncontent", encoding="utf-8")
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")
    registry = SourceRegistry(layout)

    first = registry.register(source, metadata(source), SourceStorageMode.MANAGED_COPY)
    second = registry.register(source, metadata(source), SourceStorageMode.MANAGED_COPY)

    assert first == second
    assert first.asset_path.read_bytes() == source.read_bytes()
    assert str(source.resolve()) not in first.public_locator
    assert str(source.resolve()) not in first.public_record().model_dump_json()


def test_external_reference_records_hash_without_copy(tmp_path: Path) -> None:
    source = tmp_path / "book.md"
    source.write_text("open excerpt", encoding="utf-8")
    registry = SourceRegistry(LocalKnowledgeLayout.from_local_root(tmp_path / ".local"))
    record = registry.register(
        source,
        metadata(source, source_id="book-reference"),
        SourceStorageMode.EXTERNAL_REFERENCE,
    )

    assert record.asset_path == source.resolve()
    record_dir = tmp_path / ".local" / "knowledge" / "sources" / "book-reference"
    assert {path.name for path in record_dir.iterdir()} == {"record.json"}


def test_source_id_cannot_be_reused_for_different_content(tmp_path: Path) -> None:
    source = tmp_path / "input.md"
    source.write_text("version one", encoding="utf-8")
    registry = SourceRegistry(LocalKnowledgeLayout.from_local_root(tmp_path / ".local"))
    registry.register(source, metadata(source), SourceStorageMode.MANAGED_COPY)
    source.write_text("version two", encoding="utf-8")

    with pytest.raises(SourceRegistryError, match="SOURCE_ID_CONFLICT"):
        registry.register(source, metadata(source), SourceStorageMode.MANAGED_COPY)


def test_contract_rejects_traversal_bad_hash_and_missing_manual_version(tmp_path: Path) -> None:
    source = tmp_path / "input.md"
    source.write_text("x", encoding="utf-8")
    values = metadata(source).model_dump()
    for update in (
        {"source_id": "../escape"},
        {"content_hash": "bad"},
        {"software_version": None},
    ):
        with pytest.raises(ValidationError):
            SourceAssetMetadata.model_validate({**values, **update})


def test_layout_rejects_path_escape(tmp_path: Path) -> None:
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")
    with pytest.raises(ValueError, match="escapes"):
        layout.source_path("../escape", "note.md")

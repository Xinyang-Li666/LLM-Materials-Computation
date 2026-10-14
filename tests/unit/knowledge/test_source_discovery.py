from __future__ import annotations

import os
from hashlib import sha256
from pathlib import Path

import pytest
from scientific_reasoning.knowledge.assets import LocalKnowledgeLayout
from scientific_reasoning.knowledge.models import KnowledgeSourceKind
from scientific_reasoning.knowledge.source_registry import (
    RedistributionStatus,
    SourceAssetMetadata,
    SourceDiscoveryStatus,
    SourceRegistry,
    SourceStorageMode,
)
from scientific_reasoning.models import AccessScope


def test_discovers_unregistered_sources_in_stable_order_without_full_text(
    tmp_path: Path,
) -> None:
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")
    layout.ensure()
    second = layout.sources_root / "z-manual.pdf"
    first = layout.sources_root / "a-manual.pdf"
    first.write_bytes(b"%PDF-first-private-text")
    second.write_bytes(b"%PDF-second-private-text")
    (layout.sources_root / ".hidden.pdf").write_bytes(b"hidden")
    (layout.sources_root / "partial.pdf.tmp").write_bytes(b"temporary")
    (layout.sources_root / "model.pb").write_bytes(b"unsupported")

    report = SourceRegistry(layout).discover_unregistered()

    assert [item.relative_path for item in report.candidates] == [
        "a-manual.pdf",
        "z-manual.pdf",
    ]
    assert all(item.status is SourceDiscoveryStatus.METADATA_REQUIRED for item in report.candidates)
    assert report.candidates[0].content_hash == sha256(first.read_bytes()).hexdigest()
    assert report.candidates[0].size_bytes == first.stat().st_size
    assert "private-text" not in report.model_dump_json()
    assert str(layout.sources_root.resolve()) not in report.model_dump_json()


def test_registered_managed_asset_is_not_reported_as_unregistered(tmp_path: Path) -> None:
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")
    source = tmp_path / "manual.pdf"
    source.write_bytes(b"%PDF-registered")
    metadata = SourceAssetMetadata(
        source_id="registered-manual",
        kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
        title="Registered manual",
        content_hash=sha256(source.read_bytes()).hexdigest(),
        access_scope=AccessScope.LOCAL_PRIVATE,
        redistribution_status=RedistributionStatus.LOCAL_ONLY,
        software="Example",
        software_version="1.0",
    )
    registry = SourceRegistry(layout)
    registry.register(source, metadata, SourceStorageMode.MANAGED_COPY)

    report = registry.discover_unregistered()

    assert report.candidates == ()


def test_registered_external_asset_inside_sources_is_not_reported(tmp_path: Path) -> None:
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")
    layout.ensure()
    source = layout.sources_root / "manual.pdf"
    source.write_bytes(b"%PDF-external-reference")
    metadata = SourceAssetMetadata(
        source_id="external-manual",
        kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
        title="External manual",
        content_hash=sha256(source.read_bytes()).hexdigest(),
        access_scope=AccessScope.LOCAL_PRIVATE,
        redistribution_status=RedistributionStatus.USER_SUPPLIED,
        software="Example",
        software_version="1.0",
    )
    registry = SourceRegistry(layout)
    registry.register(source, metadata, SourceStorageMode.EXTERNAL_REFERENCE)

    report = registry.discover_unregistered()

    assert report.candidates == ()


def test_empty_sources_directory_returns_empty_report(tmp_path: Path) -> None:
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")

    report = SourceRegistry(layout).discover_unregistered()

    assert report.candidates == ()
    assert report.diagnostics == ()


def test_symlink_outside_sources_root_is_skipped(tmp_path: Path) -> None:
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")
    layout.ensure()
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-outside")
    link = layout.sources_root / "linked.pdf"
    try:
        os.symlink(outside, link)
    except OSError:
        pytest.skip("symbolic links are unavailable on this Windows host")

    report = SourceRegistry(layout).discover_unregistered()

    assert report.candidates == ()
    assert "SOURCE_PATH_ESCAPE:linked.pdf" in report.diagnostics


def test_unreadable_and_changing_files_are_diagnostics_not_candidates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    layout = LocalKnowledgeLayout.from_local_root(tmp_path / ".local")
    layout.ensure()
    unreadable = layout.sources_root / "unreadable.pdf"
    changing = layout.sources_root / "changing.pdf"
    unreadable.write_bytes(b"%PDF-unreadable")
    changing.write_bytes(b"%PDF-changing")
    original_read_bytes = Path.read_bytes

    def controlled_read(path: Path) -> bytes:
        if path.name == unreadable.name:
            raise OSError("denied")
        content = original_read_bytes(path)
        if path.name == changing.name:
            path.write_bytes(content + b"-changed")
        return content

    monkeypatch.setattr(Path, "read_bytes", controlled_read)

    report = SourceRegistry(layout).discover_unregistered()

    assert report.candidates == ()
    assert "SOURCE_CHANGED_DURING_AUDIT:changing.pdf" in report.diagnostics
    assert "SOURCE_UNREADABLE:unreadable.pdf" in report.diagnostics


def test_zero_token_preparation_and_discovery_are_public_knowledge_exports() -> None:
    from scientific_reasoning import knowledge

    assert knowledge.KnowledgePreparationCoordinator.__name__ == "KnowledgePreparationCoordinator"
    assert knowledge.PrepareRequest.__name__ == "PrepareRequest"
    assert knowledge.PrepareResult.__name__ == "PrepareResult"
    assert knowledge.SourceDiscoveryReport.__name__ == "SourceDiscoveryReport"
    assert knowledge.SourceDiscoveryStatus is SourceDiscoveryStatus
    assert knowledge.UnregisteredSourceCandidate.__name__ == "UnregisteredSourceCandidate"

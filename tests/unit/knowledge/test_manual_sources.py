from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from scientific_reasoning.knowledge.assets import LocalKnowledgeLayout
from scientific_reasoning.knowledge.ingest import IngestRequest
from scientific_reasoning.knowledge.models import EvidenceGrade, KnowledgeSourceKind
from scientific_reasoning.knowledge.source_registry import (
    RedistributionStatus,
    SourceAssetMetadata,
    SourceRegistry,
    SourceStorageMode,
)
from scientific_reasoning.models import AccessScope, PermissionLevel


def test_registered_versioned_manual_builds_bound_ingest_request(tmp_path: Path) -> None:
    source = tmp_path / "manual.md"
    source.write_text("# LAMMPS\n## fix npt\nTdamp guidance", encoding="utf-8")
    digest = sha256(source.read_bytes()).hexdigest()
    metadata = SourceAssetMetadata(
        source_id="lammps-manual-2025",
        kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
        title="LAMMPS manual",
        content_hash=digest,
        evidence_grade=EvidenceGrade.A,
        access_scope=AccessScope.LOCAL_PRIVATE,
        redistribution_status=RedistributionStatus.LOCAL_ONLY,
        software="LAMMPS",
        software_version="10Sep2025",
    )
    record = SourceRegistry(LocalKnowledgeLayout.from_local_root(tmp_path / ".local")).register(
        source, metadata, SourceStorageMode.MANAGED_COPY
    )

    request = IngestRequest.from_asset(
        record,
        request_id="manual-ingest",
        query="NPT Tdamp",
        top_k=4,
        max_chunks=4,
        max_characters=1000,
        permission_level=PermissionLevel.L0,
    )

    assert request.path == record.asset_path
    assert request.source.source_id == metadata.source_id
    assert request.source.content_hash == digest
    assert request.source.software_version == "10Sep2025"
    assert request.source.allow_external_processing is False

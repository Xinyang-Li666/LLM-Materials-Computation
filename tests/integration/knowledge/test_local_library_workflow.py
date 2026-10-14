from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from scientific_reasoning.knowledge.assets import LocalKnowledgeLayout
from scientific_reasoning.knowledge.backend import LocalKnowledgeBackend
from scientific_reasoning.knowledge.extractors import NoteExtraction
from scientific_reasoning.knowledge.ingest import IngestCoordinator, IngestRequest
from scientific_reasoning.knowledge.models import EvidenceGrade, KnowledgeSourceKind
from scientific_reasoning.knowledge.source_registry import (
    RedistributionStatus,
    SourceAssetMetadata,
    SourceRegistry,
    SourceStorageMode,
)
from scientific_reasoning.knowledge.store import KnowledgeStore
from scientific_reasoning.knowledge.sync import (
    KnowledgeSyncAction,
    apply_scicrucible_sync,
    plan_scicrucible_sync,
)
from scientific_reasoning.models import (
    AccessScope,
    KnowledgeScope,
    PermissionLevel,
    PublicationScope,
    SourceType,
)


class Extractor:
    def extract(self, **_kwargs):  # type: ignore[no-untyped-def]
        return NoteExtraction(
            summary="NPT damping guidance",
            evidence_locations=("registered manual",),
        )


def test_private_library_end_to_end_without_network(tmp_path: Path) -> None:
    local = tmp_path / ".local"
    layout = LocalKnowledgeLayout.from_local_root(local)
    source_wiki = tmp_path / "SciCrucible" / "wiki"
    note = source_wiki / "methods" / "elastic.md"
    note.parent.mkdir(parents=True)
    note.write_text("# Elastic method\nfinite strain stress fitting", encoding="utf-8")
    sci_target = local / "knowledge" / "scicrucible"
    first = plan_scicrucible_sync(source_wiki, sci_target, config_hash="a" * 64)
    apply_scicrucible_sync(first)

    manual = tmp_path / "lammps-manual.md"
    manual.write_text("# LAMMPS\n## fix npt\nTdamp controls damping", encoding="utf-8")
    digest = sha256(manual.read_bytes()).hexdigest()
    asset = SourceRegistry(layout).register(
        manual,
        SourceAssetMetadata(
            source_id="lammps-manual",
            kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
            title="LAMMPS manual",
            content_hash=digest,
            evidence_grade=EvidenceGrade.A,
            access_scope=AccessScope.LOCAL_PRIVATE,
            redistribution_status=RedistributionStatus.LOCAL_ONLY,
            software="LAMMPS",
            software_version="10Sep2025",
        ),
        SourceStorageMode.MANAGED_COPY,
    )
    request = IngestRequest.from_asset(
        asset,
        request_id="ingest-manual",
        query="fix npt Tdamp",
        top_k=4,
        max_chunks=4,
        max_characters=1000,
        permission_level=PermissionLevel.L0,
    )
    result = IngestCoordinator(KnowledgeStore(layout.managed_root), Extractor()).ingest(
        request
    )
    assert result.state.value == "committed"

    index_path = layout.index_root / "knowledge.sqlite3"
    backend = LocalKnowledgeBackend(
        (sci_target, layout.managed_root), index_path=index_path
    )
    scope = KnowledgeScope(
        project_id="local-test",
        topic_paths=(".",),
        allowed_source_types=(
            SourceType.KNOWLEDGE_CONCEPT,
            SourceType.KNOWLEDGE_METHOD,
            SourceType.KNOWLEDGE_LITERATURE,
        ),
        allow_external_llm=False,
        allow_full_text_external=False,
        publication_scope=PublicationScope.PRIVATE_RESEARCH,
    )
    hits = backend.search("Tdamp damping", scope, limit=5, max_characters=500)
    assert hits
    assert all(not Path(hit.locator).is_absolute() for hit in hits)
    assert any(hit.content_hash for hit in hits)

    target_note = sci_target / "methods" / "elastic.md"
    target_note.write_text("# Human edit\nkeep this", encoding="utf-8")
    note.write_text("# Upstream edit\nnew method", encoding="utf-8")
    conflict = plan_scicrucible_sync(source_wiki, sci_target, config_hash="a" * 64)
    assert conflict.items[0].action is KnowledgeSyncAction.CANDIDATE
    apply_scicrucible_sync(conflict)
    assert "Human edit" in target_note.read_text(encoding="utf-8")

    index_path.unlink()
    rebuilt = LocalKnowledgeBackend(
        (sci_target, layout.managed_root), index_path=index_path
    )
    assert rebuilt.search("damping", scope, limit=5)

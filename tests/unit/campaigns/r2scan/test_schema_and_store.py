from pathlib import Path

from llm_materials.campaigns.r2scan.models import R2ScanStageManifest, RemoteFunctionSpec
from llm_materials.schema_export import SCHEMAS, export_schemas
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType


def test_r2scan_contracts_are_exported_as_public_schemas(tmp_path: Path) -> None:
    assert SCHEMAS["r2scan/remote-function"] is RemoteFunctionSpec
    assert SCHEMAS["r2scan/stage-manifest"] is R2ScanStageManifest

    written = export_schemas(tmp_path)

    assert tmp_path / "r2scan" / "remote-function.schema.json" in written
    assert tmp_path / "r2scan" / "stage-manifest.schema.json" in written


def test_campaign_artifacts_use_the_existing_immutable_store(tmp_path: Path) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    artifact_types = (
        ResearchArtifactType.REMOTE_FUNCTION_REGISTRY,
        ResearchArtifactType.CAMPAIGN_STATE,
    )

    for artifact_type in artifact_types:
        artifact = store.write("project-1", artifact_type, 1, {"status": "review"})
        assert store.read("project-1", artifact_type, 1) == artifact


from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest
from llm_materials.campaigns.r2scan.models import R2ScanStage, RemoteFunctionSpec
from llm_materials.campaigns.r2scan.registry import (
    RemoteFunctionConflict,
    RemoteFunctionRegistry,
    RemoteFunctionUnavailable,
)
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType


def spec(
    *, digest: str | None = None, function_id: str = "dpa_model_prepare"
) -> RemoteFunctionSpec:
    return RemoteFunctionSpec(
        function_id=function_id,
        version="1.0.0",
        content_hash=digest or sha256(function_id.encode()).hexdigest(),
        stage=R2ScanStage.STRUCTURE_GENERATION,
        command=("python", f"{function_id}.py", "--manifest", "request.json"),
        environment_ref="env://r2scan-structure-v1",
        input_roles=("request_manifest",),
        output_roles=("result_manifest",),
        resource_profile_ref="profile://tianhe-cpu-v1",
        success_checks=("manifest_exists",),
        idempotency_key_fields=("function_hash", "input_manifest_hash"),
        retry_policy="user_decision",
    )


def registry(tmp_path: Path) -> tuple[RemoteFunctionRegistry, ResearchArtifactStore]:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    return RemoteFunctionRegistry(store, project_id="r2scan-candidate-v1"), store


def test_register_is_idempotent_and_persists_an_immutable_snapshot(tmp_path: Path) -> None:
    functions, store = registry(tmp_path)
    expected = spec()

    first = functions.register(expected)
    repeated = functions.register(expected)

    assert first == repeated == expected
    assert functions.resolve(expected.function_id, expected.version) == expected
    assert store.next_version(
        "r2scan-candidate-v1", ResearchArtifactType.REMOTE_FUNCTION_REGISTRY
    ) == 2


def test_same_function_version_with_a_different_hash_is_rejected(tmp_path: Path) -> None:
    functions, _ = registry(tmp_path)
    functions.register(spec())

    with pytest.raises(RemoteFunctionConflict, match="different hash"):
        functions.register(spec(digest="0" * 64))


def test_missing_functions_are_reported_without_substitution(tmp_path: Path) -> None:
    functions, _ = registry(tmp_path)
    functions.register(spec())

    assert functions.missing(("dpa_model_prepare", "custom_md_input_render")) == (
        "custom_md_input_render",
    )
    with pytest.raises(RemoteFunctionUnavailable, match="CAPABILITY_UNAVAILABLE"):
        functions.resolve("custom_md_input_render", "1.0.0")


def test_public_summary_contains_only_identity_and_logical_references(tmp_path: Path) -> None:
    functions, _ = registry(tmp_path)
    functions.register(spec())

    summary = functions.public_summary()
    serialized = str(summary)

    assert summary[0]["function_id"] == "dpa_model_prepare"
    assert "env://r2scan-structure-v1" in serialized
    assert "C:\\" not in serialized
    assert "/work/home/" not in serialized

from __future__ import annotations

from hashlib import sha256

import pytest
from llm_materials.campaigns.r2scan.models import (
    R2ScanStage,
    R2ScanStageManifest,
    RegisteredInput,
    RemoteFunctionSpec,
    manifest_content_hash,
)
from llm_materials.campaigns.r2scan.preparation import prepare_stage_tasks
from llm_materials.execution.models import (
    BatchType,
    ContextType,
    ExecutionProfile,
    profile_config_hash,
)

HEX = sha256(b"fixture").hexdigest()


def profile(profile_id: str = "tianhe-cpu-v1") -> ExecutionProfile:
    payload = {
        "profile_id": profile_id,
        "cluster_id": "tianhe",
        "batch_type": BatchType.SLURM,
        "context_type": ContextType.LOCAL,
        "local_root": "/private/dispatcher",
        "remote_root": "/private/r2scan",
        "queue_allowlist": ["cpu"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    return ExecutionProfile(**payload, config_hash=profile_config_hash(payload))


def manifest(execution_profile: ExecutionProfile | None = None) -> R2ScanStageManifest:
    selected = execution_profile or profile()
    function = RemoteFunctionSpec(
        function_id="custom_md_input_render",
        version="1.0.0",
        content_hash=HEX,
        stage=R2ScanStage.STRUCTURE_GENERATION,
        command=("python", "render_md_input.py", "--manifest", "request.json"),
        environment_ref="env://r2scan-structure-v1",
        input_roles=("gap20_archive", "request_manifest"),
        output_roles=("selected_manifest", "summary"),
        resource_profile_ref="profile://tianhe-cpu-v1",
        success_checks=("manifest_exists", "pure_carbon", "max_64_atoms"),
        idempotency_key_fields=("function_hash", "input_manifest_hash"),
    )
    payload = {
        "project_id": "r2scan-candidate-v1",
        "stage": R2ScanStage.STRUCTURE_GENERATION,
        "function": function,
        "inputs": (
            RegisteredInput(
                role="gap20_archive",
                size_bytes=14_420_625,
                sha256=sha256(b"gap20").hexdigest(),
                source_kind="user_input",
                private_ref="private://inputs/gap20-archive",
            ),
        ),
        "execution_profile_id": selected.profile_id,
        "execution_profile_hash": selected.config_hash,
        "command": function.command,
        "work_path": "02_gap20_carbon/runs/batch-001",
        "forward_files": ("request.json", "inputs/gap20.tar.gz"),
        "backward_files": ("selected_manifest.jsonl", "summary.json", "stderr.tail"),
        "expected_outputs": ("selected_manifest.jsonl", "summary.json"),
        "success_checks": function.success_checks,
        "parent_artifact_hashes": (HEX,),
        "approval_hash": sha256(b"approval").hexdigest(),
    }
    return R2ScanStageManifest.model_validate(
        {**payload, "content_hash": manifest_content_hash(payload)}
    )


def test_prepare_maps_manifest_to_existing_execution_task() -> None:
    selected = profile()
    approved = manifest(selected)

    tasks = prepare_stage_tasks(approved, profile=selected)

    assert len(tasks) == 1
    task = tasks[0]
    assert task.execution_profile_id == selected.profile_id
    assert task.execution_profile_hash == selected.config_hash
    assert task.work_path == approved.work_path
    assert task.forward_files == list(approved.forward_files)
    assert task.backward_files == list(approved.backward_files)
    assert task.expected_outputs == list(approved.expected_outputs)
    assert task.approval_hash == approved.approval_hash
    assert task.command == "python render_md_input.py --manifest request.json"
    assert len(task.input_hash) == 64


def test_prepare_rejects_profile_identity_or_hash_mismatch() -> None:
    approved_profile = profile()
    approved = manifest(approved_profile)

    with pytest.raises(ValueError, match="profile identity"):
        prepare_stage_tasks(approved, profile=profile("another-profile"))


def test_prepare_is_pure_and_stable_for_the_same_manifest() -> None:
    selected = profile()
    approved = manifest(selected)

    assert prepare_stage_tasks(approved, profile=selected) == prepare_stage_tasks(
        approved, profile=selected
    )

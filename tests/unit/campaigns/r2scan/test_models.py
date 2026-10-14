from __future__ import annotations

from hashlib import sha256

import pytest
from llm_materials.campaigns.r2scan.models import (
    ELEMENT_ORDER,
    FINAL_QUOTAS,
    GateDecision,
    R2ScanChannel,
    R2ScanStage,
    R2ScanStageManifest,
    RegisteredInput,
    RemoteFunctionSpec,
    manifest_content_hash,
)
from pydantic import ValidationError

HEX = sha256(b"fixture").hexdigest()


def function_spec(**updates: object) -> RemoteFunctionSpec:
    payload: dict[str, object] = {
        "function_id": "custom_md_input_render",
        "version": "1.0.0",
        "content_hash": HEX,
        "stage": R2ScanStage.STRUCTURE_GENERATION,
        "command": ("python", "generate.py", "--manifest", "request.json"),
        "environment_ref": "env://r2scan-structure-v1",
        "input_roles": ("fcc_template", "composition_matrix"),
        "output_roles": ("structure_manifest",),
        "resource_profile_ref": "profile://tianhe-cpu-v1",
        "success_checks": ("manifest_exists", "all_structures_valid"),
        "idempotency_key_fields": ("function_hash", "input_manifest_hash"),
        "retry_policy": "user_decision",
    }
    payload.update(updates)
    return RemoteFunctionSpec.model_validate(payload)


def registered_input() -> RegisteredInput:
    return RegisteredInput(
        role="fcc_template",
        size_bytes=3830,
        sha256=HEX,
        source_kind="user_input",
        private_ref="private://inputs/fcc-template",
    )


def test_fixed_elements_and_final_quotas_are_exact() -> None:
    assert ELEMENT_ORDER == (
        "Ti",
        "Zr",
        "Hf",
        "V",
        "Nb",
        "Ta",
        "Cr",
        "Mo",
        "W",
        "B",
        "C",
        "N",
        "O",
    )
    assert FINAL_QUOTAS == {
        R2ScanChannel.MP_STATIC: 2000,
        R2ScanChannel.GAP20_CARBON: 500,
        R2ScanChannel.OXIDE_DPA31: 1500,
        R2ScanChannel.CARBIDE_HEMC: 1000,
        R2ScanChannel.SOLID_SOLUTION: 2500,
        R2ScanChannel.REACTION_64ATOM: 2500,
    }
    assert sum(FINAL_QUOTAS.values()) == 10_000


def test_remote_function_spec_rejects_unsafe_or_ambiguous_contracts() -> None:
    with pytest.raises(ValidationError, match="retry_policy"):
        function_spec(retry_policy="automatic")
    with pytest.raises(ValidationError, match="command"):
        function_spec(command=("python", "generate.py; sbatch next.sh"))
    with pytest.raises(ValidationError, match="input_roles"):
        function_spec(input_roles=("fcc_template", "fcc_template"))
    with pytest.raises(ValidationError, match="environment_ref"):
        function_spec(environment_ref="/work/private/environment")


def test_registered_input_uses_private_logical_reference() -> None:
    assert registered_input().private_ref == "private://inputs/fcc-template"
    with pytest.raises(ValidationError, match="private_ref"):
        RegisteredInput(
            role="fcc_template",
            size_bytes=1,
            sha256=HEX,
            source_kind="user_input",
            private_ref=r"C:\\Users\\person\\template.cif",
        )


def test_stage_manifest_is_bound_to_its_canonical_content() -> None:
    payload = {
        "project_id": "r2scan-candidate-v1",
        "stage": R2ScanStage.STRUCTURE_GENERATION,
        "function": function_spec(),
        "inputs": (registered_input(),),
        "execution_profile_id": "tianhe-cpu-v1",
        "execution_profile_hash": HEX,
        "command": ("python", "generate.py", "--manifest", "request.json"),
        "work_path": "05_solid_solution/runs/batch-001",
        "forward_files": ("request.json", "inputs/FCC_SP_1.cif"),
        "backward_files": ("manifest.jsonl", "summary.json", "stderr.tail"),
        "expected_outputs": ("manifest.jsonl", "summary.json"),
        "success_checks": ("manifest_exists", "all_structures_valid"),
        "parent_artifact_hashes": (HEX,),
        "approval_hash": HEX,
    }
    digest = manifest_content_hash(payload)
    manifest = R2ScanStageManifest.model_validate({**payload, "content_hash": digest})

    assert manifest.content_hash == digest
    assert manifest.gate_decision is GateDecision.HUMAN_REVIEW

    with pytest.raises(ValidationError, match="content_hash"):
        R2ScanStageManifest.model_validate({**payload, "content_hash": "0" * 64})

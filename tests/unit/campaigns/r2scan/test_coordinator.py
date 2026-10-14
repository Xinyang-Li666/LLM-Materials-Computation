from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest
from llm_materials.campaigns.r2scan.coordinator import (
    STRUCTURE_CAPABILITY_ROUTES,
    IllegalCampaignTransition,
    R2ScanCampaignCoordinator,
)
from llm_materials.campaigns.r2scan.models import (
    GateDecision,
    R2ScanStage,
    R2ScanStageResult,
    RemoteFunctionSpec,
)
from llm_materials.campaigns.r2scan.registry import RemoteFunctionRegistry
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType

HEX = sha256(b"fixture").hexdigest()


def services(
    tmp_path: Path,
) -> tuple[R2ScanCampaignCoordinator, RemoteFunctionRegistry, ResearchArtifactStore]:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    registry = RemoteFunctionRegistry(store, project_id="r2scan-candidate-v1")
    coordinator = R2ScanCampaignCoordinator(
        store,
        registry=registry,
        project_id="r2scan-candidate-v1",
    )
    return coordinator, registry, store


def register(registry: RemoteFunctionRegistry, function_id: str) -> None:
    registry.register(
        RemoteFunctionSpec(
            function_id=function_id,
            version="1.0.0",
            content_hash=sha256(function_id.encode()).hexdigest(),
            stage=R2ScanStage.STRUCTURE_GENERATION,
            command=("python", f"{function_id}.py", "--manifest", "request.json"),
            environment_ref="env://r2scan-structure-v1",
            input_roles=("request_manifest",),
            output_roles=("result_manifest",),
            resource_profile_ref="profile://tianhe-cpu-v1",
            success_checks=("manifest_exists",),
            idempotency_key_fields=("function_hash", "input_manifest_hash"),
        )
    )


def result(
    stage: R2ScanStage,
    next_stage: R2ScanStage,
    *,
    decision: GateDecision = GateDecision.PASS,
    failed: int = 0,
) -> R2ScanStageResult:
    return R2ScanStageResult(
        stage=stage,
        manifest_hash=sha256(f"{stage}:{next_stage}".encode()).hexdigest(),
        attempt_ids=("attempt-1",) if failed else (),
        scheduler_job_ids=(),
        successful_tasks=0 if failed else 1,
        failed_tasks=failed,
        output_hashes={},
        validation_results={"contract": decision},
        deviations=(),
        gate_decision=decision,
        next_allowed_stage=next_stage,
    )


def test_initial_state_is_read_only_and_advances_to_function_review(tmp_path: Path) -> None:
    coordinator, _, store = services(tmp_path)

    state = coordinator.inspect()

    assert state.current_stage is R2ScanStage.AUDIT_COMPLETE
    assert coordinator.next_gate(state) is R2ScanStage.STRUCTURE_CAPABILITY_REVIEW
    assert store.next_version("r2scan-candidate-v1", ResearchArtifactType.CAMPAIGN_STATE) == 1


def test_structure_review_uses_llm_matgen_routes_without_user_functions(
    tmp_path: Path,
) -> None:
    coordinator, _, _ = services(tmp_path)
    coordinator.record_result(
        result(R2ScanStage.AUDIT_COMPLETE, R2ScanStage.STRUCTURE_CAPABILITY_REVIEW)
    )
    state = coordinator.inspect()

    assert state.missing_functions == ()
    assert coordinator.next_gate(state) is R2ScanStage.STRUCTURE_GENERATION
    assert STRUCTURE_CAPABILITY_ROUTES == {
        "mp_static": "llm_matgen.sources.mp.MPCollector",
        "gap20_carbon": "MatGenAdapter.review_trajectory",
        "solid_solution": "MatGenAdapter.generate:doping-chain",
        "reaction_64atom": "reference_frame+MatGenAdapter.generate:doping-chain",
        "bulk_seed_classification": "campaign_manifest_classification",
    }


def test_human_review_moves_only_to_the_declared_review_gate(tmp_path: Path) -> None:
    coordinator, _, _ = services(tmp_path)
    coordinator.record_result(
        result(R2ScanStage.AUDIT_COMPLETE, R2ScanStage.STRUCTURE_CAPABILITY_REVIEW)
    )

    reviewed = coordinator.record_result(
        result(
            R2ScanStage.STRUCTURE_CAPABILITY_REVIEW,
            R2ScanStage.STRUCTURE_GENERATION,
            decision=GateDecision.HUMAN_REVIEW,
        )
    )

    assert reviewed.current_stage is R2ScanStage.STRUCTURE_GENERATION


def test_illegal_stage_jump_is_rejected(tmp_path: Path) -> None:
    coordinator, _, _ = services(tmp_path)

    with pytest.raises(IllegalCampaignTransition, match="cannot advance"):
        coordinator.record_result(
            result(R2ScanStage.AUDIT_COMPLETE, R2ScanStage.MD_MATRIX_REVIEW)
        )


def test_failed_stage_is_persisted_without_retry_or_advancement(tmp_path: Path) -> None:
    coordinator, _, _ = services(tmp_path)
    failed = result(
        R2ScanStage.AUDIT_COMPLETE,
        R2ScanStage.STRUCTURE_CAPABILITY_REVIEW,
        decision=GateDecision.FAIL,
        failed=1,
    )

    state = coordinator.record_result(failed)
    repeated = coordinator.record_result(failed)

    assert state.current_stage is R2ScanStage.AUDIT_COMPLETE
    assert state.failed_attempts == ("attempt-1",)
    assert state.running_attempts == ()
    assert repeated == state

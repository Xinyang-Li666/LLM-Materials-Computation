from __future__ import annotations

from pathlib import Path

import pytest
from llm_materials.recipes.diffusion import DiffusionTaskInput
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore
from llm_materials.workflow.diffusion_campaign import (
    DiffusionCampaignBindings,
    DiffusionCampaignCoordinator,
    DiffusionStage,
)


def _bindings() -> DiffusionCampaignBindings:
    return DiffusionCampaignBindings(
        design_hash="a" * 64,
        plan_hash="b" * 64,
        recipe_hash="c" * 64,
        model_hash="d" * 64,
        mapping_hash="e" * 64,
        profile_hash="f" * 64,
        resource_hash="1" * 64,
        source_hash="2" * 64,
    )


def _task(stage: str, task_id: str, *, parent: str | None = None) -> DiffusionTaskInput:
    return DiffusionTaskInput(
        task_id=task_id,
        stage=stage,
        input_text="units metal\nrun 10",
        potential_mod="pair_style deepmd model.pb\n",
        expected_outputs=("log.lammps",),
        depends_on=(parent,) if parent else (),
        input_files=("structure.data",),
    )


def test_campaign_preparation_is_idempotent_and_stages_are_qualified(tmp_path: Path) -> None:
    coordinator = DiffusionCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)), project_id="diffusion-test"
    )

    npt = coordinator.prepare_stage(
        stage=DiffusionStage.NPT_EQUILIBRATION,
        bindings=_bindings(),
        tasks=(_task("npt_equilibration", "diffusion-npt-1729"),),
    )
    assert coordinator.prepare_stage(
        stage=DiffusionStage.NPT_EQUILIBRATION,
        bindings=_bindings(),
        tasks=(_task("npt_equilibration", "diffusion-npt-1729"),),
    ) == npt

    with pytest.raises(ValueError, match="parent qualification"):
        coordinator.prepare_stage(
            stage=DiffusionStage.FIXED_CELL_EQUILIBRATION,
            bindings=_bindings(),
            tasks=(
                _task(
                    "fixed_cell_equilibration",
                    "diffusion-fixed-1729",
                    parent="diffusion-npt-1729",
                ),
            ),
        )

    coordinator.record_qualification(
        stage=DiffusionStage.NPT_EQUILIBRATION,
        source_hash="a" * 64,
        qualified=True,
        failure_codes=(),
        parent_manifest_hash=npt.manifest_hash,
    )
    coordinator = DiffusionCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)), project_id="diffusion-test"
    )
    fixed = coordinator.prepare_stage(
        stage=DiffusionStage.FIXED_CELL_EQUILIBRATION,
        bindings=_bindings(),
        tasks=(
            _task("fixed_cell_equilibration", "diffusion-fixed-1729", parent="diffusion-npt-1729"),
        ),
        parent_manifest_hash=npt.manifest_hash,
    )
    assert fixed.stage is DiffusionStage.FIXED_CELL_EQUILIBRATION
    assert fixed.parent_manifest_hash == npt.manifest_hash


def test_campaign_rejects_changed_bindings_and_unqualified_parent(tmp_path: Path) -> None:
    coordinator = DiffusionCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)), project_id="diffusion-test"
    )
    npt = coordinator.prepare_stage(
        stage=DiffusionStage.NPT_EQUILIBRATION,
        bindings=_bindings(),
        tasks=(_task("npt_equilibration", "diffusion-npt-1729"),),
    )
    coordinator.record_qualification(
        stage=DiffusionStage.NPT_EQUILIBRATION,
        source_hash="b" * 64,
        qualified=False,
        failure_codes=("PRESSURE_OUTSIDE_TOLERANCE",),
        parent_manifest_hash=npt.manifest_hash,
    )
    with pytest.raises(ValueError, match="not qualified"):
        coordinator.prepare_stage(
            stage=DiffusionStage.FIXED_CELL_EQUILIBRATION,
            bindings=_bindings(),
            tasks=(
                _task(
                    "fixed_cell_equilibration",
                    "diffusion-fixed-1729",
                    parent="diffusion-npt-1729",
                ),
            ),
            parent_manifest_hash=npt.manifest_hash,
        )

    changed = _bindings().model_copy(update={"model_hash": "0" * 64})
    with pytest.raises(ValueError, match="bindings"):
        coordinator.prepare_stage(
            stage=DiffusionStage.NPT_EQUILIBRATION,
            bindings=changed,
            tasks=(_task("npt_equilibration", "diffusion-npt-1729"),),
        )

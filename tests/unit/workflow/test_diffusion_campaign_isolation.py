from pathlib import Path

import pytest
from llm_materials.recipes.diffusion import DiffusionTaskInput
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.diffusion_campaign import (
    DiffusionCampaignBindings,
    DiffusionCampaignCoordinator,
    DiffusionStage,
)


def bindings():
    return DiffusionCampaignBindings(
        **{key: str(i) * 64 for i, key in enumerate(DiffusionCampaignBindings.model_fields, 1)}
    )


def task(identity, stage=DiffusionStage.NPT_EQUILIBRATION, parent=None):
    return DiffusionTaskInput(
        task_id=identity,
        stage=stage.value,
        input_text="run 10\n",
        potential_mod="pair_coeff * *\n",
        expected_outputs=("log.lammps",),
        depends_on=(parent,) if parent else (),
        input_files=("structure.data",),
    )


def test_cases_protocols_replicas_are_isolated_and_not_submissions(tmp_path: Path):
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    outcomes = []
    for identity in ("case-a/nve/7", "case-b/nve/7", "case-a/nvt/7", "case-a/nve/8"):
        coordinator = DiffusionCampaignCoordinator(store, project_id="p", campaign_id=identity)
        arguments = dict(
            stage=DiffusionStage.NPT_EQUILIBRATION, bindings=bindings(), tasks=(task(identity),)
        )
        outcome = coordinator.prepare_stage(**arguments)
        assert coordinator.prepare_stage(**arguments) == outcome
        outcomes.append(outcome)
    assert len({item.manifest_hash for item in outcomes}) == 4
    assert store.next_version("p", ResearchArtifactType.SUBMISSION) == 1
    assert store.next_version("p", ResearchArtifactType.DIFFUSION_PREPARATION) == 5
    restored = DiffusionCampaignCoordinator(store, project_id="p", campaign_id="case-a/nve/7")
    assert (
        restored.prepare_stage(
            stage=DiffusionStage.NPT_EQUILIBRATION,
            bindings=bindings(),
            tasks=(task("case-a/nve/7"),),
        )
        == outcomes[0]
    )
    with pytest.raises(ValueError, match="frozen"):
        restored.prepare_stage(
            stage=DiffusionStage.NPT_EQUILIBRATION, bindings=bindings(), tasks=(task("changed"),)
        )


def test_parent_task_must_belong_to_qualified_campaign(tmp_path: Path):
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    coordinator = DiffusionCampaignCoordinator(store, project_id="p", campaign_id="a/nve/7")
    npt = coordinator.prepare_stage(
        stage=DiffusionStage.NPT_EQUILIBRATION, bindings=bindings(), tasks=(task("a-npt"),)
    )
    coordinator.record_qualification(
        stage=DiffusionStage.NPT_EQUILIBRATION,
        source_hash="a" * 64,
        qualified=True,
        failure_codes=(),
        parent_manifest_hash=npt.manifest_hash,
    )
    for parent in (None, "other-npt"):
        with pytest.raises(ValueError, match="dependenc"):
            coordinator.prepare_stage(
                stage=DiffusionStage.FIXED_CELL_EQUILIBRATION,
                bindings=bindings(),
                tasks=(task("fixed", DiffusionStage.FIXED_CELL_EQUILIBRATION, parent),),
                parent_manifest_hash=npt.manifest_hash,
            )
    with pytest.raises(ValueError, match="parent manifest"):
        coordinator.prepare_stage(
            stage=DiffusionStage.FIXED_CELL_EQUILIBRATION,
            bindings=bindings(),
            tasks=(task("fixed", DiffusionStage.FIXED_CELL_EQUILIBRATION, "a-npt"),),
            parent_manifest_hash="b" * 64,
        )


def test_campaign_identity_changes_hash_and_project_isolation(tmp_path: Path):
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    results = [
        DiffusionCampaignCoordinator(store, project_id="p", campaign_id=identity).prepare_stage(
            stage=DiffusionStage.NPT_EQUILIBRATION, bindings=bindings(), tasks=(task("same"),)
        )
        for identity in ("a", "b")
    ]
    assert results[0].manifest_hash != results[1].manifest_hash
    fresh = DiffusionCampaignCoordinator(store, project_id="other", campaign_id="a")
    with pytest.raises(ValueError, match="begin"):
        fresh.prepare_stage(
            stage=DiffusionStage.FIXED_CELL_EQUILIBRATION,
            bindings=bindings(),
            tasks=(task("fixed", DiffusionStage.FIXED_CELL_EQUILIBRATION, "same"),),
            parent_manifest_hash=results[0].manifest_hash,
        )


def test_restart_after_manifest_write_reuses_preparation(tmp_path: Path, monkeypatch):
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    coordinator = DiffusionCampaignCoordinator(store, project_id="p", campaign_id="a")
    arguments = dict(
        stage=DiffusionStage.NPT_EQUILIBRATION, bindings=bindings(), tasks=(task("npt"),)
    )
    original = coordinator._write_state

    def crash(state):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(coordinator, "_write_state", crash)
    with pytest.raises(RuntimeError, match="interrupted"):
        coordinator.prepare_stage(**arguments)
    monkeypatch.setattr(coordinator, "_write_state", original)
    result = coordinator.prepare_stage(**arguments)
    assert result.manifest_version == 1
    assert store.next_version("p", ResearchArtifactType.DIFFUSION_PREPARATION) == 2

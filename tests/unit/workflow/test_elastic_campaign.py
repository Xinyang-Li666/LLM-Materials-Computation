from __future__ import annotations

import llm_materials.workflow.elastic_campaign as elastic_campaign
import pytest
from llm_materials.execution.strategy import ExecutionStrategyRequest
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.recipes.elastic import (
    ElasticCellGeometry,
    ElasticParameters,
    InternalRelaxation,
    build_elastic_inputs,
)
from llm_materials.recipes.render import SimulationStatePoint
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.elastic_campaign import (
    ElasticBindingSet,
    ElasticCampaignCoordinator,
    ElasticPreparedAttempt,
    ElasticReferenceQualification,
    ElasticReferenceStructure,
    ElasticRelaxedReference,
    ElasticStage,
    ElasticStageManifest,
)


def _structures() -> tuple[ElasticReferenceStructure, ...]:
    return (
        ElasticReferenceStructure(
            material_key="al",
            material_id="mp-al",
            formula="Al",
            structure_hash="1" * 64,
        ),
        ElasticReferenceStructure(
            material_key="al2cu",
            material_id="mp-al2cu",
            formula="Al2Cu",
            structure_hash="2" * 64,
        ),
        ElasticReferenceStructure(
            material_key="mg",
            material_id="mp-mg",
            formula="Mg",
            structure_hash="3" * 64,
        ),
    )


def _bindings() -> ElasticBindingSet:
    return ElasticBindingSet(
        potential_hash="a" * 64,
        mapping_hash="b" * 64,
        recipe_hash="c" * 64,
        profile_hash="d" * 64,
        model_contract_hash="e" * 64,
        resource_hash="f" * 64,
    )


def _model() -> DPModelBinding:
    return DPModelBinding(
        model_contract_id="alloy-test",
        model_ref="models/alloy.pb",
        model_hash="a" * 64,
        model_format="deepmd",
        type_map={"Mg": 3, "Al": 4, "Cu": 16},
        lammps_type_ids={"Mg": 4, "Al": 5, "Cu": 17},
        atomic_masses={"Mg": 24.305, "Al": 26.9815385, "Cu": 63.546},
        pair_style="deepmd ../alloy.pb",
        pair_coeff="* *",
        supported_computes=("energy", "force", "virial"),
        software_constraints=("LAMMPS with DeePMD-kit",),
        temperature_range_K=(0.0, 3000.0),
        pressure_range_GPa=(-1.0, 10.0),
    )


def _bundles(
    geometry: ElasticCellGeometry = ElasticCellGeometry.ORTHOGONAL,
):  # type: ignore[no-untyped-def]
    parameters = ElasticParameters(
        force_tolerance_eV_per_A=1.0e-8,
        cell_geometry=geometry,
    )
    return {
        "al": build_elastic_inputs(
            binding=_model(),
            state=SimulationStatePoint(elements=("Al",), temperature_K=0.0, pressure_GPa=0.0),
            parameters=parameters,
        ),
        "al2cu": build_elastic_inputs(
            binding=_model(),
            state=SimulationStatePoint(elements=("Al", "Cu"), temperature_K=0.0, pressure_GPa=0.0),
            parameters=parameters,
        ),
        "mg": build_elastic_inputs(
            binding=_model(),
            state=SimulationStatePoint(elements=("Mg",), temperature_K=0.0, pressure_GPa=0.0),
            parameters=parameters,
        ),
    }


def _relaxed(*, bad_material: str | None = None) -> tuple[ElasticRelaxedReference, ...]:
    hashes = {"al": "4" * 64, "al2cu": "5" * 64, "mg": "6" * 64}
    return tuple(
        ElasticRelaxedReference(
            material_key=key,
            relaxed_structure_hash=digest,
            max_force_eV_per_A=2.0e-8 if key == bad_material else 5.0e-9,
            residual_stress_GPa=(0.01, 0.01, 0.01, 0.0, 0.0, 0.0),
            iterations=100,
            evaluations=500,
            converged=True,
        )
        for key, digest in hashes.items()
    )


def _reference_cells(*, triclinic: bool = False):  # type: ignore[no-untyped-def]
    cell = (
        ((4.0, 0.4, 0.2), (0.0, 5.0, 0.6), (0.0, 0.0, 6.0))
        if triclinic
        else ((4.0, 0.0, 0.0), (0.0, 5.0, 0.0), (0.0, 0.0, 6.0))
    )
    return {key: cell for key in ("al", "al2cu", "mg")}


def test_reference_preparation_is_three_task_idempotent_and_never_submits(tmp_path) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []

    def prepare(task):  # type: ignore[no-untyped-def]
        calls.append(task.task_id)
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.material_key}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="elastic-project",
        prepare_attempt=prepare,
    )

    first = coordinator.prepare_reference_stage(_structures(), _bindings())
    repeated = coordinator.prepare_reference_stage(_structures(), _bindings())

    assert first == repeated
    assert first.stage is ElasticStage.REFERENCE_RELAX
    assert first.manifest_version == 1
    assert len(first.task_ids) == 3
    assert len(set(first.task_ids)) == 3
    assert calls == ["reference-relax-al", "reference-relax-al2cu", "reference-relax-mg"]


@pytest.mark.parametrize("structures", [(), (_structures()[0], _structures()[0])])
def test_reference_preparation_requires_nonempty_unique_materials(tmp_path, structures) -> None:  # type: ignore[no-untyped-def]
    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="elastic-project",
        prepare_attempt=lambda task: pytest.fail(f"unexpected prepare: {task.task_id}"),
    )

    with pytest.raises(ValueError, match="nonempty unique"):
        coordinator.prepare_reference_stage(structures, _bindings())


@pytest.mark.parametrize(
    "field,value,match",
    [
        ("attempt_id", "", "attempt"),
        ("static_report_hash", "", "static"),
        ("preflight_hash", "", "preflight"),
    ],
)
def test_prepared_attempt_requires_bound_evidence(field: str, value: str, match: str) -> None:
    payload = {
        "task_id": "reference-relax-al",
        "attempt_id": "attempt-al",
        "input_hash": "1" * 64,
        "static_report_hash": "2" * 64,
        "preflight_hash": "3" * 64,
        field: value,
    }

    with pytest.raises(ValueError, match=match):
        ElasticPreparedAttempt.model_validate(payload)


def test_failed_reference_qualification_never_prepares_strain_tasks(tmp_path) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []

    def prepare(task):  # type: ignore[no-untyped-def]
        calls.append(task.task_id)
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{len(calls)}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="elastic-project",
        prepare_attempt=prepare,
    )
    coordinator.prepare_reference_stage(_structures(), _bindings())

    with pytest.raises(ValueError, match="qualification"):
        coordinator.prepare_strain_stage(
            _relaxed(bad_material="al"),
            _bundles(),
            _bindings(),
            reference_cells=_reference_cells(),
        )

    assert len(calls) == 3


def test_qualified_references_generate_exactly_72_relaxed_ion_tasks(tmp_path) -> None:  # type: ignore[no-untyped-def]
    artifacts = ResearchArtifactStore(StorageLayout(tmp_path))

    def prepare(task):  # type: ignore[no-untyped-def]
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.task_id}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        artifacts,
        project_id="elastic-project",
        prepare_attempt=prepare,
    )
    coordinator.prepare_reference_stage(_structures(), _bindings())

    outcome = coordinator.prepare_strain_stage(
        _relaxed(), _bundles(), _bindings(), reference_cells=_reference_cells()
    )
    artifact = artifacts.read(
        "elastic-project", ResearchArtifactType.SUBMISSION, outcome.manifest_version
    )
    assert artifact is not None
    manifest = ElasticStageManifest.model_validate(artifact.content)

    assert outcome.stage is ElasticStage.STRAIN
    assert outcome.manifest_version == 2
    assert len(manifest.tasks) == 72
    assert len({task.task_id for task in manifest.tasks}) == 72
    assert {task.internal_relaxation for task in manifest.tasks} == {
        InternalRelaxation.RELAXED_ION.value
    }
    assert all(task.fixed_cell for task in manifest.tasks)


def test_strain_manifest_rejects_wrong_xy_geometry_before_preparing_tasks(
    tmp_path,
) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []

    def prepare(task):  # type: ignore[no-untyped-def]
        calls.append(task.task_id)
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.task_id}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="elastic-geometry-gate",
        prepare_attempt=prepare,
    )
    coordinator.prepare_reference_stage(_structures(), _bindings())
    bundles = _bundles(ElasticCellGeometry.TRICLINIC)
    al = bundles["al"]
    damaged = tuple(
        task.model_copy(update={"input_text": task.input_text.replace(" xz delta ${deltaxz}", "")})
        if task.mode.value == "xy"
        else task
        for task in al.tasks
    )
    bundles["al"] = al.model_copy(update={"tasks": damaged})

    with pytest.raises(ValueError, match="geometry"):
        coordinator.prepare_strain_stage(
            _relaxed(),
            bundles,
            _bindings(),
            reference_cells=_reference_cells(triclinic=True),
        )

    assert len(calls) == 3


def test_repeated_strain_continue_reuses_frozen_geometry_check(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []

    def prepare(task):  # type: ignore[no-untyped-def]
        calls.append(task.task_id)
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.task_id}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="elastic-repeat",
        prepare_attempt=prepare,
    )
    coordinator.prepare_reference_stage(_structures(), _bindings())
    inputs = (_relaxed(), _bundles(), _bindings())
    first = coordinator.prepare_strain_stage(*inputs, reference_cells=_reference_cells())
    count = len(calls)

    def unexpected_check(*args: object) -> None:
        raise AssertionError("frozen geometry should not be rechecked")

    monkeypatch.setattr(elastic_campaign, "validate_elastic_input_geometry", unexpected_check)
    repeated = coordinator.prepare_strain_stage(*inputs, reference_cells=_reference_cells())
    assert repeated == first
    assert len(calls) == count


def test_interrupted_strain_preparation_reuses_passed_geometry_receipt(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    geometry_calls = 0
    interrupt = True
    original = elastic_campaign.validate_elastic_input_geometry

    def counted(reference_cell, item):  # type: ignore[no-untyped-def]
        nonlocal geometry_calls
        geometry_calls += 1
        return original(reference_cell, item)

    def prepare(task):  # type: ignore[no-untyped-def]
        nonlocal interrupt
        if task.stage is ElasticStage.STRAIN and interrupt:
            interrupt = False
            raise RuntimeError("interrupted after geometry gate")
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.task_id}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    monkeypatch.setattr(elastic_campaign, "validate_elastic_input_geometry", counted)
    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="elastic-interrupted",
        prepare_attempt=prepare,
    )
    coordinator.prepare_reference_stage(_structures(), _bindings())
    inputs = (_relaxed(), _bundles(), _bindings())
    with pytest.raises(RuntimeError, match="interrupted"):
        coordinator.prepare_strain_stage(*inputs, reference_cells=_reference_cells())
    assert geometry_calls == 72

    recovered = coordinator.prepare_strain_stage(*inputs, reference_cells=_reference_cells())
    assert recovered.stage is ElasticStage.STRAIN
    assert geometry_calls == 72


def test_geometry_checker_version_change_invalidates_frozen_strain_request(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    def prepare(task):  # type: ignore[no-untyped-def]
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.task_id}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="elastic-checker-version",
        prepare_attempt=prepare,
    )
    coordinator.prepare_reference_stage(_structures(), _bindings())
    inputs = (_relaxed(), _bundles(), _bindings())
    coordinator.prepare_strain_stage(*inputs, reference_cells=_reference_cells())
    monkeypatch.setattr(elastic_campaign, "ELASTIC_GEOMETRY_CHECKER_VERSION", "elastic-geometry-v2")

    with pytest.raises(ValueError, match="different prepared inputs"):
        coordinator.prepare_strain_stage(*inputs, reference_cells=_reference_cells())


@pytest.mark.parametrize(
    "material_count,magnitudes", [(1, (0.003,)), (2, (0.002, 0.006, 0.012)), (4, (0.004,))]
)
def test_configurable_campaign_freezes_scope_and_recovers_with_stable_order(
    tmp_path,
    material_count,
    magnitudes,
) -> None:  # type: ignore[no-untyped-def]
    artifacts = ResearchArtifactStore(StorageLayout(tmp_path))
    artifacts.write_next("generic", ResearchArtifactType.SUBMISSION, {"kind": "preflight"})
    calls = []

    def prepare(task):  # type: ignore[no-untyped-def]
        calls.append(task.task_id)
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.task_id}",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        artifacts, project_id="generic", prepare_attempt=prepare
    )
    structures = tuple(
        ElasticReferenceStructure(
            material_key=f"cu-phase-{index}",
            material_id=f"source-{index}",
            formula="Cu",
            structure_hash="1" * 64,
        )
        for index in range(material_count)
    )
    limits = ElasticReferenceQualification(max_force_eV_per_A=1e-6, max_iterations=2000)
    reference = coordinator.prepare_reference_stage(structures, _bindings(), qualification=limits)
    assert reference.manifest_version == 2
    assert (
        coordinator.prepare_reference_stage(
            tuple(reversed(structures)), _bindings(), qualification=limits
        )
        == reference
    )
    relaxed = tuple(
        ElasticRelaxedReference(
            material_key=item.material_key,
            relaxed_structure_hash="4" * 64,
            max_force_eV_per_A=2e-7,
            residual_stress_GPa=(0.0,) * 6,
            iterations=1500,
            evaluations=3000,
            converged=True,
        )
        for item in structures
    )
    bundle = build_elastic_inputs(
        binding=_model(),
        state=SimulationStatePoint(elements=("Cu",), temperature_K=0.0, pressure_GPa=0.0),
        parameters=ElasticParameters(strain_magnitudes=magnitudes),
    )
    bundles = {item.material_key: bundle for item in structures}
    cells = {item.material_key: _reference_cells()["al"] for item in structures}
    first = coordinator.prepare_strain_stage(relaxed, bundles, _bindings(), reference_cells=cells)
    assert len(first.task_ids) == material_count * 12 * len(magnitudes)
    call_count = len(calls)
    reordered = {
        key: value.model_copy(update={"tasks": tuple(reversed(value.tasks))})
        for key, value in reversed(tuple(bundles.items()))
    }
    restored = ElasticCampaignCoordinator(artifacts, project_id="generic", prepare_attempt=prepare)
    assert (
        restored.prepare_strain_stage(
            tuple(reversed(relaxed)), reordered, _bindings(), reference_cells=cells
        )
        == first
    )
    assert len(calls) == call_count
    with pytest.raises(ValueError, match="frozen reference material"):
        restored.prepare_strain_stage(relaxed, {}, _bindings(), reference_cells={})
    with pytest.raises(ValueError, match="frozen reference bindings"):
        restored.prepare_strain_stage(
            relaxed,
            bundles,
            _bindings().model_copy(update={"mapping_hash": "9" * 64}),
            reference_cells=cells,
        )


def test_incomplete_method_card_task_matrix_is_rejected_before_preparation(tmp_path) -> None:  # type: ignore[no-untyped-def]
    def prepare(task):  # type: ignore[no-untyped-def]
        assert task.stage is ElasticStage.REFERENCE_RELAX
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id="reference-attempt",
            input_hash=task.input_hash,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        ResearchArtifactStore(StorageLayout(tmp_path)),
        project_id="incomplete",
        prepare_attempt=prepare,
    )
    coordinator.prepare_reference_stage(_structures()[:1], _bindings())
    bundle = _bundles()["al"]
    with pytest.raises(ValueError, match="complete unique signed"):
        coordinator.prepare_strain_stage(
            _relaxed()[:1],
            {"al": bundle.model_copy(update={"tasks": bundle.tasks[:-1]})},
            _bindings(),
            reference_cells={"al": _reference_cells()["al"]},
        )


@pytest.mark.parametrize("missing_stage", [None, "reference_relax", "strain"])
def test_execution_strategy_binds_actual_inputs_and_is_inherited(
    tmp_path,
    missing_stage,
) -> None:  # type: ignore[no-untyped-def]
    artifacts = ResearchArtifactStore(StorageLayout(tmp_path))
    strategy = ExecutionStrategyRequest(mode="sliding_window", max_unfinished=2)

    def prepare(task):  # type: ignore[no-untyped-def]
        return ElasticPreparedAttempt(
            task_id=task.task_id,
            attempt_id=f"attempt-{task.task_id}",
            input_hash=task.input_hash,
            execution_input_hash=None if task.stage.value == missing_stage else "9" * 64,
            static_report_hash="7" * 64,
            preflight_hash="8" * 64,
        )

    coordinator = ElasticCampaignCoordinator(
        artifacts,
        project_id="actual-inputs",
        prepare_attempt=prepare,
        execution_strategy=strategy,
    )
    if missing_stage == "reference_relax":
        with pytest.raises(ValueError, match="actual execution_input_hash"):
            coordinator.prepare_reference_stage(_structures(), _bindings())
        assert artifacts.next_version("actual-inputs", ResearchArtifactType.SUBMISSION) == 1
        return
    reference = coordinator.prepare_reference_stage(_structures(), _bindings())
    artifact = artifacts.read(
        "actual-inputs", ResearchArtifactType.SUBMISSION, reference.manifest_version
    )
    manifest = ElasticStageManifest.model_validate(artifact.content)
    assert all(task.execution_input_hash == "9" * 64 for task in manifest.tasks)
    assert all(task.input_hash != task.execution_input_hash for task in manifest.tasks)
    assert all(
        task.input_hash == attempt.input_hash
        for task, attempt in zip(
            manifest.tasks,
            manifest.attempts,
            strict=True,
        )
    )

    # Recovery does not need the caller to re-declare the frozen strategy.
    restored = ElasticCampaignCoordinator(
        artifacts,
        project_id="actual-inputs",
        prepare_attempt=prepare,
    )
    if missing_stage == "strain":
        with pytest.raises(ValueError, match="actual execution_input_hash"):
            restored.prepare_strain_stage(
                _relaxed(),
                _bundles(),
                _bindings(),
                reference_cells=_reference_cells(),
            )
        assert artifacts.next_version("actual-inputs", ResearchArtifactType.SUBMISSION) == 2
        return
    result = restored.prepare_strain_stage(
        _relaxed(),
        _bundles(),
        _bindings(),
        reference_cells=_reference_cells(),
    )
    artifact = artifacts.read(
        "actual-inputs", ResearchArtifactType.SUBMISSION, result.manifest_version
    )
    strain = ElasticStageManifest.model_validate(artifact.content)
    assert strain.execution_strategy == strategy
    assert all(task.execution_input_hash == "9" * 64 for task in strain.tasks)
    assert (
        restored.prepare_strain_stage(
            _relaxed(),
            _bundles(),
            _bindings(),
            reference_cells=_reference_cells(),
        )
        == result
    )

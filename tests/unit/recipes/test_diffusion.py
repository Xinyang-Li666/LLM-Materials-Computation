from __future__ import annotations

import pytest
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.recipes.diffusion import (
    CellHistorySample,
    DiffusionInputBundle,
    DiffusionParameters,
    DiffusionProtocol,
    EquilibratedCellReceipt,
    FixedCellEquilibrationReceipt,
    ProductionQualification,
    ProductionQualityMetric,
    build_diffusion_inputs,
    build_diffusion_recipe_card,
    qualify_diffusion_production,
    qualify_equilibrated_cell,
    qualify_fixed_cell_equilibration,
)
from llm_materials.recipes.render import SimulationStatePoint
from llm_materials.validation.static import (
    InputRecipeKind,
    StaticValidationRequest,
    validate_lammps_static,
)
from pydantic import ValidationError


def valid_parameters(**overrides: object) -> DiffusionParameters:
    values: dict[str, object] = {
        "protocol": "staged_nve",
        "temperature_K": 900.0,
        "pressure_GPa": 0.0,
        "timestep_ps": 0.001,
        "warmup_steps": 1000,
        "npt_equilibration_steps": 1000,
        "nvt_equilibration_steps": 1000,
        "nve_pre_equilibration_steps": 500,
        "production_steps": 10000,
        "dump_every": 100,
        "thermo_every": 100,
        "tdamp_ps": 0.1,
        "pdamp_ps": 1.0,
        "max_temperature_deviation_K": 25.0,
        "max_pressure_deviation_GPa": 0.5,
        "max_cell_relative_deviation": 0.01,
        "max_nve_energy_drift_eV_per_atom_ps": 0.001,
        "max_temperature_trend_K_per_ns": 10.0,
        "replica_seeds": (1729, 1730, 1731),
    }
    values.update(overrides)
    return DiffusionParameters.model_validate(values)


def test_accepts_both_fixed_cell_production_protocols() -> None:
    nve = valid_parameters()
    nvt = valid_parameters(protocol="staged_nvt", nve_pre_equilibration_steps=0)

    assert nve.protocol is DiffusionProtocol.STAGED_NVE
    assert nve.nve_pre_equilibration_steps > 0
    assert nvt.protocol is DiffusionProtocol.STAGED_NVT
    assert nvt.nve_pre_equilibration_steps == 0


def test_charge_atom_style_is_rendered_explicitly() -> None:
    binding = _binding()
    bundle = build_diffusion_inputs(
        binding=binding,
        state=SimulationStatePoint(elements=("Mg", "Al"), temperature_K=900, pressure_GPa=0),
        parameters=valid_parameters(),
        structure_path="structure.data",
        replica_seed=1729,
        atom_style="charge",
    )
    assert "atom_style charge" in bundle.tasks[0].input_text
    assert "atom_style atomic" not in bundle.tasks[0].input_text


def test_rejects_direct_npt_production_protocol() -> None:
    with pytest.raises(ValidationError):
        valid_parameters(protocol="npt")


@pytest.mark.parametrize(
    "overrides",
    [
        {"temperature_K": 0.0},
        {"timestep_ps": 0.0},
        {"production_steps": 0},
        {"dump_every": 0},
        {"replica_seeds": (1729, 1729)},
        {"tdamp_ps": 0.0},
        {"max_cell_relative_deviation": 0.0},
    ],
)
def test_rejects_invalid_temperature_steps_and_physical_tolerances(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        valid_parameters(**overrides)


def test_rejects_nve_pre_equilibration_on_staged_nvt_protocol() -> None:
    with pytest.raises(ValidationError):
        valid_parameters(protocol="staged_nvt", nve_pre_equilibration_steps=500)


def test_equilibrated_cell_receipt_binds_window_and_rejects_volume_trend() -> None:
    samples = tuple(
        CellHistorySample(
            step=index * 100,
            cell=tuple(
                tuple(value * (1 + 0.002 * index) for value in row)
                for row in ((10.0, 0.0, 0.0), (1.0, 10.0, 0.0), (0.5, 0.3, 10.0))
            ),
            lower_bounds_A=(0.0, 0.0, 0.0),
            temperature_K=900.0,
            pressure_GPa=0.0,
            volume_A3=1000.0 * (1 + 0.002 * index) ** 3,
        )
        for index in range(8)
    )

    receipt = qualify_equilibrated_cell(
        samples,
        parent_task_id="npt-equilibration",
        parent_attempt_id="attempt-1",
        source_hash="a" * 64,
        parameters=valid_parameters(),
    )

    assert receipt.window_start_step == 0
    assert receipt.window_end_step == 700
    assert not receipt.qualified
    assert "VOLUME_TREND_NOT_STABLE" in receipt.failure_codes


def test_production_qualification_requires_protocol_specific_diagnostics() -> None:
    parameters = valid_parameters()

    missing_nve_drift = qualify_diffusion_production(
        protocol=DiffusionProtocol.STAGED_NVE,
        source_hash="b" * 64,
        cell_max_relative_deviation=0.0,
        temperature_mean_K=900.0,
        pressure_mean_GPa=0.0,
        temperature_trend_K_per_ns=0.0,
        parameters=parameters,
    )
    stable_nve = qualify_diffusion_production(
        protocol=DiffusionProtocol.STAGED_NVE,
        source_hash="c" * 64,
        cell_max_relative_deviation=0.0,
        temperature_mean_K=900.0,
        pressure_mean_GPa=0.0,
        temperature_trend_K_per_ns=0.0,
        parameters=parameters,
        nve_energy_drift_eV_per_atom_ps=0.0001,
    )

    assert not missing_nve_drift.qualified
    assert "NVE_ENERGY_DRIFT_MISSING" in missing_nve_drift.failure_codes
    assert stable_nve.qualified


def test_nvt_qualification_records_missing_thermostat_identity() -> None:
    result = qualify_diffusion_production(
        protocol=DiffusionProtocol.STAGED_NVT,
        source_hash="d" * 64,
        cell_max_relative_deviation=0.0,
        temperature_mean_K=900.0,
        pressure_mean_GPa=0.0,
        temperature_trend_K_per_ns=0.0,
        parameters=valid_parameters(protocol="staged_nvt", nve_pre_equilibration_steps=0),
    )

    assert not result.qualified
    assert "NVT_THERMOSTAT_IDENTITY_MISSING" in result.failure_codes


def test_production_qualification_contract_rejects_false_pass() -> None:
    with pytest.raises(ValidationError):
        ProductionQualification(
            protocol="staged_nve",
            source_hash="e" * 64,
            cell_max_relative_deviation=0.0,
            metrics=(
                ProductionQualityMetric(
                    metric="energy_drift",
                    observed=1.0,
                    tolerance=0.01,
                    passed=False,
                ),
            ),
            phase_evidence_ref=None,
            qualified=True,
            failure_codes=(),
        )


def test_recipe_card_records_both_protocols_and_fixed_cell_scope() -> None:
    card = build_diffusion_recipe_card(valid_parameters())

    assert card.recipe_id == "atomic-self-diffusion-msd"
    assert card.property_kind.value == "diffusion"
    assert "fixed during production" in str(card.analysis_contract).lower()
    card.assert_integrity()


def _binding() -> DPModelBinding:
    return DPModelBinding(
        model_contract_id="diffusion-test-model",
        model_ref="models/test/alloy.pb",
        model_hash="f" * 64,
        model_format="deepmd",
        type_map={"Mg": 0, "Al": 1},
        lammps_type_ids={"Mg": 1, "Al": 2},
        atomic_masses={"Mg": 24.305, "Al": 26.9815385},
        pair_style="deepmd ../models/test/alloy.pb",
        pair_coeff="* * Mg Al",
        supported_computes=("energy", "force", "virial"),
        software_constraints=("LAMMPS",),
        temperature_range_K=(0.0, 2000.0),
        pressure_range_GPa=(-5.0, 5.0),
    )


def test_input_builder_preserves_sparse_lammps_types_and_only_prepares_npt() -> None:
    bundle = build_diffusion_inputs(
        binding=_binding(),
        state=SimulationStatePoint(elements=("Mg", "Al"), temperature_K=900.0, pressure_GPa=0.0),
        parameters=valid_parameters(),
        structure_path="structure.data",
    )

    assert isinstance(bundle, DiffusionInputBundle)
    assert not bundle.production_ready
    assert [task.stage for task in bundle.tasks] == ["npt_equilibration"]
    assert "mass 1 24.305" in bundle.tasks[0].potential_mod
    assert "mass 2 26.9815" in bundle.tasks[0].potential_mod
    assert "fix equil all npt" in bundle.tasks[0].input_text
    assert "fix nve" not in bundle.tasks[0].input_text
    assert "fix warmup all nvt" in bundle.tasks[0].input_text


def test_generated_npt_input_passes_existing_static_lammps_validation() -> None:
    task = build_diffusion_inputs(
        binding=_binding(),
        state=SimulationStatePoint(elements=("Mg", "Al"), temperature_K=900.0, pressure_GPa=0.0),
        parameters=valid_parameters(),
        structure_path="structure.data",
    ).tasks[0]
    report = validate_lammps_static(
        StaticValidationRequest(
            entrypoint="in.lammps",
            files={
                "in.lammps": task.input_text,
                "potential.mod": task.potential_mod,
                "structure.data": "LAMMPS data file fixture",
            },
            expected_lammps_type_ids={"Mg": 1, "Al": 2},
            allowed_external_paths=("../models/test/alloy.pb",),
            recipe_kind=InputRecipeKind.DIFFUSION_NPT,
        )
    )
    assert report.can_generate_preflight, [
        (issue.code, issue.message) for issue in report.issues if issue.severity == "error"
    ]


def test_qualified_npt_receipt_prepares_fixed_cell_nvt_before_production() -> None:
    cell = ((10.0, 0.0, 0.0), (1.0, 10.0, 0.0), (0.5, 0.3, 10.0))
    parameters = valid_parameters()
    cell_receipt = EquilibratedCellReceipt(
        parent_task_id="diffusion-npt-1729",
        parent_attempt_id="attempt-npt",
        source_hash="a" * 64,
        window_start_step=100,
        window_end_step=800,
        mean_cell=cell,
        lower_bounds_A=(0.0, 0.0, 0.0),
        mean_temperature_K=900.0,
        mean_pressure_GPa=0.0,
        relative_cell_spread=0.001,
        qualified=True,
        failure_codes=(),
    )
    samples = tuple(
        CellHistorySample(
            step=step,
            cell=cell,
            lower_bounds_A=(0.0, 0.0, 0.0),
            temperature_K=900.0,
            pressure_GPa=0.0,
            volume_A3=1000.0,
        )
        for step in (0, 100, 200, 300, 400)
    )
    fixed = qualify_fixed_cell_equilibration(
        samples,
        parent_task_id="diffusion-fixed-cell-1729",
        parent_attempt_id="attempt-fixed",
        replica_seed=1729,
        source_hash="b" * 64,
        restart_path="fixed-cell.restart",
        cell_receipt=cell_receipt,
        parameters=parameters,
    )
    assert fixed.qualified
    prepared = build_diffusion_inputs(
        binding=_binding(),
        state=SimulationStatePoint(elements=("Mg", "Al"), temperature_K=900.0, pressure_GPa=0.0),
        parameters=parameters,
        structure_path="structure.data",
        replica_seed=1729,
        cell_receipt=cell_receipt,
    )
    assert prepared.tasks[0].stage == "fixed_cell_equilibration"
    assert "change_box all triclinic" in prepared.tasks[0].input_text
    assert "read_restart npt.final.restart" in prepared.tasks[0].input_text
    assert "velocity all create" not in prepared.tasks[0].input_text
    assert "fix equil all nvt" in prepared.tasks[0].input_text
    assert not prepared.production_ready


def test_production_requires_qualified_same_replica_fixed_cell_restart() -> None:
    params = valid_parameters()
    cell = ((10.0, 0.0, 0.0), (1.0, 10.0, 0.0), (0.5, 0.3, 10.0))
    cell_receipt = EquilibratedCellReceipt(
        parent_task_id="diffusion-npt-1729",
        parent_attempt_id="attempt-npt",
        source_hash="a" * 64,
        window_start_step=100,
        window_end_step=800,
        mean_cell=cell,
        lower_bounds_A=(0.0, 0.0, 0.0),
        mean_temperature_K=900.0,
        mean_pressure_GPa=0.0,
        relative_cell_spread=0.001,
        qualified=True,
        failure_codes=(),
    )
    fixed_receipt = FixedCellEquilibrationReceipt(
        parent_task_id="diffusion-fixed-cell-1729",
        parent_attempt_id="attempt-fixed",
        replica_seed=1729,
        source_hash="b" * 64,
        restart_path="fixed-cell.restart",
        mean_cell=cell,
        mean_temperature_K=900.0,
        max_cell_relative_deviation=0.001,
        temperature_trend_K_per_ns=0.1,
        qualified=True,
        failure_codes=(),
    )
    bundle = build_diffusion_inputs(
        binding=_binding(),
        state=SimulationStatePoint(elements=("Mg", "Al"), temperature_K=900.0, pressure_GPa=0.0),
        parameters=params,
        structure_path="structure.data",
        replica_seed=1729,
        cell_receipt=cell_receipt,
        fixed_cell_receipt=fixed_receipt,
    )
    assert bundle.production_ready
    assert "read_restart fixed-cell.restart" in bundle.tasks[0].input_text
    assert bundle.tasks[0].input_files == ("fixed-cell.restart",)

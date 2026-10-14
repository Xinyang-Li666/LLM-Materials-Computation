from __future__ import annotations

import pytest
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.recipes.elastic import (
    ElasticCellGeometry,
    ElasticParameters,
    InternalRelaxation,
    VoigtMode,
    assess_elastic_output_geometry,
    build_elastic_inputs,
    build_elastic_recipe_card,
    pressure_bar_to_stress_gpa,
    read_lammps_data_cell,
    validate_elastic_cell_change,
    validate_elastic_input_geometry,
)
from llm_materials.recipes.render import SimulationStatePoint


def binding() -> DPModelBinding:
    return DPModelBinding(
        model_contract_id="dp-hfc-v1",
        model_ref="models/dp-hfc-v1/HEMC_R_c.pb",
        model_hash="a" * 64,
        model_format="deepmd",
        type_map={"Hf": 0, "C": 1},
        lammps_type_ids={"Hf": 1, "C": 2},
        atomic_masses={"Hf": 178.49, "C": 12.011},
        pair_style="deepmd ../HEMC_R_c.pb",
        pair_coeff="* *",
        supported_computes=("energy", "force", "virial"),
        software_constraints=("LAMMPS with DeePMD-kit",),
        temperature_range_K=(0.0, 4000.0),
        pressure_range_GPa=(-1.0, 20.0),
    )


def state(pressure_GPa: float = 0.0) -> SimulationStatePoint:
    return SimulationStatePoint(
        elements=("Hf", "C"),
        temperature_K=0.0,
        pressure_GPa=pressure_GPa,
    )


def test_default_expansion_has_six_voigt_modes_and_24_tasks() -> None:
    bundle = build_elastic_inputs(binding=binding(), state=state())

    assert tuple(VoigtMode) == (
        VoigtMode.XX,
        VoigtMode.YY,
        VoigtMode.ZZ,
        VoigtMode.YZ,
        VoigtMode.XZ,
        VoigtMode.XY,
    )
    assert len(bundle.tasks) == 24
    assert {(task.mode, task.engineering_strain) for task in bundle.tasks} == {
        (mode, strain)
        for mode in VoigtMode
        for strain in (-0.01, -0.005, 0.005, 0.01)
    }
    assert len({task.task_id for task in bundle.tasks}) == 24


def test_engineering_shear_is_half_in_symmetric_strain_tensor() -> None:
    bundle = build_elastic_inputs(binding=binding(), state=state())
    task = next(
        item
        for item in bundle.tasks
        if item.mode is VoigtMode.YZ and item.engineering_strain == 0.01
    )

    assert task.strain_tensor == (
        (0.0, 0.0, 0.0),
        (0.0, 0.0, 0.005),
        (0.0, 0.005, 0.0),
    )
    assert bundle.analysis_contract.voigt_order == ("xx", "yy", "zz", "yz", "xz", "xy")
    assert bundle.analysis_contract.shear_convention == "engineering"


def test_relaxed_ion_fixes_deformed_cell_and_only_minimizes_atoms() -> None:
    bundle = build_elastic_inputs(binding=binding(), state=state())
    task = next(item for item in bundle.tasks if item.mode is VoigtMode.XX)

    assert task.input_text.index("change_box") < task.input_text.index("minimize")
    assert "minimize 0 1e-10 1000 10000" in task.input_text
    assert "box/relax" not in task.input_text
    assert task.internal_relaxation is InternalRelaxation.RELAXED_ION
    assert task.input_text.index("write_data deformed.data") < task.input_text.index("minimize")
    assert "deformed.data" in task.expected_outputs


def test_clamped_ion_skips_internal_minimization() -> None:
    bundle = build_elastic_inputs(
        binding=binding(),
        state=state(),
        parameters=ElasticParameters(internal_relaxation="clamped_ion"),
    )

    assert all("minimize" not in task.input_text for task in bundle.tasks)
    assert all("run 0 post no" in task.input_text for task in bundle.tasks)
    assert all(task.internal_relaxation is InternalRelaxation.CLAMPED_ION for task in bundle.tasks)


def test_reference_cell_relaxation_is_geometry_specific() -> None:
    orthogonal = build_elastic_inputs(
        binding=binding(),
        state=state(),
        parameters=ElasticParameters(cell_geometry="orthogonal"),
    )
    triclinic = build_elastic_inputs(
        binding=binding(),
        state=state(),
        parameters=ElasticParameters(cell_geometry="triclinic"),
    )

    assert "box/relax aniso 0" in orthogonal.reference_input.input_text
    assert "box/relax tri" not in orthogonal.reference_input.input_text
    assert "box/relax tri 0" in triclinic.reference_input.input_text


def test_shear_converts_orthogonal_box_before_dump_but_not_triclinic_box() -> None:
    orthogonal = build_elastic_inputs(
        binding=binding(),
        state=state(),
        parameters=ElasticParameters(cell_geometry=ElasticCellGeometry.ORTHOGONAL),
    )
    triclinic = build_elastic_inputs(
        binding=binding(),
        state=state(),
        parameters=ElasticParameters(cell_geometry=ElasticCellGeometry.TRICLINIC),
    )
    orthogonal_xy = next(task for task in orthogonal.tasks if task.mode is VoigtMode.XY)
    triclinic_xx = next(task for task in triclinic.tasks if task.mode is VoigtMode.XX)

    conversion_position = orthogonal_xy.input_text.index("change_box all triclinic")
    dump_position = orthogonal_xy.input_text.index("dump trajectory")
    assert conversion_position < dump_position
    assert "change_box all xy delta ${delta} remap units box" in orthogonal_xy.input_text
    assert "xy delta ${deltaxy}" in triclinic_xx.input_text
    assert "xz delta ${deltaxz}" in triclinic_xx.input_text


def test_triclinic_xy_geometry_rejects_unlabelled_xz_shear() -> None:
    reference = ((4.0, 0.4, 0.2), (0.0, 5.0, 0.6), (0.0, 0.0, 6.0))
    target = ((0.0, 0.005, 0.0), (0.005, 0.0, 0.0), (0.0, 0.0, 0.0))
    wrong = ((4.0, 0.45, 0.2), (0.0, 5.0, 0.6), (0.0, 0.0, 6.0))
    corrected = ((4.0, 0.45, 0.206), (0.0, 5.0, 0.6), (0.0, 0.0, 6.0))

    rejected = validate_elastic_cell_change(reference, wrong, target)
    accepted = validate_elastic_cell_change(reference, corrected, target)

    assert not rejected.passed
    assert "xz" in rejected.failed_components
    assert accepted.passed


@pytest.mark.parametrize(
    ("geometry", "reference"),
    [
        (ElasticCellGeometry.ORTHOGONAL, ((4.0, 0.0, 0.0), (0.0, 5.0, 0.0), (0.0, 0.0, 6.0))),
        (ElasticCellGeometry.TRICLINIC, ((4.0, 0.4, 0.2), (0.0, 5.0, 0.6), (0.0, 0.0, 6.0))),
    ],
)
def test_all_signed_elastic_inputs_match_actual_cell_geometry(
    geometry: ElasticCellGeometry,
    reference: tuple[tuple[float, float, float], ...],
) -> None:
    bundle = build_elastic_inputs(
        binding=binding(),
        state=state(),
        parameters=ElasticParameters(cell_geometry=geometry),
    )

    checks = [
        validate_elastic_input_geometry(reference, task)
        for task in bundle.tasks
    ]
    assert len(checks) == 24
    assert all(check.passed for check in checks), [
        (task.task_id, check.failed_components)
        for task, check in zip(bundle.tasks, checks, strict=True)
        if not check.passed
    ]


def test_output_cell_separates_invalid_input_from_missing_evidence(tmp_path) -> None:  # type: ignore[no-untyped-def]
    reference = ((4.0, 0.4, 0.2), (0.0, 5.0, 0.6), (0.0, 0.0, 6.0))
    task = next(
        item
        for item in build_elastic_inputs(
            binding=binding(),
            state=state(),
            parameters=ElasticParameters(cell_geometry="triclinic"),
        ).tasks
        if item.mode is VoigtMode.XY and item.engineering_strain == 0.01
    )
    output = tmp_path / "deformed.data"
    assert assess_elastic_output_geometry(reference, task, output).status == "needs_validation"
    output.write_text(
        "LAMMPS data\n4 atoms\n2 atom types\n"
        "0 4 xlo xhi\n0 5 ylo yhi\n0 6 zlo zhi\n"
        "0.45 0.2 0.6 xy xz yz\n",
        encoding="utf-8",
    )
    assert read_lammps_data_cell(output)[0][1] == 0.45
    invalid = assess_elastic_output_geometry(reference, task, output)
    assert invalid.status == "input_invalid"
    assert invalid.check is not None and "xz" in invalid.check.failed_components

    output.write_text(
        "LAMMPS data\n4 atoms\n2 atom types\n"
        "0 4 xlo xhi\n0 5 ylo yhi\n0 6 zlo zhi\n"
        "0.45 0.206 0.6 xy xz yz\n",
        encoding="utf-8",
    )
    assert assess_elastic_output_geometry(reference, task, output).status == "valid"

def test_pressure_conversion_and_residual_stress_contract_are_explicit() -> None:
    bundle = build_elastic_inputs(binding=binding(), state=state())

    assert pressure_bar_to_stress_gpa(10_000.0) == -1.0
    assert bundle.analysis_contract.pressure_to_stress_sign == -1
    assert bundle.analysis_contract.bar_to_GPa == 1.0e-4
    assert bundle.analysis_contract.subtract_reference_stress is True
    assert bundle.reference_input.expected_outputs == (
        "log.lammps",
        "equilibrium.data",
        "reference-stress-bar.dat",
        "reference.restart",
    )


def test_nonzero_pressure_blocks_stability_without_approved_criterion() -> None:
    blocked = build_elastic_inputs(binding=binding(), state=state(1.0))
    allowed = build_elastic_inputs(
        binding=binding(),
        state=state(1.0),
        parameters=ElasticParameters(
            external_pressure_GPa=1.0,
            stability_correction="approved-generalized-Born-criterion-v1",
        ),
    )

    assert blocked.analysis_contract.stability_assessment_allowed is False
    assert "nonzero external pressure" in blocked.analysis_contract.stability_block_reason
    assert allowed.analysis_contract.stability_assessment_allowed is True


def test_recipe_card_records_method_and_analysis_contract() -> None:
    card = build_elastic_recipe_card(ElasticParameters())

    assert card.property_kind == "elastic"
    assert card.recipe_version == 2
    assert card.parameter_values["strain_magnitudes"] == [0.005, 0.01]
    assert [stage.stage_id for stage in card.stages] == [
        "reference-relaxation",
        "finite-strain-stress",
    ]
    assert card.analysis_contract["fit_equation"] == "delta_sigma = C epsilon"
    assert card.analysis_contract["output_tensors"] == ["raw", "symmetrized"]


def test_elastic_generation_requires_energy_force_and_virial() -> None:
    data = binding().model_dump(mode="python")
    data["supported_computes"] = ("energy", "force")
    incomplete = DPModelBinding.model_validate(data)

    with pytest.raises(ValueError, match="virial"):
        build_elastic_inputs(binding=incomplete, state=state())

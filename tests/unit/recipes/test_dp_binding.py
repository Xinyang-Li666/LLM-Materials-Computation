from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from llm_materials.contracts.model import ModelUsageContract
from llm_materials.potentials.dp import DPModelBinding, ModelBindingError
from llm_materials.recipes.render import (
    CommonLammpsSettings,
    SimulationStatePoint,
    render_common_lammps,
)
from pydantic import ValidationError


def model_contract(model_file: Path, **overrides: object) -> ModelUsageContract:
    data: dict[str, object] = {
        "model_id": "dpa-uhc-v1",
        "file_ref": "models/dpa-uhc-v1/HEMC_R_c.pb",
        "file_hash": hashlib.sha256(model_file.read_bytes()).hexdigest(),
        "model_format": "deepmd",
        "type_map": {"Hf": 0, "C": 1, "O": 2},
        "material_scope": ["Hf-C-O systems"],
        "composition_ranges": {
            "Hf": {"minimum": 0.0, "maximum": 1.0},
            "C": {"minimum": 0.0, "maximum": 1.0},
            "O": {"minimum": 0.0, "maximum": 1.0},
        },
        "structure_types": ["bulk", "surface"],
        "temperature_range_K": {"minimum": 300.0, "maximum": 4000.0},
        "pressure_range_GPa": {"minimum": 0.0, "maximum": 20.0},
        "supported_properties": ["energy", "force", "virial"],
        "forbidden_regions": [],
        "known_limitations": ["use only within the declared boundary"],
        "source": "user_provided",
        "citation": "User-provided DPA-1 model.",
        "license": "user-restricted",
        "distribution_policy": "private",
    }
    data.update(overrides)
    return ModelUsageContract.model_validate(data)


@pytest.fixture
def model_file(tmp_path: Path) -> Path:
    path = tmp_path / "HEMC_R_c.pb"
    path.write_bytes(b"test-only-deepmd-model")
    return path


@pytest.fixture
def binding(model_file: Path) -> DPModelBinding:
    return DPModelBinding.from_contract(
        model_contract(model_file),
        model_file,
        atomic_masses={"Hf": 178.49, "C": 12.011, "O": 15.999},
    )


def test_binding_verifies_hash_and_converts_zero_based_type_map(
    binding: DPModelBinding,
) -> None:
    assert binding.model_hash == hashlib.sha256(b"test-only-deepmd-model").hexdigest()
    assert binding.type_map == {"Hf": 0, "C": 1, "O": 2}
    assert binding.lammps_type_ids == {"Hf": 1, "C": 2, "O": 3}
    assert binding.pair_style == "deepmd ../HEMC_R_c.pb"
    assert binding.pair_coeff == "* *"


def test_common_block_uses_include_and_orders_controls(binding: DPModelBinding) -> None:
    generated = render_common_lammps(
        binding=binding,
        state=SimulationStatePoint(
            elements=("Hf", "C", "O"), temperature_K=1200.0, pressure_GPa=0.0
        ),
        settings=CommonLammpsSettings(
            restart_every=5000,
            thermo_every=100,
            dump_every=200,
        ),
    )

    assert generated.potential_mod.splitlines() == [
        "mass 1 178.49",
        "mass 2 12.011",
        "mass 3 15.999",
        "pair_style deepmd ../HEMC_R_c.pb",
        "pair_coeff * *",
    ]
    lines = generated.main_input.splitlines()
    assert lines.index("units metal") < lines.index("read_data structure.data")
    assert lines.index("read_data structure.data") < lines.index("include potential.mod")
    assert "restart 5000 restart.1 restart.2" in lines
    assert "thermo 100" in lines
    assert "dump trajectory all custom 200 trajectory.lammpstrj id type xu yu zu vx vy vz" in lines
    assert "lmp_mpi" not in generated.main_input
    assert generated.expected_outputs == (
        "log.lammps",
        "restart.1",
        "restart.2",
        "trajectory.lammpstrj",
    )
    assert "lammps:pair_style/deepmd" in generated.required_capabilities
    assert "deepmd:model-loading" in generated.required_capabilities


def test_units_lj_is_rejected() -> None:
    with pytest.raises(ValidationError, match="metal"):
        CommonLammpsSettings(units="lj")


def test_missing_required_element_is_rejected(binding: DPModelBinding) -> None:
    with pytest.raises(ModelBindingError, match="not covered"):
        render_common_lammps(
            binding=binding,
            state=SimulationStatePoint(
                elements=("Hf", "N"), temperature_K=1200.0, pressure_GPa=0.0
            ),
        )


def test_noncontiguous_type_map_is_rejected(model_file: Path) -> None:
    contract = model_contract(model_file, type_map={"Hf": 0, "C": 2})

    with pytest.raises(ModelBindingError, match="contiguous and zero-based"):
        DPModelBinding.from_contract(
            contract,
            model_file,
            atomic_masses={"Hf": 178.49, "C": 12.011},
        )


def test_duplicate_type_map_is_rejected_by_contract(model_file: Path) -> None:
    with pytest.raises(ValidationError, match="unique"):
        model_contract(model_file, type_map={"Hf": 0, "C": 0})


def test_model_hash_mismatch_is_rejected(model_file: Path) -> None:
    contract = model_contract(model_file, file_hash="0" * 64)

    with pytest.raises(ModelBindingError, match="hash mismatch"):
        DPModelBinding.from_contract(
            contract,
            model_file,
            atomic_masses={"Hf": 178.49, "C": 12.011, "O": 15.999},
        )


@pytest.mark.parametrize(
    "state",
    [
        SimulationStatePoint(elements=("Hf", "C"), temperature_K=4500.0, pressure_GPa=0.0),
        SimulationStatePoint(elements=("Hf", "C"), temperature_K=1200.0, pressure_GPa=25.0),
    ],
)
def test_state_point_outside_model_boundary_is_rejected(
    binding: DPModelBinding, state: SimulationStatePoint
) -> None:
    with pytest.raises(ModelBindingError, match="outside model range"):
        render_common_lammps(binding=binding, state=state)


def test_masses_must_cover_type_map_exactly(model_file: Path) -> None:
    with pytest.raises(ModelBindingError, match="atomic masses"):
        DPModelBinding.from_contract(
            model_contract(model_file),
            model_file,
            atomic_masses={"Hf": 178.49, "C": 12.011},
        )

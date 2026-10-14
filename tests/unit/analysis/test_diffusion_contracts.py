from __future__ import annotations

import pytest
from llm_materials.analysis.diffusion_models import (
    DiffusionAnalysisParameters,
    TrajectoryContract,
)
from pydantic import ValidationError


def test_trajectory_contract_preserves_sparse_lammps_type_ids_and_unit_identity() -> None:
    contract = TrajectoryContract(
        time_unit="ps",
        length_unit="angstrom",
        timestep_ps=0.002,
        expected_stride_steps=10,
        lammps_type_map={2: "Al", 5: "Mg"},
        masses_amu={"Al": 26.9815385, "Mg": 24.305},
        cell_relative_tolerance=1e-5,
        segment_refs=("artifact://replica-1/production.lammpstrj",),
        segment_hashes={"artifact://replica-1/production.lammpstrj": "a" * 64},
    )
    assert contract.lammps_type_map == {2: "Al", 5: "Mg"}


def test_trajectory_contract_rejects_missing_mass_and_hash_binding() -> None:
    with pytest.raises(ValidationError):
        TrajectoryContract(
            time_unit="ps",
            length_unit="angstrom",
            timestep_ps=0.002,
            expected_stride_steps=10,
            lammps_type_map={2: "Al", 5: "Mg"},
            masses_amu={"Al": 26.9815385},
            cell_relative_tolerance=1e-5,
            segment_refs=("artifact://replica-1/production.lammpstrj",),
            segment_hashes={"artifact://replica-1/production.lammpstrj": "b" * 64},
        )


def test_analysis_window_contract_rejects_nonviable_block_and_lag_relation() -> None:
    with pytest.raises(ValidationError):
        DiffusionAnalysisParameters(
            selection="all",
            maximum_lag_ps=10.0,
            block_length_ps=20.0,
            minimum_blocks=8,
            bootstrap_samples=1000,
            bootstrap_seed=1729,
            maximum_working_memory_bytes=1_000_000,
            window_mode="pre_registered",
            window_start_ps=0.0,
            window_end_ps=100.0,
        )


def test_host_reference_frame_requires_explicit_mapped_host() -> None:
    with pytest.raises(ValidationError, match="host species"):
        DiffusionAnalysisParameters(
            selection="Al",
            reference_frame="host_center_of_mass",
            maximum_lag_ps=1.0,
            block_length_ps=4.0,
            bootstrap_seed=17,
            maximum_working_memory_bytes=1_000_000,
            window_mode="diagnostic_split",
        )

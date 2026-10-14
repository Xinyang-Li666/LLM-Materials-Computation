from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest
from llm_materials.analysis.diffusion import analyze_self_diffusion
from llm_materials.analysis.diffusion_io import load_diffusion_trajectory
from llm_materials.analysis.diffusion_models import DiffusionAnalysisParameters, TrajectoryContract


def _brownian_dump(path: Path, *, seed: int = 1729, diffusion: float = 0.2) -> tuple[str, int]:
    rng = np.random.default_rng(seed)
    dt = 0.001
    positions = np.cumsum(rng.normal(0.0, np.sqrt(2 * diffusion * dt), size=(1200, 3)), axis=0)
    frames = []
    for index, xyz in enumerate(positions):
        frames.append(
            f"""ITEM: TIMESTEP
{index}
ITEM: NUMBER OF ATOMS
1
ITEM: BOX BOUNDS pp pp pp
-1000 1000
-1000 1000
-1000 1000
ITEM: ATOMS id type x y z xu yu zu ix iy iz
1 2 {xyz[0]} {xyz[1]} {xyz[2]} {xyz[0]} {xyz[1]} {xyz[2]} 0 0 0
"""
        )
    data = "".join(frames).encode()
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest(), len(positions)


def test_einstein_msd_recovers_brownian_scale_without_overclaiming_physical_qualification(
    tmp_path: Path,
) -> None:
    path = tmp_path / "brownian.lammpstrj"
    digest, frame_count = _brownian_dump(path)
    reference = "artifact://replica-1/brownian.lammpstrj"
    contract = TrajectoryContract(
        time_unit="ps",
        length_unit="angstrom",
        timestep_ps=0.001,
        expected_stride_steps=1,
        lammps_type_map={2: "Al"},
        masses_amu={"Al": 26.9815385},
        cell_relative_tolerance=1e-5,
        segment_refs=(reference,),
        segment_hashes={reference: digest},
    )
    trajectory = load_diffusion_trajectory((path,), contract, memory_limit_bytes=100_000_000)
    try:
        parameters = DiffusionAnalysisParameters(
            selection="Al",
            maximum_lag_ps=0.1,
            block_length_ps=0.4,
            minimum_blocks=8,
            bootstrap_samples=1000,
            bootstrap_seed=17,
            maximum_working_memory_bytes=100_000_000,
            window_mode="diagnostic_split",
        )
        result = analyze_self_diffusion(trajectory, parameters, qualification=None)
        estimate = result.estimates[0]
        assert result.analysis_status == "PROVISIONAL_RESULT"
        assert result.resource_estimate_bytes > 0
        assert estimate.physical_status == "missing"
        assert estimate.fit_status == "normal_diffusion"
        assert estimate.diffusion_A2_per_ps == pytest.approx(0.2, rel=0.35)
        assert estimate.diffusion_m2_per_s == pytest.approx(estimate.diffusion_A2_per_ps * 1e-8)
        assert estimate.origin_count > 0
        center_of_mass = analyze_self_diffusion(
            trajectory,
            parameters.model_copy(update={"reference_frame": "mass_center_of_mass"}),
            qualification=None,
        )
        assert center_of_mass.analysis_status == "INCONCLUSIVE"
        assert all(item.diffusion_A2_per_ps is None for item in center_of_mass.estimates)
    finally:
        trajectory.universe.trajectory.close()

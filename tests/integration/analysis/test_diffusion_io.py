from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from llm_materials.analysis.diffusion_io import load_diffusion_trajectory
from llm_materials.analysis.diffusion_models import TrajectoryContract


def _write_dump(
    path: Path, steps: tuple[int, ...] = (20, 30), *, change_atom_id: bool = False
) -> str:
    frames = []
    for index, step in enumerate(steps):
        atom_two_id = 3 if change_atom_id and index == 1 else 2
        atom_rows = (
            f"{atom_two_id} 5 2 3 4 14 3 4 1 0 0",
            f"1 2 1 2 3 {1 + 0.1 * index} 2 3 0 0 0",
        )
        if index % 2:
            atom_rows = tuple(reversed(atom_rows))
        frames.append(
            f"""ITEM: TIMESTEP
{step}
ITEM: NUMBER OF ATOMS
2
ITEM: BOX BOUNDS xy xz yz pp pp pp
0 12 1
0 10 0.5
0 10 0.25
ITEM: ATOMS id type x y z xu yu zu ix iy iz
{atom_rows[0]}
{atom_rows[1]}
"""
        )
    data = "".join(frames).encode()
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _contract(path: Path, digest: str) -> TrajectoryContract:
    return TrajectoryContract(
        time_unit="ps",
        length_unit="angstrom",
        timestep_ps=0.002,
        expected_stride_steps=10,
        lammps_type_map={2: "Al", 5: "Mg"},
        masses_amu={"Al": 26.9815385, "Mg": 24.305},
        cell_relative_tolerance=1e-5,
        segment_refs=("artifact://replica/production.lammpstrj",),
        segment_hashes={"artifact://replica/production.lammpstrj": digest},
    )


def test_mdanalysis_load_preserves_sparse_types_unwrapped_coords_cell_and_time(
    tmp_path: Path,
) -> None:
    path = tmp_path / "production.lammpstrj"
    contract = _contract(path, _write_dump(path))

    trajectory = load_diffusion_trajectory((path,), contract, memory_limit_bytes=100_000)
    try:
        assert trajectory.times_ps.tolist() == pytest.approx([0.04, 0.06])
        assert trajectory.lammps_types.tolist() == [2, 5]
        assert trajectory.universe.atoms.masses.tolist() == pytest.approx([26.9815385, 24.305])
        assert trajectory.positions_A[:, 0, 0].tolist() == pytest.approx([1.0, 1.1])
        assert trajectory.positions_A[:, 1, 0].tolist() == pytest.approx([14.0, 14.0])
        assert trajectory.cells_A[0, 1, 0] == pytest.approx(1.0)
        assert trajectory.cells_A[0, 2, 0] == pytest.approx(0.5)
    finally:
        trajectory.universe.trajectory.close()


def test_loader_rejects_hash_mismatch_missing_frame_and_memory_over_budget(tmp_path: Path) -> None:
    path = tmp_path / "production.lammpstrj"
    contract = _contract(path, _write_dump(path))
    with pytest.raises(ValueError, match="hash mismatch"):
        load_diffusion_trajectory(
            (path,),
            contract.model_copy(update={"segment_hashes": {contract.segment_refs[0]: "f" * 64}}),
            memory_limit_bytes=100_000,
        )
    with pytest.raises(MemoryError):
        load_diffusion_trajectory((path,), contract, memory_limit_bytes=1)

    _write_dump(path, (20, 40))
    updated = _contract(path, hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="irregularly spaced"):
        load_diffusion_trajectory((path,), updated, memory_limit_bytes=100_000)

    _write_dump(path, change_atom_id=True)
    changed_ids = _contract(path, hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="atom IDs changed"):
        load_diffusion_trajectory((path,), changed_ids, memory_limit_bytes=100_000)

from __future__ import annotations

import numpy as np
import pytest
from ase import Atoms
from llm_materials.matgen.r2scan_reaction import (
    ReactionRequest,
    decorate_reaction_frame,
    expand_reaction_requests,
    normalize_o2_bonds,
    pair_gas_oxygen,
    partition_reference_frame,
)


def reference_like_fixture() -> tuple[list[str], list[list[float]]]:
    symbols = ["Hf"] * 10 + ["Nb"] * 2 + ["Zr"] * 4 + ["C"] * 10 + ["N"] * 5
    symbols += ["O"]  # lattice oxygen
    symbols += ["O"] * 32  # sixteen gas-phase O2 molecules
    distances = [[10.0 for _ in range(64)] for _ in range(64)]
    for index in range(64):
        distances[index][index] = 0.0
    for index in range(32, 64, 2):
        distances[index][index + 1] = distances[index + 1][index] = 1.23
    return symbols, distances


def test_partition_reference_frame_separates_substrate_and_gas_oxygen() -> None:
    symbols, distances = reference_like_fixture()

    result = partition_reference_frame(symbols, distances)

    assert len(result.metal_indices) == 16
    assert len(result.light_indices) == 16
    assert result.lattice_oxygen_indices == (31,)
    assert len(result.gas_oxygen_indices) == 32
    assert set(result.substrate_indices).isdisjoint(result.gas_oxygen_indices)


def test_partition_reference_frame_fails_when_o2_geometry_is_ambiguous() -> None:
    symbols, distances = reference_like_fixture()
    distances[32][33] = distances[33][32] = 2.1

    with pytest.raises(ValueError, match="gas oxygen"):
        partition_reference_frame(symbols, distances)


def test_partition_reference_frame_fails_on_wrong_sublattice_counts() -> None:
    symbols, distances = reference_like_fixture()
    symbols[0] = "C"

    with pytest.raises(ValueError, match="metal sites"):
        partition_reference_frame(symbols, distances)


def reaction_matrix() -> dict[str, object]:
    return {
        "seed_policy": {"namespace": "r2scan-candidate-v1|reaction-v2"},
        "metal_recipe_expansion": [
            {"kind": "hf_zr_series", "zr_counts": [0, 2, 4, 8, 12, 16]},
            {
                "kind": "single_dopant_series",
                "dopants": ["Ti", "V", "Nb", "Ta", "Cr", "Mo", "W"],
                "dopant_counts": [1, 2, 4],
            },
            {
                "kind": "hf_zr_dopant_series",
                "dopants": ["Ti", "V", "Nb", "Ta", "Cr", "Mo", "W"],
                "dopant": 2,
                "zr": 6,
                "hf": 8,
            },
        ],
        "light_patterns": [
            {"C": 16},
            {"C": 12, "N": 4},
            {"C": 8, "N": 8},
            {"C": 4, "N": 12},
            {"N": 16},
            {"C": 12, "O": 4},
            {"C": 14, "B": 2},
            {"C": 8, "N": 4, "O": 2, "B": 2},
            {"C": 4, "N": 8, "O": 4},
            {"N": 10, "O": 4, "B": 2},
        ],
        "o2_policy": {"bond_length_angstrom": 1.22},
    }


def clean_reaction_fixture() -> Atoms:
    symbols = ["Hf"] * 16 + ["C"] * 15 + ["O"]
    positions = []
    for index in range(32):
        positions.append(
            [
                1.0 + index % 4 * 3.0,
                1.0 + (index // 4) % 4 * 3.0,
                1.0 + index // 16 * 3.0,
            ]
        )
    for molecule in range(16):
        x = 0.8 + molecule % 4 * 3.5
        y = 0.8 + (molecule // 4) % 4 * 3.5
        z = 10.0
        positions.extend(([x, y, z], [x + 1.24, y, z]))
        symbols.extend(("O", "O"))
    return Atoms(symbols=symbols, positions=positions, cell=[16, 16, 16], pbc=True)


def test_expand_reaction_matrix_produces_34_unique_requests() -> None:
    requests = expand_reaction_requests(reaction_matrix())

    assert len(requests) == 34
    assert len({request.request_id for request in requests}) == 34
    assert len({request.seed for request in requests}) == 34
    assert requests[0].metal_counts == {"Hf": 16, "Zr": 0}
    assert requests[-1].metal_counts == {"Hf": 8, "Zr": 6, "W": 2}


def test_pair_and_normalize_o2_uses_one_fixed_bond_length() -> None:
    atoms = clean_reaction_fixture()
    partition = partition_reference_frame(
        atoms.get_chemical_symbols(), atoms.get_all_distances(mic=True)
    )
    pairs = pair_gas_oxygen(atoms.get_all_distances(mic=True), partition.gas_oxygen_indices)

    normalized = normalize_o2_bonds(atoms, pairs, bond_length=1.22)

    assert len(pairs) == 16
    assert all(
        normalized.get_distance(left, right, mic=True) == pytest.approx(1.22, abs=1e-10)
        for left, right in pairs
    )


def test_decorate_reaction_frame_changes_only_substrate_species_and_o2_bonds() -> None:
    atoms = clean_reaction_fixture()
    request = ReactionRequest(
        request_id="zr-n-endmember",
        recipe_index=0,
        light_pattern_index=4,
        seed=42,
        metal_counts={"Hf": 0, "Zr": 16},
        light_counts={"N": 16},
        o2_bond_length=1.22,
    )

    result = decorate_reaction_frame(atoms, request)

    assert result.atoms.get_chemical_formula() == "N16O32Zr16"
    assert len(result.o2_pairs) == 16
    assert np.allclose(result.atoms.cell.array, atoms.cell.array)
    assert np.array_equal(result.atoms.pbc, atoms.pbc)
    assert all(
        result.atoms.get_distance(left, right, mic=True) == pytest.approx(1.22, abs=1e-10)
        for left, right in result.o2_pairs
    )

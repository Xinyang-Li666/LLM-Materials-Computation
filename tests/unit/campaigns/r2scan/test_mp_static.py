from __future__ import annotations

from llm_materials.matgen.r2scan_mp_static import (
    HullStratum,
    MPCandidate,
    exact_stratum_targets,
    select_reserve_candidates,
)


def candidate(index: int, *, n_elements: int, hull: float, chemsys: str) -> MPCandidate:
    return MPCandidate(
        material_id=f"mp-{index}",
        formula=f"F{index}",
        chemsys=chemsys,
        n_elements=n_elements,
        n_sites=4,
        energy_above_hull=hull,
        spacegroup_number=225,
        volume_per_atom=10.0,
    )


def test_exact_stratum_targets_preserve_all_approved_quotas() -> None:
    assert exact_stratum_targets(200) == {
        HullStratum.LOW: 120,
        HullStratum.MID: 60,
        HullStratum.HIGH: 20,
    }
    assert exact_stratum_targets(900) == {
        HullStratum.LOW: 540,
        HullStratum.MID: 270,
        HullStratum.HIGH: 90,
    }


def test_reserve_selection_round_robins_chemical_systems_and_is_stable() -> None:
    values = [
        candidate(i, n_elements=2, hull=0.01, chemsys="C-Hf") for i in range(8)
    ] + [
        candidate(100 + i, n_elements=2, hull=0.01, chemsys="N-Zr") for i in range(8)
    ]

    first = select_reserve_candidates(values, target=8)
    second = select_reserve_candidates(list(reversed(values)), target=8)

    assert [item.material_id for item in first] == [item.material_id for item in second]
    assert {item.chemsys for item in first[:2]} == {"C-Hf", "N-Zr"}
    assert len({item.material_id for item in first}) == 8


def test_candidates_outside_approved_hull_range_are_rejected() -> None:
    assert HullStratum.from_energy(0.05) is HullStratum.LOW
    assert HullStratum.from_energy(0.20) is HullStratum.MID
    assert HullStratum.from_energy(0.50) is HullStratum.HIGH
    assert HullStratum.from_energy(0.500001) is None
    assert HullStratum.from_energy(-0.001) is None

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest
from llm_materials.matgen.r2scan_solid_solution import (
    SolidSolutionRequest,
    decorate_template,
    expand_solid_solution_requests,
)
from pymatgen.core import Lattice, Structure


def approved_matrix() -> dict[str, object]:
    return {
        "seed_policy": {"namespace": "r2scan-candidate-v1|solid-solution-v1"},
        "solid_solution_48atom": {
            "templates": ["fcc_template", "hcp_template", "ph_template"],
            "metal_recipe_expansion": [
                {"kind": "hf_zr_series", "zr_counts": [0, 3, 6, 12, 18, 24]},
                {
                    "kind": "single_dopant_series",
                    "dopants": ["Ti", "V", "Nb", "Ta", "Cr", "Mo", "W"],
                    "dopant_counts": [3, 6],
                },
                {
                    "kind": "hf_zr_dopant_series",
                    "dopants": ["Ti", "V", "Nb", "Ta", "Cr", "Mo", "W"],
                    "dopant_counts": [3, 6],
                    "zr": 9,
                },
                {
                    "kind": "explicit_multimetal",
                    "counts": [
                        {"Hf": 6, "Zr": 6, "Ti": 3, "V": 3, "Nb": 3, "Ta": 3},
                        {"Hf": 6, "Zr": 6, "Cr": 3, "Mo": 3, "W": 3, "Nb": 3},
                        {"Hf": 6, "Zr": 6, "Ti": 3, "Ta": 3, "Cr": 3, "W": 3},
                        {"Hf": 6, "Zr": 6, "V": 3, "Nb": 3, "Mo": 3, "W": 3},
                        {"Hf": 6, "Zr": 12, "W": 6},
                    ],
                },
            ],
            "light_patterns": [
                {"C": 24},
                {"C": 18, "N": 6},
                {"C": 12, "N": 12},
                {"C": 6, "N": 18},
                {"N": 24},
                {"C": 18, "O": 6},
                {"C": 21, "B": 3},
                {"C": 15, "N": 6, "O": 3},
                {"C": 15, "N": 6, "B": 3},
                {"C": 12, "N": 6, "O": 3, "B": 3},
                {"C": 6, "N": 12, "O": 6},
                {"N": 15, "O": 6, "B": 3},
            ],
            "alternate_layout_metal_recipe_indices": [1, 4, 6, 19, 20, 37, 38],
        },
    }


def template() -> Structure:
    coords = []
    for index in range(48):
        x = (index % 4 + 0.25) / 4
        y = ((index // 4) % 4 + 0.25) / 4
        z = (index // 16 + 0.25) / 3
        coords.append([x, y, z])
    return Structure(
        Lattice.cubic(12),
        ["V"] * 24 + ["C"] * 24,
        coords,
    )


def test_expand_approved_matrix_is_exact_and_contains_five_element_example() -> None:
    requests = expand_solid_solution_requests(approved_matrix())

    assert len(requests) == 138
    assert len({request.request_id for request in requests}) == 138
    examples = [
        request
        for request in requests
        if request.metal_counts == {"Hf": 6, "Zr": 12, "W": 6}
        and request.light_counts == {"C": 12, "N": 12}
    ]
    assert len(examples) == 6
    assert Counter(request.template_name for request in examples) == {
        "fcc_template": 2,
        "hcp_template": 2,
        "ph_template": 2,
    }


def test_decorate_template_realizes_counts_deterministically() -> None:
    request = SolidSolutionRequest(
        request_id="five-element",
        template_name="fcc_template",
        template_index=0,
        metal_recipe_index=38,
        light_pattern_index=2,
        layout_index=0,
        seed=1234,
        metal_counts={"Hf": 6, "Zr": 12, "W": 6},
        light_counts={"C": 12, "N": 12},
    )

    first = decorate_template(template(), request)
    second = decorate_template(template(), request)

    assert first == second
    assert first.composition.as_dict() == {
        "Hf": 6.0,
        "Zr": 12.0,
        "W": 6.0,
        "C": 12.0,
        "N": 12.0,
    }
    assert np.isfinite(first.cart_coords).all()


def test_decorate_accepts_zero_count_entries_from_approved_endmembers() -> None:
    request = SolidSolutionRequest(
        request_id="pure-hf-endmember",
        template_name="fcc_template",
        template_index=0,
        metal_recipe_index=0,
        light_pattern_index=0,
        layout_index=0,
        seed=1,
        metal_counts={"Hf": 24, "Zr": 0},
        light_counts={"C": 24},
    )

    generated = decorate_template(template(), request)

    assert generated.composition.as_dict() == {"Hf": 24.0, "C": 24.0}


def test_decorate_rejects_capped_metal_above_six() -> None:
    request = SolidSolutionRequest(
        request_id="invalid",
        template_name="fcc_template",
        template_index=0,
        metal_recipe_index=0,
        light_pattern_index=0,
        layout_index=0,
        seed=1,
        metal_counts={"Hf": 17, "W": 7},
        light_counts={"C": 24},
    )

    with pytest.raises(ValueError, match="W exceeds 6"):
        decorate_template(template(), request)

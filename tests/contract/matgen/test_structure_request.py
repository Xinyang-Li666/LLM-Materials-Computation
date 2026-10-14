from copy import deepcopy

import pytest
from llm_materials.matgen.models import GeneratorKind, StructureRequest
from pydantic import ValidationError


def valid_request() -> dict[str, object]:
    return {
        "request_id": "vacancy-al-001",
        "generator": "vacancy",
        "input_refs": ["artifacts/structures/al-fcc.cif#sha256=abc"],
        "parameters": {"site_index": 0},
        "formats": ["poscar", "cif", "lammps-data"],
        "seed": 42,
        "max_structures": 8,
        "max_atoms": 2000,
        "viewer": True,
    }


def test_request_supports_exactly_ten_upstream_generators() -> None:
    assert {item.value for item in GeneratorKind} == {
        "vacancy",
        "interstitial",
        "doping",
        "solid_solution",
        "surface",
        "grain_boundary",
        "stacking_fault",
        "interface",
        "dislocation",
        "adsorption",
    }
    assert StructureRequest.model_validate(valid_request()).seed == 42


def test_unknown_generator_is_rejected() -> None:
    data = valid_request()
    data["generator"] = "invent_crystal"

    with pytest.raises(ValidationError):
        StructureRequest.model_validate(data)


@pytest.mark.parametrize(
    ("field", "value"),
    [("max_structures", 0), ("max_structures", 101), ("max_atoms", 0), ("max_atoms", 1_000_001)],
)
def test_size_limits_are_enforced(field: str, value: int) -> None:
    data = valid_request()
    data[field] = value

    with pytest.raises(ValidationError):
        StructureRequest.model_validate(data)


def test_empty_or_unknown_output_formats_are_rejected() -> None:
    empty = deepcopy(valid_request())
    empty["formats"] = []
    unknown = deepcopy(valid_request())
    unknown["formats"] = ["xyz"]

    with pytest.raises(ValidationError):
        StructureRequest.model_validate(empty)
    with pytest.raises(ValidationError):
        StructureRequest.model_validate(unknown)


def test_unknown_fields_are_rejected() -> None:
    data = valid_request()
    data["run_shell"] = True

    with pytest.raises(ValidationError, match="run_shell"):
        StructureRequest.model_validate(data)

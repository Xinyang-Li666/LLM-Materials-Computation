import pytest
from llm_materials.analysis.symmetry import (
    ElasticSymmetryParameters,
    project_elastic_tensor,
)
from pymatgen.core import Lattice, Structure

Tensor = tuple[tuple[float, ...], ...]


def cubic_structure() -> Structure:
    return Structure(Lattice.cubic(4.05), ["Al"], [[0.0, 0.0, 0.0]])


def hexagonal_structure() -> Structure:
    return Structure(
        Lattice.hexagonal(3.2, 5.2),
        ["Mg", "Mg"],
        [[1.0 / 3.0, 2.0 / 3.0, 0.25], [2.0 / 3.0, 1.0 / 3.0, 0.75]],
    )


CUBIC: Tensor = (
    (200.0, 120.0, 120.0, 0.0, 0.0, 0.0),
    (120.0, 200.0, 120.0, 0.0, 0.0, 0.0),
    (120.0, 120.0, 200.0, 0.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 80.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 0.0, 80.0, 0.0),
    (0.0, 0.0, 0.0, 0.0, 0.0, 80.0),
)

HEXAGONAL: Tensor = (
    (160.0, 60.0, 50.0, 0.0, 0.0, 0.0),
    (60.0, 160.0, 50.0, 0.0, 0.0, 0.0),
    (50.0, 50.0, 180.0, 0.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 45.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 0.0, 45.0, 0.0),
    (0.0, 0.0, 0.0, 0.0, 0.0, 50.0),
)


def test_cubic_projection_restores_cubic_relations_and_reports_deviation() -> None:
    perturbed = [list(row) for row in CUBIC]
    perturbed[0][0] = 206.0
    perturbed[1][1] = 197.0
    perturbed[2][2] = 201.0
    tensor = tuple(tuple(row) for row in perturbed)

    result = project_elastic_tensor(
        tensor,
        cubic_structure(),
        ElasticSymmetryParameters(required=True),
    )

    projected = result.projected_tensor_GPa
    assert result.crystal_system == "cubic"
    assert projected[0][0] == pytest.approx(projected[1][1])
    assert projected[1][1] == pytest.approx(projected[2][2])
    assert projected[0][1] == pytest.approx(projected[0][2])
    assert projected[0][2] == pytest.approx(projected[1][2])
    assert projected[3][3] == pytest.approx(projected[4][4])
    assert projected[4][4] == pytest.approx(projected[5][5])
    assert result.relative_projection_deviation > 0.0
    assert set(result.independent_constants_GPa) == {"C11", "C12", "C44"}


def test_hexagonal_projection_reports_crystal_identity_and_independent_constants() -> None:
    result = project_elastic_tensor(
        HEXAGONAL,
        hexagonal_structure(),
        ElasticSymmetryParameters(required=True),
    )

    projected = result.projected_tensor_GPa
    assert result.crystal_system == "hexagonal"
    assert result.space_group_number == 194
    assert projected[0][0] == pytest.approx(projected[1][1])
    assert projected[0][2] == pytest.approx(projected[1][2])
    assert projected[3][3] == pytest.approx(projected[4][4])
    assert projected[5][5] == pytest.approx((projected[0][0] - projected[0][1]) / 2.0)
    assert set(result.independent_constants_GPa) == {
        "C11",
        "C12",
        "C13",
        "C33",
        "C44",
    }


def test_already_symmetric_cubic_tensor_has_negligible_projection_deviation() -> None:
    result = project_elastic_tensor(
        CUBIC,
        cubic_structure(),
        ElasticSymmetryParameters(required=True),
    )

    assert result.relative_projection_deviation == pytest.approx(0.0, abs=1.0e-12)
    assert len(result.stiffness_eigenvalues_GPa) == 6

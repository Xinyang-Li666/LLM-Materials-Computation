import numpy as np
import pytest
from pymatgen.core import Lattice, Structure

from llm_matgen.generators.solid_solution import SolidSolutionGenerator, SolidSolutionParams
from llm_matgen.utils.structure import structure_sha256


def parent():
    return Structure(
        Lattice.cubic(4.05), ["Al"] * 4, [[0, 0, 0], [0, 0.5, 0.5], [0.5, 0, 0.5], [0.5, 0.5, 0]]
    )


@pytest.mark.parametrize("repeat", [5, 10])
@pytest.mark.parametrize("fraction", [0.10, 0.17, 0.25])
def test_large_random_solution_retains_host(repeat, fraction):
    original = parent()
    params = SolidSolutionParams(
        target_element="Al",
        substituents={"Al": 1 - fraction, "Cu": fraction},
        seed=7,
        supercell=((repeat, 0, 0), (0, repeat, 0), (0, 0, repeat)),
        max_structures=1,
    )
    result = SolidSolutionGenerator().generate(original, params)
    child = result.generated[0].structure
    size = 4 * repeat**3
    assert len(child) == size
    assert child.composition["Cu"] == round(size * fraction)
    assert child.composition["Al"] == size - round(size * fraction)
    assert np.allclose(child.lattice.matrix, original.lattice.matrix * repeat)
    assert len(original) == 4 and original.composition["Al"] == 4
    assert result.provenance.seed == 7
    assert result.generated[0].record.actual_parameters["counts"]["Cu"] == round(size * fraction)


def test_random_solution_seed_reproducibility():
    params = SolidSolutionParams(
        target_element="Al",
        substituents={"Al": 0.75, "Cu": 0.25},
        seed=7,
        supercell=((3, 0, 0), (0, 3, 0), (0, 0, 3)),
    )
    generator = SolidSolutionGenerator()
    first = generator.generate(parent(), params).generated[0].structure
    repeat = generator.generate(parent(), params).generated[0].structure
    different = (
        generator.generate(parent(), params.model_copy(update={"seed": 8})).generated[0].structure
    )
    assert structure_sha256(first) == structure_sha256(repeat)
    assert structure_sha256(first) != structure_sha256(different)
    assert first.composition == different.composition


def test_sqs_host_retention_stays_unsupported():
    with pytest.raises(ValueError, match="target element"):
        SolidSolutionParams(target_element="Al", substituents={"Al": 0.9, "Cu": 0.1}, method="sqs")


@pytest.mark.parametrize(
    "ratios", [{}, {"Al": -0.1, "Cu": 1.1}, {"Al": 0.9, "Cu": 0.2}, {"Al": float("nan"), "Cu": 0.1}]
)
def test_invalid_composition_rejected(ratios):
    with pytest.raises(ValueError):
        SolidSolutionParams(target_element="Al", substituents=ratios)

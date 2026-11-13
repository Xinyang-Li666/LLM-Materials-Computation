import numpy as np
import pytest
from llm_materials.analysis.local_structure import normalize_local_stress, strain_scalars
from llm_materials.analysis.local_structure_models import LocalStressSource


def source(**changes):
    values = dict(
        kind="lammps_stress_volume",
        unit="bar*angstrom^3",
        contribution="virial",
        columns=["a", "b", "c", "d", "e", "f"],
    )
    return LocalStressSource.model_validate({**values, **changes})


def test_volume_and_sign_units():
    raw = np.array([[10000.0, 20000.0, 30000.0, 0, 0, 0]])
    energy_tensor = np.array([[1.0, 0, 0, 0, 0, 0]])
    assert normalize_local_stress(energy_tensor, np.ones(1), source(unit="eV"))[
        0, 0
    ] == pytest.approx(160.2176634)
    np.testing.assert_allclose(
        normalize_local_stress(raw, np.array([2.0]), source())[0], [0.5, 1, 1.5, 0, 0, 0]
    )
    np.testing.assert_allclose(
        normalize_local_stress(raw, np.array([2.0]), source(kind="configurational_virial"))[0],
        [-0.5, -1, -1.5, 0, 0, 0],
    )
    np.testing.assert_allclose(
        normalize_local_stress(raw, None, source(kind="normalized_stress", unit="bar"))[0],
        [1, 2, 3, 0, 0, 0],
    )


def test_nine_components_must_be_symmetric():
    s = source(
        columns=list("abcdefghi"), order=["xx", "yy", "zz", "xy", "xz", "yz", "yx", "zx", "zy"]
    )
    with pytest.raises(ValueError, match="symmetric"):
        normalize_local_stress(np.array([[0, 0, 0, 1.0, 0, 0, 2.0, 0, 0]]), np.ones(1), s)


def test_invalid_volume_and_formula_conventions():
    with pytest.raises(ValueError, match="volume"):
        normalize_local_stress(np.ones((1, 6)), np.zeros(1), source())
    tensor = np.array([[0.1, -0.1, 0, 0, 0, 0]])
    result = strain_scalars(tensor)
    assert result["equivalent_deviatoric_strain"][0] == pytest.approx(np.sqrt(0.04 / 3))
    assert result["legacy_al_eps_eq"][0] == pytest.approx(np.sqrt(0.03))

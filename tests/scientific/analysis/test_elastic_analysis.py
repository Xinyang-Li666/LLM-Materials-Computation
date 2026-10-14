from collections.abc import Callable
from typing import cast

import pytest
from llm_materials.analysis.elastic import (
    ElasticAnalysisParameters,
    ElasticObservation,
    Vector6,
    analyze_elastic_tensor,
)
from llm_materials.analysis.models import TerminalStatus
from llm_materials.analysis.symmetry import ElasticSymmetryParameters
from pymatgen.core import Lattice, Structure

Tensor = tuple[tuple[float, ...], ...]

ISOTROPIC_C: Tensor = (
    (500.0, 150.0, 150.0, 0.0, 0.0, 0.0),
    (150.0, 500.0, 150.0, 0.0, 0.0, 0.0),
    (150.0, 150.0, 500.0, 0.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 175.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 0.0, 175.0, 0.0),
    (0.0, 0.0, 0.0, 0.0, 0.0, 175.0),
)
RESIDUAL = (1.0, -2.0, 0.5, 0.1, -0.2, 0.3)


def cubic_structure() -> Structure:
    return Structure(Lattice.cubic(4.05), ["Al"], [[0.0, 0.0, 0.0]])


def observations(
    tensor: Tensor = ISOTROPIC_C,
    *,
    perturb: Callable[[int, float, tuple[float, ...]], tuple[float, ...]] | None = None,
) -> tuple[ElasticObservation, ...]:
    result: list[ElasticObservation] = []
    for mode in range(6):
        for strain in (-0.01, -0.005, 0.005, 0.01):
            strain_vector = cast(
                Vector6, tuple(strain if index == mode else 0.0 for index in range(6))
            )
            stress = cast(
                Vector6,
                tuple(
                    RESIDUAL[row]
                    + sum(tensor[row][column] * strain_vector[column] for column in range(6))
                    for row in range(6)
                ),
            )
            if perturb is not None:
                stress = cast(Vector6, perturb(mode, strain, stress))
            result.append(
                ElasticObservation(
                    task_id=f"mode-{mode}-{strain:+.3f}",
                    engineering_strain=strain_vector,
                    stress_GPa=stress,
                )
            )
    return tuple(result)


def test_known_isotropic_tensor_fit_units_moduli_and_stability() -> None:
    result = analyze_elastic_tensor(observations(), ElasticAnalysisParameters())

    assert result.terminal_status is TerminalStatus.VERIFIED_RESULT
    for actual_row, expected_row in zip(result.raw_tensor_GPa, ISOTROPIC_C, strict=True):
        assert actual_row == pytest.approx(expected_row, abs=1.0e-9)
    assert result.residual_stress_GPa == pytest.approx(RESIDUAL, abs=1.0e-10)
    assert result.fit_rmse_GPa == pytest.approx(0.0, abs=1.0e-10)
    assert result.hill_bulk_modulus_GPa == pytest.approx(800.0 / 3.0)
    assert result.hill_shear_modulus_GPa == pytest.approx(175.0)
    assert result.young_modulus_GPa == pytest.approx(430.7692307692308)
    assert result.poisson_ratio == pytest.approx(0.23076923076923078)
    assert result.universal_anisotropy == pytest.approx(0.0, abs=1.0e-10)
    assert min(result.stiffness_eigenvalues_GPa) > 0
    assert result.stability_passed is True
    assert not result.failure_codes


def test_lammps_pressure_conversion_uses_stress_sign_and_bar_to_gpa() -> None:
    item = ElasticObservation.from_lammps_pressure_bar(
        task_id="pressure-sign",
        engineering_strain=(0.01, 0.0, 0.0, 0.0, 0.0, 0.0),
        pressure_bar=(-10_000.0, 20_000.0, 0.0, 0.0, 0.0, 0.0),
    )

    assert item.stress_GPa == pytest.approx((1.0, -2.0, 0.0, 0.0, 0.0, 0.0))


def test_raw_and_symmetrized_tensors_are_both_preserved() -> None:
    nonsymmetric = tuple(tuple(value for value in row) for row in ISOTROPIC_C)
    mutable = [list(row) for row in nonsymmetric]
    mutable[0][1] = 140.0
    mutable[1][0] = 160.0
    tensor = tuple(tuple(row) for row in mutable)

    result = analyze_elastic_tensor(observations(tensor), ElasticAnalysisParameters())

    assert result.raw_tensor_GPa[0][1] == pytest.approx(140.0)
    assert result.raw_tensor_GPa[1][0] == pytest.approx(160.0)
    assert result.symmetrized_tensor_GPa[0][1] == pytest.approx(150.0)
    assert result.symmetrized_tensor_GPa[1][0] == pytest.approx(150.0)


def test_missing_strain_mode_is_inconclusive() -> None:
    incomplete = tuple(item for item in observations() if item.engineering_strain[5] == 0.0)

    result = analyze_elastic_tensor(incomplete, ElasticAnalysisParameters())

    assert result.terminal_status is TerminalStatus.INCONCLUSIVE
    assert "MISSING_STRAIN_MODE" in result.failure_codes
    assert result.raw_tensor_GPa == ()


def test_nonlinearity_and_positive_negative_asymmetry_block_verified_result() -> None:
    def quadratic(mode: int, strain: float, stress: tuple[float, ...]) -> tuple[float, ...]:
        changed = list(stress)
        changed[mode] += 50_000.0 * strain**2
        return tuple(changed)

    result = analyze_elastic_tensor(
        observations(perturb=quadratic),
        ElasticAnalysisParameters(
            max_relative_fit_residual=0.01,
            max_positive_negative_asymmetry=0.01,
        ),
    )

    assert result.terminal_status is TerminalStatus.PROVISIONAL_RESULT
    assert "NONLINEAR_RESPONSE" in result.failure_codes
    assert "POSITIVE_NEGATIVE_ASYMMETRY" in result.failure_codes


def test_mechanical_instability_is_reported_without_verified_moduli() -> None:
    unstable = [list(row) for row in ISOTROPIC_C]
    unstable[5][5] = -10.0
    tensor = tuple(tuple(row) for row in unstable)

    result = analyze_elastic_tensor(observations(tensor), ElasticAnalysisParameters())

    assert result.terminal_status is TerminalStatus.PROVISIONAL_RESULT
    assert result.stability_passed is False
    assert min(result.stiffness_eigenvalues_GPa) < 0
    assert "MECHANICALLY_UNSTABLE" in result.failure_codes
    assert result.hill_bulk_modulus_GPa is None
    assert result.hill_shear_modulus_GPa is None


def test_nonzero_pressure_requires_an_approved_stability_correction() -> None:
    result = analyze_elastic_tensor(
        observations(),
        ElasticAnalysisParameters(external_pressure_GPa=5.0),
    )

    assert result.terminal_status is TerminalStatus.USER_DECISION_REQUIRED
    assert result.stability_passed is None
    assert "STABILITY_CORRECTION_REQUIRED" in result.failure_codes


def test_required_crystal_symmetry_without_structure_is_inconclusive() -> None:
    result = analyze_elastic_tensor(
        observations(),
        ElasticAnalysisParameters(crystal_symmetry=ElasticSymmetryParameters(required=True)),
    )

    assert result.terminal_status is TerminalStatus.INCONCLUSIVE
    assert "CRYSTAL_STRUCTURE_REQUIRED" in result.failure_codes
    assert len(result.raw_tensor_GPa) == 6
    assert result.symmetry_projected_tensor_GPa == ()


def test_crystal_symmetry_preserves_all_three_tensor_levels() -> None:
    nonsymmetric = [list(row) for row in ISOTROPIC_C]
    nonsymmetric[0][1] = 140.0
    nonsymmetric[1][0] = 160.0
    tensor = tuple(tuple(row) for row in nonsymmetric)

    result = analyze_elastic_tensor(
        observations(tensor),
        ElasticAnalysisParameters(crystal_symmetry=ElasticSymmetryParameters(required=True)),
        equilibrium_structure=cubic_structure(),
    )

    assert result.raw_tensor_GPa[0][1] == pytest.approx(140.0)
    assert result.symmetrized_tensor_GPa[0][1] == pytest.approx(150.0)
    assert result.symmetry_projected_tensor_GPa[0][1] == pytest.approx(150.0)
    assert result.crystal_system == "cubic"
    assert set(result.independent_constants_GPa) == {"C11", "C12", "C44"}


def test_crystal_symmetry_deviation_above_threshold_is_provisional() -> None:
    perturbed = [list(row) for row in ISOTROPIC_C]
    perturbed[0][0] = 550.0
    tensor = tuple(tuple(row) for row in perturbed)

    result = analyze_elastic_tensor(
        observations(tensor),
        ElasticAnalysisParameters(
            crystal_symmetry=ElasticSymmetryParameters(
                required=True,
                max_relative_projection_deviation=0.001,
            )
        ),
        equilibrium_structure=cubic_structure(),
    )

    assert result.terminal_status is TerminalStatus.PROVISIONAL_RESULT
    assert result.symmetry_projection_relative_deviation is not None
    assert result.symmetry_projection_relative_deviation > 0.001
    assert "CRYSTAL_SYMMETRY_DEVIATION" in result.failure_codes


def test_projected_tensor_controls_born_stability_and_moduli() -> None:
    unstable = [list(row) for row in ISOTROPIC_C]
    for index in (3, 4, 5):
        unstable[index][index] = -10.0
    tensor = tuple(tuple(row) for row in unstable)

    result = analyze_elastic_tensor(
        observations(tensor),
        ElasticAnalysisParameters(crystal_symmetry=ElasticSymmetryParameters(required=True)),
        equilibrium_structure=cubic_structure(),
    )

    assert result.stability_passed is False
    assert min(result.stiffness_eigenvalues_GPa) < 0.0
    assert "MECHANICALLY_UNSTABLE" in result.failure_codes
    assert result.hill_bulk_modulus_GPa is None
    assert result.hill_shear_modulus_GPa is None


def test_crystal_symmetry_is_opt_in_for_existing_callers() -> None:
    result = analyze_elastic_tensor(observations(), ElasticAnalysisParameters())

    assert result.terminal_status is TerminalStatus.VERIFIED_RESULT
    assert result.crystal_system is None
    assert result.symmetry_projected_tensor_GPa == ()
    assert result.symmetry_projection_relative_deviation is None


def test_only_positive_strains_and_zero_cannot_pass_pair_quality() -> None:
    positive = tuple(item for item in observations() if max(item.engineering_strain) == 0.01)
    zero = ElasticObservation(task_id="zero", engineering_strain=(0.0,) * 6, stress_GPa=RESIDUAL)
    result = analyze_elastic_tensor((*positive, zero), ElasticAnalysisParameters())
    assert result.terminal_status is TerminalStatus.INCONCLUSIVE
    assert result.positive_negative_asymmetry is None
    assert "INCOMPLETE_STRAIN_PAIRS" in result.failure_codes
    assert len(result.raw_tensor_GPa) == 6
    assert len(result.strain_pair_diagnostics) == 6
    assert all(item.negative_task_id is None for item in result.strain_pair_diagnostics)


def test_one_missing_sign_preserves_specific_mode_amplitude_diagnostic() -> None:
    rows = tuple(item for item in observations() if item.task_id != "mode-2--0.005")
    result = analyze_elastic_tensor(rows, ElasticAnalysisParameters())
    assert result.terminal_status is TerminalStatus.INCONCLUSIVE
    missing = [item for item in result.strain_pair_diagnostics if item.asymmetry is None]
    assert len(missing) == 1
    assert missing[0].mode == 2
    assert missing[0].amplitude == 0.005
    assert missing[0].positive_task_id == "mode-2-+0.005"


@pytest.mark.parametrize("duplicate_task", [True, False])
def test_duplicate_observations_are_not_silently_overwritten(duplicate_task: bool) -> None:
    rows = observations()
    extra = rows[0] if duplicate_task else rows[0].model_copy(update={"task_id": "new-id"})
    result = analyze_elastic_tensor((*rows, extra), ElasticAnalysisParameters())
    assert result.terminal_status is TerminalStatus.INCONCLUSIVE
    assert result.failure_codes == (
        "DUPLICATE_TASK_ID" if duplicate_task else "DUPLICATE_STRAIN_POINT",
    )


def test_pair_diagnostics_identify_asymmetric_mode_and_amplitude() -> None:
    rows = list(observations())
    for index, offset in ((0, 0.5), (3, 0.5), (1, -0.5), (2, -0.5)):
        chosen = rows[index]
        rows[index] = chosen.model_copy(
            update={
                "stress_GPa": (chosen.stress_GPa[0] + offset, *chosen.stress_GPa[1:]),
            }
        )
    result = analyze_elastic_tensor(tuple(rows), ElasticAnalysisParameters())
    worst = max(result.strain_pair_diagnostics, key=lambda item: item.asymmetry or 0)
    assert (worst.mode, worst.amplitude) == (0, 0.005)
    assert worst.asymmetry == result.positive_negative_asymmetry

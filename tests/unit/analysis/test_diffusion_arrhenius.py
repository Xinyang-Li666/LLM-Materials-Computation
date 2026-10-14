from __future__ import annotations

import math

import pytest
from llm_materials.analysis.diffusion_arrhenius import ArrheniusPoint, fit_arrhenius
from llm_materials.analysis.diffusion_models import DiffusionEstimate
from pydantic import ValidationError


def _estimate(temperature: float, diffusion: float) -> ArrheniusPoint:
    estimate = DiffusionEstimate(
        species="Al",
        direction="xyz",
        diffusion_A2_per_ps=diffusion,
        diffusion_m2_per_s=diffusion * 1e-8,
        estimate_kind="full_segment",
        window_start_ps=0,
        window_end_ps=100,
        origin_count=100,
        block_count=8,
        standard_error_A2_per_ps=0.01,
        confidence_interval_A2_per_ps=None,
        confidence_target=None,
        confidence_level=None,
        calibration_status="insufficient",
        physical_status="qualified",
        fit_status="normal_diffusion",
        statistical_status="adequate",
        failure_codes=(),
    )
    return ArrheniusPoint(
        temperature_K=temperature,
        phase_id="fcc",
        mechanism_id="vacancy-mediated",
        mechanism_evidence_ref="artifact://phase/evidence",
        estimate=estimate,
    )


def test_arrhenius_requires_three_temperature_points_and_reports_eV() -> None:
    gas_constant_eV = 8.617333262145e-5
    activation = 0.35
    points = tuple(
        _estimate(temp, 0.02 * math.exp(-activation / (gas_constant_eV * temp)))
        for temp in (600.0, 800.0, 1000.0)
    )
    result = fit_arrhenius(points)
    assert result.activation_energy_eV == pytest.approx(activation, rel=1e-9)
    assert result.prefactor_A2_per_ps > 0
    assert result.r_squared == pytest.approx(1.0)
    assert result.confidence_interval_activation_energy_eV is None


def test_arrhenius_rejects_cross_phase_and_unqualified_points() -> None:
    points = (_estimate(600, 0.01), _estimate(800, 0.02), _estimate(1000, 0.03))
    with pytest.raises(ValueError, match="phase"):
        fit_arrhenius((points[0], points[1].model_copy(update={"phase_id": "bcc"}), points[2]))
    with pytest.raises(ValidationError):
        ArrheniusPoint(
            temperature_K=600,
            phase_id="fcc",
            mechanism_id="vacancy-mediated",
            mechanism_evidence_ref="",
            estimate=points[0].estimate,
        )

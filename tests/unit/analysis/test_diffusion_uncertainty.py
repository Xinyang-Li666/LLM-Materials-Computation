from __future__ import annotations

import pytest
from llm_materials.analysis.diffusion_models import DiffusionEstimate
from pydantic import ValidationError


def _estimate(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "species": "Al",
        "direction": "xyz",
        "diffusion_A2_per_ps": 0.2,
        "diffusion_m2_per_s": 2e-9,
        "estimate_kind": "full_segment",
        "window_start_ps": 1.0,
        "window_end_ps": 10.0,
        "origin_count": 100,
        "block_count": 0,
        "standard_error_A2_per_ps": None,
        "confidence_interval_A2_per_ps": None,
        "confidence_target": None,
        "confidence_level": None,
        "calibration_status": "insufficient",
        "physical_status": "qualified",
        "fit_status": "normal_diffusion",
        "statistical_status": "insufficient",
        "failure_codes": (),
    }
    value.update(overrides)
    return value


def test_full_segment_estimate_cannot_inherit_block_mean_interval() -> None:
    with pytest.raises(ValidationError, match="block confidence intervals"):
        DiffusionEstimate(
            **_estimate(
                confidence_interval_A2_per_ps=(0.1, 0.3),
                confidence_target="mean of equal-length block diffusion estimates",
                confidence_level=0.95,
            )
        )


def test_block_mean_interval_binds_its_estimator_target() -> None:
    estimate = DiffusionEstimate(
        **_estimate(
            estimate_kind="block_mean",
            block_count=8,
            standard_error_A2_per_ps=0.02,
            confidence_interval_A2_per_ps=(0.1, 0.3),
            confidence_target="arithmetic mean of equal-length block diffusion estimates",
            confidence_level=0.95,
        )
    )
    assert estimate.estimate_kind == "block_mean"
    with pytest.raises(ValidationError):
        DiffusionEstimate(**_estimate(diffusion_A2_per_ps=-0.2, diffusion_m2_per_s=-2e-9))

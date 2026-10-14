from __future__ import annotations

import pytest
from llm_materials.analysis.diffusion_models import DiffusionEstimate
from llm_materials.analysis.diffusion_replicas import (
    DiffusionReplicaPoint,
    summarize_diffusion_replicas,
)


def _replica(
    replica_id: str, value: float, error: float, **overrides: object
) -> DiffusionReplicaPoint:
    shared_initial_state = bool(overrides.pop("shared_initial_state", False))
    estimate = DiffusionEstimate(
        species="Al",
        direction="xyz",
        diffusion_A2_per_ps=value,
        diffusion_m2_per_s=value * 1e-8,
        estimate_kind="full_segment",
        window_start_ps=1,
        window_end_ps=10,
        origin_count=100,
        block_count=8,
        standard_error_A2_per_ps=error,
        confidence_interval_A2_per_ps=None,
        confidence_target=None,
        confidence_level=None,
        calibration_status="insufficient",
        physical_status="qualified",
        fit_status="normal_diffusion",
        statistical_status="limited",
        failure_codes=(),
    )
    return DiffusionReplicaPoint(
        replica_id=replica_id,
        parent_restart_hash=chr(ord("a") + int(replica_id[-1])) * 64,
        velocity_hash=chr(ord("c") + int(replica_id[-1])) * 64,
        shared_initial_state=shared_initial_state,
        estimate=estimate,
        **overrides,
    )


def test_replica_summary_uses_equal_weighting_despite_different_errors() -> None:
    points = (_replica("r1", 0.1, 0.001), _replica("r2", 0.2, 0.5), _replica("r3", 0.3, 0.2))
    summary = summarize_diffusion_replicas(points)
    assert summary.mean_A2_per_ps == pytest.approx(0.2)
    assert summary.standard_error_A2_per_ps is not None
    assert summary.status == "low_replica_count"
    assert summary.confidence_interval_A2_per_ps is None


def test_shared_or_duplicate_dynamic_initial_states_are_not_independent_replicas() -> None:
    points = (
        _replica("r1", 0.1, 0.1),
        _replica("r2", 0.2, 0.1),
        _replica("r3", 0.3, 0.1, shared_initial_state=True),
    )
    summary = summarize_diffusion_replicas(points)
    assert summary.status == "independence_limited"
    assert "SHARED_INITIAL_STATE" in summary.failure_codes

from __future__ import annotations

import numpy as np
from llm_materials.analysis.transport import analyze_transport
from llm_materials.analysis.transport_models import (
    TransportAnalysisParameters,
    TransportQualification,
    TransportSeries,
    TransportSeriesContract,
)


def setup_data(*, replicas=1, phase="confirmed_applicable", constant=False):
    n = 1000
    c = TransportSeriesContract(
        replica_id="r1",
        segment_id="s1",
        source_hash="a" * 64,
        initial_state_hash="b" * 64,
        properties=("shear_viscosity",),
        expected_samples=n,
        sample_every=1,
        timestep_ps=0.01,
        first_step=1,
        atom_count=10,
    )
    values = np.zeros((n, 3)) if constant else np.random.default_rng(21).normal(size=(n, 3))
    s = TransportSeries(
        contract=c,
        times_ps=tuple(np.arange(1, n + 1) * 0.01),
        heat_current=None,
        shear_pressure=tuple(map(tuple, values)),
        temperature_K=(300.0,) * n,
        energy_eV=(-10.0,) * n,
        volume_A3=(1000.0,) * n,
        pressure_bar=(0.0,) * n,
    )
    p = TransportAnalysisParameters(
        property_kind="shear_viscosity",
        replicas=replicas,
        max_lag=20,
        window_start=5,
        window_stop=10,
        adjacent_start=10,
        adjacent_stop=15,
        absolute_tolerance_SI=1.0,
        relative_tolerance=0.1,
        minimum_pairs=10,
        block_length=200,
        minimum_blocks=3,
        replica_absolute_tolerance_SI=1.0,
        replica_relative_tolerance=0.1,
        max_replica_temperature_spread_K=1,
        target_temperature_K=300,
        target_pressure_bar=0,
        max_temperature_deviation_K=2,
        max_pressure_deviation_bar=1,
        max_energy_drift_eV_per_atom_ps=0.01,
        max_volume_relative_deviation=0.001,
        memory_budget_bytes=10_000_000,
    )
    q = TransportQualification(
        source_hash="a" * 64,
        model_hash="c" * 64,
        recipe_hash="d" * 64,
        fixed_cell_evidence_hash="e" * 64,
        cell_qualified=True,
        phase_review=phase,
        reviewer=None if phase == "unchecked" else "user",
        timestep_evidence_hash="f" * 64,
        sampling_evidence_hash="f" * 64,
    )
    return s, p, q


def test_manual_review_and_complete_replicas_are_required():
    s, p, q = setup_data()
    result = analyze_transport((s,), p, (q,))
    assert result["formal_summary"] is not None
    assert result["formal_summary"]["mean_standard_error"] is None
    s, p, q = setup_data(phase="unchecked")
    result = analyze_transport((s,), p, (q,))
    assert result["formal_summary"] is None
    assert "PHASE_REVIEW_REQUIRED" in result["failure_codes"]
    s, p, q = setup_data(replicas=5)
    result = analyze_transport((s,), p, (q,))
    assert "INCOMPLETE_REPLICAS" in result["failure_codes"]


def test_constant_zero_signal_is_not_a_verified_zero_transport():
    s, p, q = setup_data(constant=True)
    result = analyze_transport((s,), p, (q,))
    assert result["formal_summary"] is None
    assert "INSUFFICIENT_FLUCTUATIONS" in result["failure_codes"]


def test_physical_failure_keeps_diagnostic_curve():
    s, p, q = setup_data(phase="phase_changed_or_inapplicable")
    result = analyze_transport((s,), p, (q,))
    assert result["formal_summary"] is None
    assert result["replicas"][0]["integral"]
    assert "PHASE_INAPPLICABLE" in result["failure_codes"]

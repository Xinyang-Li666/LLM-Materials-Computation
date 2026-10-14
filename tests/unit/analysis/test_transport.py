from __future__ import annotations

import numpy as np
import pytest
from llm_materials.analysis.transport import (
    correlate_channels,
    integrate_channels,
    summarize_replicas,
)


def test_fft_matches_direct_sum_without_wraparound():
    data = np.random.default_rng(32).normal(size=(41, 3))
    centered = data - data.mean(axis=0)
    expected = np.stack(
        [np.sum(centered[: 41 - k] * centered[k:], axis=0) / (41 - k) for k in range(12)]
    )
    np.testing.assert_allclose(correlate_channels(data, 11), expected, atol=1e-14)


def test_block_uses_global_mean_and_no_cross_boundary_pairs():
    data = np.arange(60, dtype=float).reshape(20, 3)
    block = data[:10]
    mean = data.mean(axis=0)
    expected = np.stack(
        [np.mean((block[: 10 - k] - mean) * (block[k:] - mean), axis=0) for k in range(4)]
    )
    np.testing.assert_allclose(correlate_channels(block, 3, mean=mean), expected)


def test_metal_to_si_factors_and_density_equivalence():
    correlation = np.ones((11, 3))
    k = integrate_channels(correlation, 0.1, 1000, 300, "thermal_conductivity")
    current_SI = 1.602176634e-19 * 1e-10 / 1e-12  # one eV A/ps
    duration_s = 1e-12  # integral of unit correlation over 1 ps
    volume_m3 = 1000 * (1e-10)**3
    expected_k = current_SI**2 * duration_s / (volume_m3 * 1.380649e-23 * 300**2)
    np.testing.assert_allclose(k[-1], expected_k)
    density = integrate_channels(
        correlation / 1000**2, 0.1, 1000, 300, "thermal_conductivity", current_definition="density"
    )
    np.testing.assert_allclose(k, density)
    eta = integrate_channels(correlation, 0.1, 1000, 300, "shear_viscosity")
    np.testing.assert_allclose(eta[-1], 1000 * 1e-32 / (1.380649e-23 * 300))


def test_replica_mean_error_preserves_channel_covariance():
    summary = summarize_replicas(np.array([[1, 1, 1], [3, 3, 3]], dtype=float))
    assert summary["mean"] == 2
    assert summary["mean_standard_error"] == pytest.approx(1)
    single = summarize_replicas(np.array([[1, 2, 3]], dtype=float))
    assert single["mean"] == 2
    assert single["mean_standard_error"] is None


@pytest.mark.parametrize("bad", [np.ones((1, 3)), np.full((8, 3), np.nan)])
def test_invalid_series_rejected(bad):
    with pytest.raises(ValueError):
        correlate_channels(bad, 3)

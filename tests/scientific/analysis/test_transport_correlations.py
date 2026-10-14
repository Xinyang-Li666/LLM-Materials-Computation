from __future__ import annotations

import numpy as np
from llm_materials.analysis.transport import correlate_channels
from scipy.integrate import trapezoid
from scipy.signal import lfilter


def test_finite_cutoff_integral_for_independent_correlated_processes():
    rho, max_lag, length = 0.8, 20, 8192
    estimates = []
    for seed in range(24):
        noise = np.random.default_rng(seed).normal(size=(length + 100, 3)) * np.sqrt(1 - rho**2)
        stationary = lfilter([1.0], [1.0, -rho], noise, axis=0)[100:]
        estimates.append(trapezoid(correlate_channels(stationary, max_lag), dx=1.0, axis=0))
    expected = trapezoid(rho ** np.arange(max_lag + 1), dx=1.0)
    np.testing.assert_allclose(np.mean(estimates, axis=0), expected, rtol=0.12)


def test_cutoff_bias_is_not_removed_by_adding_replicas():
    rho = 0.95
    finite = trapezoid(rho ** np.arange(6), dx=1.0)
    infinite = 0.5 + rho / (1 - rho)
    assert finite < infinite / 3

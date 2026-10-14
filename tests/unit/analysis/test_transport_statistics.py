from __future__ import annotations

import numpy as np
from llm_materials.analysis.transport_statistics import evaluate_plateau


def test_plateau_checks_sample_support_and_absolute_tolerance():
    curve = np.ones((20, 3))
    rules = dict(
        start=5,
        stop=10,
        adjacent_start=10,
        adjacent_stop=15,
        abs_tol=0.05,
        rel_tol=0.1,
        minimum_pairs=10,
    )
    assert evaluate_plateau(curve, np.arange(100, 80, -1), **rules)["passed"]
    assert not evaluate_plateau(curve, np.arange(20, 0, -1), **rules)["passed"]
    assert evaluate_plateau(curve * 0, np.arange(100, 80, -1), **rules)["passed"]


def test_drift_and_false_adjacent_plateau_are_detected():
    rules = dict(
        start=3,
        stop=8,
        adjacent_start=8,
        adjacent_stop=13,
        abs_tol=0.01,
        rel_tol=0.01,
        minimum_pairs=10,
    )
    curve = np.repeat(np.arange(20)[:, None] * 0.2, 3, axis=1)
    assert not evaluate_plateau(curve, np.arange(100, 80, -1), **rules)["passed"]


def test_large_oscillation_fails_even_when_adjacent_window_mean_matches():
    rules = dict(
        start=2,
        stop=8,
        adjacent_start=8,
        adjacent_stop=14,
        abs_tol=0.1,
        rel_tol=0.05,
        minimum_pairs=1,
    )
    curve = np.zeros((18, 3))
    curve[2:8, :] = np.tile([0.0, 1.0], 3)[:, None]
    curve[8:14, :] = np.array([0.0, 1.0, 1.0, 0.0, 0.0, 1.0])[:, None]
    out = evaluate_plateau(curve, np.full(18, 100), **rules)
    assert np.allclose(out["adjacent_difference"], 0)
    assert not out["passed"]
    assert not all(out["channels_passed"])

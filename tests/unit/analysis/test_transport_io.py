from __future__ import annotations

import hashlib

import numpy as np
import pytest
from llm_materials.analysis.transport_io import load_transport_series
from llm_materials.analysis.transport_models import TransportSeriesContract, transport_sampling_axis


def fixture_file(tmp_path, *, gap=False):
    path = tmp_path / "transport.dat"
    rows = np.zeros((10, 14))
    rows[:, 0] = np.arange(1, 11) * 10
    if gap:
        rows[5:, 0] += 10
    rows[:, 1:10] = np.random.default_rng(1).normal(size=(10, 9))
    rows[:, 10] = 900
    rows[:, 11] = -100
    rows[:, 12] = 1000
    np.savetxt(path, rows, fmt="%.17g")
    contract = TransportSeriesContract(
        replica_id="r1",
        segment_id="s1",
        source_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
        properties=("thermal_conductivity", "shear_viscosity"),
        expected_samples=10,
        sample_every=10,
        timestep_ps=0.001,
        first_step=10,
        atom_count=100,
        initial_state_hash="a" * 64,
    )
    return path, contract


def test_load_joint_fixed_column_contract(tmp_path):
    path, contract = fixture_file(tmp_path)
    series = load_transport_series(path, contract)
    assert np.shape(series.heat_current) == (10, 3)
    assert np.shape(series.shear_pressure) == (10, 3)
    assert series.times_ps[-1] == pytest.approx(0.1)


def test_rejects_time_gap_even_with_matching_hash(tmp_path):
    path, contract = fixture_file(tmp_path, gap=True)
    with pytest.raises(ValueError, match="time"):
        load_transport_series(path, contract)


def test_rejects_changed_file_and_memory_budget(tmp_path):
    path, contract = fixture_file(tmp_path)
    with pytest.raises(ValueError, match="budget"):
        load_transport_series(path, contract, memory_budget_bytes=1)
    path.write_text(path.read_text() + "\n0 0", encoding="utf-8")
    with pytest.raises(ValueError, match="hash"):
        load_transport_series(path, contract)


@pytest.mark.parametrize(
    "first,last,stride,expected",
    [
        (0, 20, 10, (0, 10, 20)),
        (5, 25, 10, (5, 15, 25)),
        (10, 95, 10, tuple(range(10, 91, 10))),
    ],
)
def test_sampling_axis_uses_frozen_inclusive_endpoints(first, last, stride, expected):
    assert transport_sampling_axis(first, last, stride) == expected


def test_sampling_axis_rejects_invalid_or_off_axis_contract(tmp_path):
    with pytest.raises(ValueError, match="expected_samples"):
        TransportSeriesContract(
            replica_id="r1",
            segment_id="s1",
            source_hash="a" * 64,
            properties=("thermal_conductivity",),
            expected_samples=4,
            sample_every=10,
            timestep_ps=0.001,
            first_step=10,
            last_step=31,
            atom_count=10,
            initial_state_hash="b" * 64,
        )


@pytest.mark.parametrize("steps", [(0, 10, 20), (5, 15, 25), (10, 20, 30)])
def test_loader_accepts_zero_nonzero_and_nondivisible_run_tail(tmp_path, steps):
    path = tmp_path / "axis.dat"
    rows = np.zeros((len(steps), 8))
    rows[:, 0] = steps
    rows[:, 4] = 900
    rows[:, 6] = 1000
    np.savetxt(path, rows)
    contract = TransportSeriesContract(
        replica_id="r1",
        segment_id="s1",
        source_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
        properties=("thermal_conductivity",),
        expected_samples=len(steps),
        sample_every=10,
        timestep_ps=0.001,
        first_step=steps[0],
        last_step=steps[-1] + (5 if steps[-1] == 30 else 0),
        atom_count=10,
        initial_state_hash="a" * 64,
    )
    assert load_transport_series(path, contract).times_ps[0] == pytest.approx(steps[0] * 0.001)


@pytest.mark.parametrize("steps", [(10, 20, 20), (10, 30, 20), (20, 10, 30)])
def test_loader_rejects_duplicate_missing_or_reordered_samples(tmp_path, steps):
    path = tmp_path / "bad-axis.dat"
    rows = np.zeros((3, 8))
    rows[:, 0] = steps
    rows[:, 4] = 900
    rows[:, 6] = 1000
    np.savetxt(path, rows)
    contract = TransportSeriesContract(
        replica_id="r1",
        segment_id="s1",
        source_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
        properties=("thermal_conductivity",),
        expected_samples=3,
        sample_every=10,
        timestep_ps=0.001,
        first_step=10,
        last_step=30,
        atom_count=10,
        initial_state_hash="a" * 64,
    )
    with pytest.raises(ValueError, match="time"):
        load_transport_series(path, contract)


def test_loader_rejects_nonfinite_values(tmp_path):
    path = tmp_path / "nan.dat"
    rows = np.zeros((3, 8))
    rows[:, 0] = (10, 20, 30)
    rows[1, 1] = np.nan
    rows[:, 4] = 900
    rows[:, 6] = 1000
    np.savetxt(path, rows)
    contract = TransportSeriesContract(
        replica_id="r1",
        segment_id="s1",
        source_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
        properties=("thermal_conductivity",),
        expected_samples=3,
        sample_every=10,
        timestep_ps=0.001,
        first_step=10,
        last_step=30,
        atom_count=10,
        initial_state_hash="a" * 64,
    )
    with pytest.raises(ValueError, match="shape|finite"):
        load_transport_series(path, contract)

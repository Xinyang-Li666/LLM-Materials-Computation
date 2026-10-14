import pytest
from llm_materials.analysis.statistics import (
    BlockMeanResult,
    BootstrapMeanResult,
    EstimateStatus,
    ReplicaEstimate,
    SampleWindow,
    autocorrelation,
    block_mean,
    effective_sample_size,
    moving_block_bootstrap_mean,
    summarize_replicas,
)


def test_block_mean_matches_known_values_and_records_window() -> None:
    result = block_mean(
        tuple(float(value) for value in range(1, 11)),
        block_length=2,
        window=SampleWindow(start=0, stop=8),
        min_blocks=4,
    )

    assert result.status is EstimateStatus.PASSED
    assert result.mean == 4.5
    assert result.block_means == (1.5, 3.5, 5.5, 7.5)
    assert result.standard_error == pytest.approx(1.2909944487358056)
    assert result.block_length == 2
    assert result.block_count == 4
    assert result.window == SampleWindow(start=0, stop=8)


def test_autocorrelation_and_effective_sample_size_use_correlated_samples() -> None:
    alternating = (1.0, -1.0, 1.0, -1.0)
    correlation = autocorrelation(alternating, max_lag=2)

    assert correlation.values == pytest.approx((1.0, -0.75, 0.5))

    paired = tuple(float(value) for value in (0, 0, 1, 1) * 20)
    effective = effective_sample_size(paired, max_lag=20)

    assert effective.status is EstimateStatus.PASSED
    assert effective.effective_sample_size is not None
    assert effective.integrated_autocorrelation_time is not None
    assert 1.0 <= effective.effective_sample_size < len(paired)
    assert effective.integrated_autocorrelation_time > 1.0


def test_moving_block_bootstrap_is_seeded_and_preserves_configuration() -> None:
    values = tuple(float(value) for value in range(1, 17))
    first = moving_block_bootstrap_mean(
        values,
        block_length=4,
        resamples=200,
        seed=20260916,
        confidence_level=0.95,
    )
    second = moving_block_bootstrap_mean(
        values,
        block_length=4,
        resamples=200,
        seed=20260916,
        confidence_level=0.95,
    )

    assert first == second
    assert first.status is EstimateStatus.PASSED
    assert first.estimate == pytest.approx(8.5)
    assert first.seed == 20260916
    assert first.block_length == 4
    assert first.resamples == 200
    assert first.confidence_interval is not None
    assert first.estimate is not None
    assert first.confidence_interval.lower < first.estimate
    assert first.confidence_interval.upper > first.estimate


@pytest.mark.parametrize(
    ("function_name", "result"),
    [
        (
            "empty block mean",
            block_mean((), block_length=1, min_blocks=2),
        ),
        (
            "block mean",
            block_mean((1.0, 2.0, 3.0), block_length=2, min_blocks=2),
        ),
        (
            "bootstrap",
            moving_block_bootstrap_mean(
                (1.0, 2.0, 3.0),
                block_length=2,
                resamples=20,
                seed=1,
                min_blocks=2,
            ),
        ),
    ],
)
def test_short_samples_return_explicit_insufficient_status(
    function_name: str, result: BlockMeanResult | BootstrapMeanResult
) -> None:
    assert result.status is EstimateStatus.INSUFFICIENT_SAMPLING, function_name
    assert "INSUFFICIENT_SAMPLING" in result.failure_codes
    if isinstance(result, BlockMeanResult):
        assert result.mean is None
    else:
        assert result.estimate is None


def test_replica_summary_keeps_each_replica_and_detects_disagreement() -> None:
    consistent = summarize_replicas(
        (
            ReplicaEstimate(replica_id="r1", value=10.0, standard_error=0.5, sample_count=100),
            ReplicaEstimate(replica_id="r2", value=10.2, standard_error=0.5, sample_count=100),
        ),
        disagreement_z=3.0,
    )
    disagreeing = summarize_replicas(
        (
            ReplicaEstimate(replica_id="r1", value=10.0, standard_error=0.1, sample_count=100),
            ReplicaEstimate(replica_id="r2", value=12.0, standard_error=0.1, sample_count=100),
        ),
        disagreement_z=3.0,
    )

    assert consistent.status is EstimateStatus.PASSED
    assert consistent.estimate == pytest.approx(10.1)
    assert tuple(item.replica_id for item in consistent.replicas) == ("r1", "r2")
    assert disagreeing.status is EstimateStatus.REPLICA_DISAGREEMENT
    assert disagreeing.estimate is None
    assert "REPLICA_DISAGREEMENT" in disagreeing.failure_codes


def test_conflicting_zero_uncertainty_replicas_do_not_emit_infinity() -> None:
    result = summarize_replicas(
        (
            ReplicaEstimate(replica_id="r1", value=1.0, standard_error=0.0, sample_count=10),
            ReplicaEstimate(replica_id="r2", value=2.0, standard_error=0.0, sample_count=10),
        ),
        disagreement_z=3.0,
    )

    assert result.status is EstimateStatus.REPLICA_DISAGREEMENT
    assert result.max_pairwise_z is None
    assert "ZERO_UNCERTAINTY_CONFLICT" in result.failure_codes


def test_invalid_block_seed_window_and_replica_uncertainty_are_rejected() -> None:
    with pytest.raises(ValueError, match="block_length"):
        block_mean((1.0, 2.0), block_length=0)
    with pytest.raises(ValueError, match="seed"):
        moving_block_bootstrap_mean(
            (1.0, 2.0, 3.0, 4.0),
            block_length=1,
            resamples=10,
            seed=-1,
        )
    with pytest.raises(ValueError, match="window"):
        block_mean(
            (1.0, 2.0),
            block_length=1,
            window=SampleWindow(start=0, stop=3),
        )
    with pytest.raises(ValueError, match="standard_error"):
        ReplicaEstimate(
            replica_id="bad",
            value=1.0,
            standard_error=-0.1,
            sample_count=10,
        )

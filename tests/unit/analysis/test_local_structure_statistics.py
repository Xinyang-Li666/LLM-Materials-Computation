import numpy as np
from llm_materials.analysis.local_structure_statistics import summarize_local_structure


def result(index, values):
    return dict(
        index=index,
        step=index * 10,
        time_ps=index * 0.01,
        ids=np.array([1, 5]),
        elements=np.array(["Al", "Cu"]),
        metrics={"total.mean_normal_strain": np.array(values)},
        issues=[],
        missing_reference_ids=[],
    )


def test_spatial_and_time_spread_are_different():
    summary = summarize_local_structure([result(0, [0, 2]), result(2, [2, 4])], (0.5,))
    spatial = [r for r in summary["spatial"] if r["element"] == "All"]
    assert [r["std"] for r in spatial] == [1, 1]
    time = next(r for r in summary["temporal"] if r["element"] == "All")
    assert time["mean_of_frame_means"] == 2
    assert time["std_of_frame_means"] == 1
    assert "confidence_interval" not in time


def test_invalid_group_is_not_zero_or_nan():
    summary = summarize_local_structure([result(0, [np.nan, 2])], (0.5,))
    invalid = next(r for r in summary["spatial"] if r["element"] == "Al")
    assert invalid["mean"] is None
    assert invalid["count_valid"] == 0
    assert invalid["count_invalid"] == 1


def test_comparison_histograms_share_bin_edges():
    summary = summarize_local_structure([result(0, [0, 10]), result(1, [1, 11])], (0.5,))
    edges = [h["edges"] for h in summary["histograms"]]
    assert all(value == edges[0] for value in edges)

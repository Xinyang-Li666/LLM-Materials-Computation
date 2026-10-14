import hashlib
from pathlib import Path

import pytest
from llm_materials.matgen.adapter import MatGenAdapter
from llm_materials.matgen.models import (
    SamplingMethod,
    TrajectoryInputFormat,
    TrajectoryReviewRequest,
)

np = pytest.importorskip("numpy")
Atoms = pytest.importorskip("ase").Atoms
write = pytest.importorskip("ase.io").write


def make_request(
    method: SamplingMethod,
    *,
    input_ref: str = "inputs/traj.extxyz",
    count: int = 2,
) -> TrajectoryReviewRequest:
    return TrajectoryReviewRequest(
        request_id=f"review-{method.value}",
        input_ref=input_ref,
        input_format=(
            TrajectoryInputFormat.DEEPMD
            if input_ref.endswith("deepmd")
            else TrajectoryInputFormat.EXTXYZ
        ),
        element_map={},
        checks={"overlap"},
        reference_ref=None,
        sampling_method=method,
        sample_count=count,
        seed=19,
        output_root="artifacts/trajectory-review",
    )


def write_trajectory(root: Path, *, anomalous: bool = True) -> Path:
    path = root / "inputs" / "traj.extxyz"
    path.parent.mkdir(parents=True)
    distances = [2.2, 2.4, 0.1 if anomalous else 2.6, 2.8]
    frames = [
        Atoms("Al2", positions=[[0, 0, 0], [distance, 0, 0]], cell=[8, 8, 8], pbc=True)
        for distance in distances
    ]
    write(path, frames, format="extxyz")
    return path


def test_review_splits_overlap_and_preserves_original_indices(tmp_path: Path) -> None:
    source = write_trajectory(tmp_path)
    before = hashlib.sha256(source.read_bytes()).hexdigest()

    result = MatGenAdapter(tmp_path).review_trajectory(make_request(SamplingMethod.UNIFORM))

    assert result.total_frames == 4
    assert result.clean_frames == 3
    assert result.anomalous_frames == 1
    assert result.original_frame_indices == [0, 3]
    assert result.input_preserved is True
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    for ref in (result.clean_ref, result.anomalous_ref, result.review_ref, result.sampled_ref):
        assert (tmp_path / ref).is_file()
    assert len((tmp_path / result.review_ref).read_text(encoding="utf-8").splitlines()) == 4


def test_random_sampling_is_deterministic_but_run_directories_are_unique(tmp_path: Path) -> None:
    write_trajectory(tmp_path, anomalous=False)
    output_root = tmp_path / "artifacts" / "trajectory-review"
    output_root.mkdir(parents=True)
    marker = output_root / "existing-run.txt"
    marker.write_text("do not overwrite\n", encoding="utf-8")
    adapter = MatGenAdapter(tmp_path)

    first = adapter.review_trajectory(make_request(SamplingMethod.RANDOM))
    second = adapter.review_trajectory(make_request(SamplingMethod.RANDOM))

    assert first.original_frame_indices == second.original_frame_indices
    assert first.sampled_ref != second.sampled_ref
    assert first.manifest_id != second.manifest_id
    assert marker.read_text(encoding="utf-8") == "do not overwrite\n"


def test_deepmd_conversion_records_upstream_manifest_and_full_timeseries(tmp_path: Path) -> None:
    source = tmp_path / "inputs" / "deepmd"
    data = source / "set.000"
    data.mkdir(parents=True)
    (source / "type.raw").write_text("0\n0\n", encoding="utf-8")
    (source / "type_map.raw").write_text("Al\n", encoding="utf-8")
    coords = np.asarray(
        [
            [[0, 0, 0], [2.2, 0, 0]],
            [[0, 0, 0], [2.4, 0, 0]],
            [[0, 0, 0], [2.6, 0, 0]],
        ],
        dtype=float,
    )
    cells = np.repeat(np.eye(3)[None, :, :] * 8.0, 3, axis=0)
    np.save(data / "coord.npy", coords.reshape(3, -1))
    np.save(data / "box.npy", cells.reshape(3, -1))

    result = MatGenAdapter(tmp_path).review_trajectory(
        make_request(SamplingMethod.ALL, input_ref="inputs/deepmd", count=3)
    )

    assert result.original_frame_indices == [0, 1, 2]
    assert result.is_complete_timeseries is True
    assert result.upstream_manifest_ref is not None
    assert (tmp_path / result.upstream_manifest_ref).is_file()


@pytest.mark.parametrize("method", [SamplingMethod.RDF_FPS, SamplingMethod.SOAP_FPS])
def test_representative_sampling_backends_are_exercised_separately(
    tmp_path: Path, method: SamplingMethod
) -> None:
    write_trajectory(tmp_path, anomalous=False)

    result = MatGenAdapter(tmp_path).review_trajectory(make_request(method))

    assert len(result.original_frame_indices) == 2
    assert result.sampling_method is method
    assert Path(result.sampled_ref).name == "selected.extxyz"
    assert result.is_complete_timeseries is False

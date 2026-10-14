import pytest
from llm_materials.matgen.models import (
    ArtifactManifest,
    SamplingMethod,
    TrajectoryInputFormat,
    TrajectoryReviewRequest,
)
from llm_materials.matgen.trajectory import (
    MissingSamplingCapabilityError,
    require_complete_timeseries,
    sampling_feature_name,
)
from pydantic import ValidationError


def request(**updates: object) -> TrajectoryReviewRequest:
    values: dict[str, object] = {
        "request_id": "review-001",
        "input_ref": "inputs/trajectory.extxyz",
        "input_format": TrajectoryInputFormat.EXTXYZ,
        "element_map": {},
        "checks": {"overlap"},
        "reference_ref": None,
        "sampling_method": SamplingMethod.UNIFORM,
        "sample_count": 2,
        "seed": 7,
        "output_root": "artifacts/trajectory-review",
    }
    values.update(updates)
    return TrajectoryReviewRequest.model_validate(values)


def manifest(**updates: object) -> ArtifactManifest:
    values: dict[str, object] = {
        "manifest_id": "a" * 64,
        "request_id": "review-001",
        "input_ref": "inputs/trajectory.extxyz",
        "input_hash": "b" * 64,
        "input_preserved": True,
        "sampling_method": SamplingMethod.UNIFORM,
        "original_frame_indices": [0, 2],
        "total_frames": 4,
        "clean_frames": 4,
        "anomalous_frames": 0,
        "is_complete_timeseries": False,
        "clean_ref": "artifacts/run/clean.extxyz",
        "anomalous_ref": "artifacts/run/anomalous.extxyz",
        "review_ref": "artifacts/run/frame-review.jsonl",
        "sampled_ref": "artifacts/run/sampled.extxyz",
        "upstream_manifest_ref": None,
        "warnings": [],
    }
    values.update(updates)
    return ArtifactManifest.model_validate(values)


def test_trajectory_request_rejects_escaping_paths_and_unknown_checks() -> None:
    with pytest.raises(ValidationError, match="project-relative"):
        request(input_ref="../outside.extxyz")
    with pytest.raises(ValidationError):
        request(checks={"invented-check"})


def test_sampling_capabilities_are_distinct_and_soap_never_falls_back() -> None:
    assert sampling_feature_name(SamplingMethod.RDF_FPS) == "rdf-fps"
    assert sampling_feature_name(SamplingMethod.SOAP_FPS) == "soap-fps"

    with pytest.raises(MissingSamplingCapabilityError, match="soap-fps"):
        sampling_feature_name(
            SamplingMethod.SOAP_FPS,
            available_features={"rdf-fps"},
        )


def test_sampled_or_filtered_frames_cannot_claim_complete_timeseries() -> None:
    with pytest.raises(ValueError, match="complete time series"):
        require_complete_timeseries(manifest())

    with pytest.raises(ValueError, match="complete time series"):
        require_complete_timeseries(
            manifest(
                sampling_method=SamplingMethod.ALL,
                original_frame_indices=[0, 1, 3],
                clean_frames=3,
                anomalous_frames=1,
            )
        )

    complete = manifest(
        sampling_method=SamplingMethod.ALL,
        original_frame_indices=[0, 1, 2, 3],
        is_complete_timeseries=True,
    )
    assert require_complete_timeseries(complete) is complete

from datetime import UTC, datetime
from pathlib import Path

import pytest
from llm_materials.execution.collection import LocalSyncReceipt
from llm_materials.matgen.collection_bridge import trajectory_request_from_receipt
from llm_materials.matgen.models import (
    SamplingMethod,
    TrajectoryCheck,
    TrajectoryInputFormat,
)


def test_synced_trajectory_maps_to_existing_matgen_review_contract(tmp_path: Path) -> None:
    local_root = tmp_path / "collected" / "attempt-1"
    local_root.mkdir(parents=True)
    (local_root / "trajectory.lammpstrj").write_text("ITEM: TIMESTEP\n", encoding="utf-8")
    receipt = LocalSyncReceipt(
        manifest_id="a" * 64,
        local_root=str(local_root),
        synced_files=["trajectory.lammpstrj"],
        server_only_files=[],
        created_at=datetime.now(UTC),
    )

    request = trajectory_request_from_receipt(
        workspace_root=tmp_path,
        receipt=receipt,
        trajectory_file="trajectory.lammpstrj",
        request_id="review-1",
        input_format=TrajectoryInputFormat.LAMMPS_DUMP_TEXT,
        element_map={1: "Hf", 2: "C"},
        checks={TrajectoryCheck.OVERLAP, TrajectoryCheck.CELL},
        sampling_method=SamplingMethod.UNIFORM,
        sample_count=10,
        seed=42,
        output_root="artifacts/matgen-reviews",
    )

    assert request.input_ref == "collected/attempt-1/trajectory.lammpstrj"
    assert request.sampling_method is SamplingMethod.UNIFORM


def test_server_only_trajectory_requires_explicit_sync_before_review(tmp_path: Path) -> None:
    receipt = LocalSyncReceipt(
        manifest_id="a" * 64,
        local_root=str(tmp_path / "collected"),
        synced_files=[],
        server_only_files=["trajectory.lammpstrj"],
        created_at=datetime.now(UTC),
    )

    with pytest.raises(ValueError, match="not locally synced"):
        trajectory_request_from_receipt(
            workspace_root=tmp_path,
            receipt=receipt,
            trajectory_file="trajectory.lammpstrj",
            request_id="review-1",
            input_format=TrajectoryInputFormat.LAMMPS_DUMP_TEXT,
            element_map={1: "Hf", 2: "C"},
            checks={TrajectoryCheck.OVERLAP},
            sampling_method=SamplingMethod.ALL,
            sample_count=1,
            seed=1,
            output_root="artifacts/matgen-reviews",
        )

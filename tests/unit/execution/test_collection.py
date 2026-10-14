import json
import shutil
from pathlib import Path

import pytest
from llm_materials.execution.collection import (
    CollectionError,
    CollectionRequest,
    ResultCollector,
    collection_request_for_task,
)
from llm_materials.execution.models import ExecutionTask


def request(scratch: Path, persistent: Path) -> CollectionRequest:
    return CollectionRequest(
        attempt_id="attempt-1",
        scratch_root=scratch,
        persistent_root=persistent,
        summary_file="result.json",
        expected_files=["result.json", "trajectory.dump"],
        diagnostic_files=[
            "job.sub",
            "job.sub.run",
            "submission.json",
            "stderr.tail",
        ],
    )


def populate(scratch: Path) -> None:
    scratch.mkdir(parents=True)
    (scratch / "result.json").write_text(
        json.dumps({"status": "ok", "value": 1.25}), encoding="utf-8"
    )
    (scratch / "trajectory.dump").write_bytes(b"x" * 4096)
    (scratch / "job.sub").write_text("#!/bin/bash\n", encoding="utf-8")
    (scratch / "job.sub.run").write_text("lmp -in in.lammps\n", encoding="utf-8")
    (scratch / "submission.json").write_text("{}\n", encoding="utf-8")
    (scratch / "stderr.tail").write_text("last diagnostic line\n", encoding="utf-8")


def test_failed_attempt_archives_available_diagnostics_only(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "stderr.tail").write_text("MPI_Init failed", encoding="utf-8")
    manifest = ResultCollector().archive_server(
        request(scratch, tmp_path / "archive"), diagnostics_only=True
    )
    assert manifest.summary_file is None
    assert [(item.relative_path, item.category) for item in manifest.artifacts] == [
        ("stderr.tail", "diagnostic")
    ]


def test_failed_attempt_without_files_does_not_fake_archive(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    with pytest.raises(CollectionError, match="no available"):
        ResultCollector().archive_server(
            request(scratch, tmp_path / "archive"), diagnostics_only=True
        )


def test_two_stage_collection_keeps_large_trajectory_server_side(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    persistent = tmp_path / "persistent"
    local = tmp_path / "local"
    populate(scratch)
    collector = ResultCollector()

    manifest = collector.archive_server(request(scratch, persistent))
    receipt = collector.sync_local(
        manifest,
        local,
        approved_files=["result.json", "trajectory.dump"],
        max_file_bytes=512,
    )

    assert manifest.archive_completed is True
    assert (Path(manifest.server_root) / "archive-completed.json").is_file()
    assert {item.relative_path for item in manifest.artifacts} == {
        "result.json",
        "trajectory.dump",
        "job.sub",
        "job.sub.run",
        "submission.json",
        "stderr.tail",
    }
    assert receipt.synced_files == ["result.json"]
    assert receipt.server_only_files == ["trajectory.dump"]
    assert (local / "result.json").is_file()
    assert not (local / "trajectory.dump").exists()


def test_missing_expected_output_fails_without_archive_completion(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    persistent = tmp_path / "persistent"
    populate(scratch)
    (scratch / "result.json").unlink()

    with pytest.raises(CollectionError, match="missing expected"):
        ResultCollector().archive_server(request(scratch, persistent))

    assert not list(persistent.rglob("archive-completed.json"))


def test_checksum_mismatch_preserves_incomplete_evidence(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    persistent = tmp_path / "persistent"
    populate(scratch)

    def corrupt_copy(source: Path, target: Path) -> None:
        shutil.copy2(source, target)
        target.write_bytes(target.read_bytes() + b"corrupt")

    with pytest.raises(CollectionError, match="checksum"):
        ResultCollector(copy_file=corrupt_copy).archive_server(
            request(scratch, persistent)
        )

    assert list(persistent.glob("*.incomplete"))
    assert not list(persistent.rglob("archive-completed.json"))


def test_persistent_promotion_failure_has_no_completion_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = tmp_path / "scratch"
    persistent = tmp_path / "persistent"
    populate(scratch)

    def fail_promotion(_source: Path, _target: Path) -> Path:
        raise OSError("persistent storage unavailable")

    monkeypatch.setattr(Path, "replace", fail_promotion)
    with pytest.raises(OSError, match="persistent storage unavailable"):
        ResultCollector().archive_server(request(scratch, persistent))

    assert list(persistent.glob("*.incomplete"))
    assert not list(persistent.rglob("archive-completed.json"))


def test_sync_rejects_unapproved_or_tampered_server_artifacts(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    persistent = tmp_path / "persistent"
    populate(scratch)
    collector = ResultCollector()
    manifest = collector.archive_server(request(scratch, persistent))

    with pytest.raises(CollectionError, match="not archived"):
        collector.sync_local(
            manifest,
            tmp_path / "local-a",
            approved_files=["secret.key"],
            max_file_bytes=512,
        )

    (Path(manifest.server_root) / "result.json").write_text("tampered", encoding="utf-8")
    with pytest.raises(CollectionError, match="checksum"):
        collector.sync_local(
            manifest,
            tmp_path / "local-b",
            approved_files=["result.json"],
            max_file_bytes=512,
        )


def test_md_collection_uses_task_output_mapping_without_json_summary(tmp_path: Path) -> None:
    task = ExecutionTask(
        task_id="md-1",
        run_id="round-1",
        command="lmp -in in.lammps",
        work_path="tasks/md-1",
        forward_files=["in.lammps"],
        backward_files=["trajectory.lammpstrj", "final.data", "stderr.log"],
        expected_outputs=["trajectory.lammpstrj", "final.data"],
        input_hash="a" * 64,
        approval_hash="b" * 64,
        dependencies=[],
    )
    scratch_base = tmp_path / "scratch"
    task_root = scratch_base / "tasks" / "md-1"
    task_root.mkdir(parents=True)
    (task_root / "trajectory.lammpstrj").write_text("ITEM: TIMESTEP\n", encoding="utf-8")
    (task_root / "final.data").write_text("LAMMPS data\n", encoding="utf-8")
    (task_root / "stderr.log").write_text("", encoding="utf-8")
    request = collection_request_for_task(
        task,
        attempt_id="attempt-md-1",
        scratch_base=scratch_base,
        persistent_root=tmp_path / "persistent",
        diagnostic_files=["stderr.log"],
    )

    manifest = ResultCollector().archive_server(request)

    assert request.summary_file is None
    assert request.scratch_root == task_root
    assert {item.relative_path for item in manifest.artifacts} == {
        "trajectory.lammpstrj",
        "final.data",
        "stderr.log",
    }

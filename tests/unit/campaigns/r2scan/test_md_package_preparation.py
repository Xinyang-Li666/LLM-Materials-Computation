from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from llm_materials.campaigns.r2scan.preparation import prepare_md_package_tasks
from llm_materials.execution.models import (
    BatchType,
    ContextType,
    ExecutionProfile,
    profile_config_hash,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _profile() -> ExecutionProfile:
    payload = {
        "profile_id": "dcu-slurm",
        "cluster_id": "dcu",
        "batch_type": BatchType.SLURM,
        "context_type": ContextType.LOCAL,
        "local_root": "/work/local",
        "remote_root": "/work/remote",
        "queue_allowlist": ["normal"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    return ExecutionProfile(**payload, config_hash=profile_config_hash(payload))


def _package(root: Path) -> tuple[Path, Path]:
    task_root = root / "tasks" / "0001-task-a"
    task_root.mkdir(parents=True)
    for name, content in {
        "in.lammps": "run 10\n",
        "init_conf.lmp": "atoms\n",
        "potential.mod": "pair_style deepmd model.pb\n",
        "task-manifest.json": "{}\n",
    }.items():
        (task_root / name).write_text(content, encoding="utf-8")
    row = {
        "queue_index": 1,
        "task_id": "task-a",
        "work_path": "0001-task-a",
        "scheduler_kind": "md",
        "generated_sha256": {
            name: _sha(task_root / name)
            for name in ("in.lammps", "init_conf.lmp", "potential.mod", "task-manifest.json")
        },
    }
    queue = root / "tasks.production.jsonl"
    queue.write_text(json.dumps(row, sort_keys=True) + "\n", encoding="utf-8")
    manifest = root / "batch-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "batch_id": "round-1",
                "task_count": 1,
                "production_queue_sha256": _sha(queue),
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return queue, manifest


def test_frozen_md_package_maps_to_execution_tasks_without_regeneration(tmp_path: Path) -> None:
    queue, manifest = _package(tmp_path)

    tasks = prepare_md_package_tasks(
        package_root=tmp_path,
        queue_path=queue,
        manifest_path=manifest,
        profile=_profile(),
        approval_hash="a" * 64,
        command="lmp -in in.lammps",
        backward_files=("trajectory.lammpstrj", "final.data", "stdout.log", "stderr.log"),
        expected_outputs=("trajectory.lammpstrj", "final.data"),
    )

    assert len(tasks) == 1
    assert tasks[0].task_id == "task-a"
    assert tasks[0].run_id == "round-1"
    assert tasks[0].work_path == "tasks/0001-task-a"
    assert tasks[0].forward_files == [
        "in.lammps",
        "init_conf.lmp",
        "potential.mod",
        "task-manifest.json",
    ]


def test_package_mapping_rejects_changed_task_file(tmp_path: Path) -> None:
    queue, manifest = _package(tmp_path)
    (tmp_path / "tasks" / "0001-task-a" / "in.lammps").write_text(
        "run 20\n", encoding="utf-8"
    )

    with pytest.raises(ValueError, match="hash mismatch"):
        prepare_md_package_tasks(
            package_root=tmp_path,
            queue_path=queue,
            manifest_path=manifest,
            profile=_profile(),
            approval_hash="a" * 64,
            command="lmp -in in.lammps",
            backward_files=("trajectory.lammpstrj",),
            expected_outputs=("trajectory.lammpstrj",),
        )

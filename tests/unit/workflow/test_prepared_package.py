from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from llm_materials.execution.dispatcher import execution_input_hash
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionProfile,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceRequest,
    ResourceUsage,
    profile_config_hash,
)
from llm_materials.execution.strategy import ExecutionStrategyRequest
from llm_materials.workflow.prepared_package import (
    prepare_execution_package,
    stage_execution_package,
)


def _profile() -> ExecutionProfile:
    data = {
        "profile_id": "local-test",
        "cluster_id": "test",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/tmp/local",
        "remote_root": "/tmp/remote",
        "queue_allowlist": ["debug"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    return ExecutionProfile.model_validate({**data, "config_hash": profile_config_hash(data)})


def _task(root: Path, *, approval_hash: str = "a" * 64, input_hash: str | None = None):
    work = root / "task-1"
    work.mkdir(parents=True)
    (work / "run.sh").write_bytes(b"#!/bin/sh\necho ok\n")
    digest = input_hash or execution_input_hash(work, ["run.sh"])
    profile = _profile()
    return ExecutionTask(
        task_id="task-1",
        run_id="project-1",
        execution_profile_id=profile.profile_id,
        execution_profile_hash=profile.config_hash,
        command="bash run.sh",
        work_path="task-1",
        forward_files=["run.sh"],
        backward_files=["result.dat"],
        expected_outputs=["result.dat"],
        input_hash=digest,
        approval_hash=approval_hash,
        dependencies=[],
    )


def _resources():
    return ResourceRequest(
        nodes=1,
        cpu_per_node=1,
        gpu_per_node=0,
        memory_gb=1,
        walltime_minutes=5,
        queue="debug",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )


class _Ledger:
    def __init__(self):
        self.tasks = []
        self.attempts = []

    def register_task(self, task):
        self.tasks.append(task)

    def attempts_for_task(self, _task_id):
        return []

    def record_attempt(self, attempt):
        self.attempts.append(attempt)


class _Adapter:
    def __init__(self, root):
        self.workspace_root = root
        self.profile = _profile()
        self.prepare_calls = 0

    def authorize(self, **_kwargs):
        pass

    def prepare(self, task, _resources):
        self.prepare_calls += 1
        return ExecutionAttempt(
            attempt_id="attempt-1",
            task_id=task.task_id,
            submission_hash="a" * 40,
            job_hash="b" * 40,
            scheduler_job_id=None,
            cluster_id="test",
            raw_state="unsubmitted",
            normalized_state=NormalizedExecutionState.UNSUBMITTED,
            retry_index=0,
            reserved_budget=ResourceUsage(),
            used_budget=ResourceUsage(),
        )


def test_prepared_package_verifies_real_bytes_and_only_prepares(tmp_path):
    task = _task(tmp_path)
    adapter, ledger = _Adapter(tmp_path), _Ledger()
    result = prepare_execution_package(
        [task],
        _resources(),
        SimpleNamespace(adapter=adapter, ledger=ledger),
        approval_hash="a" * 64,
    )
    assert result["prepared_count"] == 1
    assert result["submitted_count"] == 0
    assert adapter.prepare_calls == 1
    assert ledger.attempts[0].normalized_state is NormalizedExecutionState.UNSUBMITTED


def test_prepared_package_rejects_changed_bytes_before_dispatch(tmp_path):
    task = _task(tmp_path, input_hash="c" * 64)
    adapter = _Adapter(tmp_path)
    with pytest.raises(ValueError, match="input bytes"):
        prepare_execution_package(
            [task],
            _resources(),
            SimpleNamespace(adapter=adapter, ledger=_Ledger()),
            approval_hash="a" * 64,
        )
    assert adapter.prepare_calls == 0


def test_prepared_package_rejects_plan_mismatch(tmp_path):
    task = _task(tmp_path)
    adapter = _Adapter(tmp_path)
    with pytest.raises(ValueError, match="approved plan"):
        prepare_execution_package(
            [task],
            _resources(),
            SimpleNamespace(adapter=adapter, ledger=_Ledger()),
            approval_hash="d" * 64,
        )
    assert adapter.prepare_calls == 0


def test_staging_normalizes_shell_before_hashing_and_does_not_overwrite(tmp_path):
    task = _task(tmp_path).model_copy(update={"task_id": "staged", "work_path": "work/staged"})
    package = stage_execution_package(
        [task],
        _resources(),
        ExecutionStrategyRequest(mode="sliding_window", max_unfinished=1),
        tmp_path,
        {"staged": {"run.sh": b"#!/bin/sh\r\necho ok\r\n"}},
    )
    staged = ExecutionTask.model_validate(package["tasks"][0])
    shell = tmp_path / staged.work_path / "run.sh"
    assert b"\r\n" not in shell.read_bytes()
    assert staged.input_hash == execution_input_hash(shell.parent, ["run.sh"])
    bash = shutil.which("bash")
    if bash is not None:
        result = subprocess.run(
            [bash, "-c", shell.read_text(encoding="utf-8")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        assert result.returncode == 0
        assert result.stdout.strip() == "ok"
    with pytest.raises(FileExistsError, match="overwrite"):
        stage_execution_package(
            [task],
            _resources(),
            ExecutionStrategyRequest(mode="sliding_window", max_unfinished=1),
            tmp_path,
            {"staged": {"run.sh": b"#!/bin/sh\nchanged\n"}},
        )

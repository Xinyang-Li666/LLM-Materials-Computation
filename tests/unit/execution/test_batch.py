from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from llm_materials.execution.batch import BatchPreparationError, prepare_approved_batch
from llm_materials.execution.dispatcher import execution_resources_hash, execution_task_hash
from llm_materials.execution.ledger import ExecutionLedger
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceRequest,
    ResourceUsage,
)


def _task(name: str) -> ExecutionTask:
    return ExecutionTask(
        task_id=name,
        run_id="round-1",
        command="lmp -in in.lammps",
        work_path=f"tasks/{name}",
        forward_files=["in.lammps"],
        backward_files=["trajectory.lammpstrj"],
        expected_outputs=["trajectory.lammpstrj"],
        input_hash="a" * 64,
        approval_hash="b" * 64,
        dependencies=[],
    )


def _resources(*, nodes: int = 1) -> ResourceRequest:
    return ResourceRequest(
        nodes=nodes,
        cpu_per_node=8,
        gpu_per_node=1,
        memory_gb=32,
        walltime_minutes=60,
        queue="gpu",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )


class FakeAdapter:
    def __init__(self) -> None:
        self.bindings: dict[str, object] = {}
        self.attempts: dict[str, ExecutionAttempt] = {}
        self.prepare_count = 0

    def authorize(self, *, task, resources, preflight_hash):  # type: ignore[no-untyped-def]
        binding = SimpleNamespace(
            task_hash=execution_task_hash(task),
            resources_hash=execution_resources_hash(resources),
            input_hash=task.input_hash,
            approval_hash=task.approval_hash,
            preflight_hash=preflight_hash,
        )
        self.bindings[task.task_id] = binding
        return binding

    def prepare(self, task, resources):  # type: ignore[no-untyped-def]
        del resources
        self.prepare_count += 1
        attempt = ExecutionAttempt(
            attempt_id=f"attempt-{task.task_id}",
            task_id=task.task_id,
            submission_hash="c" * 40,
            job_hash="d" * 40,
            scheduler_job_id=None,
            cluster_id="cluster-a",
            raw_state="unsubmitted",
            normalized_state=NormalizedExecutionState.UNSUBMITTED,
            retry_index=0,
            reserved_budget=ResourceUsage(cpu_hours=8, gpu_hours=1),
            used_budget=ResourceUsage(),
        )
        self.attempts[attempt.attempt_id] = attempt
        return attempt

    def prepared(self, attempt_id: str):  # type: ignore[no-untyped-def]
        attempt = self.attempts[attempt_id]
        return SimpleNamespace(binding=self.bindings[attempt.task_id])


def test_batch_preparation_is_idempotent_and_reuses_ledger_attempts(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    adapter = FakeAdapter()
    tasks = (_task("task-1"), _task("task-2"))

    first = prepare_approved_batch(
        tasks,
        resources=_resources(),
        preflight_hash="e" * 64,
        adapter=adapter,
        ledger=ledger,
    )
    repeated = prepare_approved_batch(
        tasks,
        resources=_resources(),
        preflight_hash="e" * 64,
        adapter=adapter,
        ledger=ledger,
    )

    assert repeated == first
    assert adapter.prepare_count == 2


def test_repeated_batch_rejects_changed_resource_binding(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    adapter = FakeAdapter()
    tasks = (_task("task-1"),)
    prepare_approved_batch(
        tasks,
        resources=_resources(),
        preflight_hash="e" * 64,
        adapter=adapter,
        ledger=ledger,
    )

    with pytest.raises(BatchPreparationError, match="resource binding changed"):
        prepare_approved_batch(
            tasks,
            resources=_resources(nodes=2),
            preflight_hash="e" * 64,
            adapter=adapter,
            ledger=ledger,
        )

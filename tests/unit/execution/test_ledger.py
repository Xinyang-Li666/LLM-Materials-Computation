from pathlib import Path

import pytest
from llm_materials.execution.ledger import ExecutionLedger, LedgerConflict
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)


def task(task_id: str = "task-1") -> ExecutionTask:
    return ExecutionTask(
        task_id=task_id,
        run_id="run-1",
        execution_profile_id="test-profile",
        execution_profile_hash="c" * 64,
        command="lmp -in in.lammps",
        work_path=f"runs/{task_id}",
        forward_files=["in.lammps"],
        backward_files=["result.json"],
        expected_outputs=["result.json"],
        input_hash="a" * 64,
        approval_hash="b" * 64,
        dependencies=[],
    )


def attempt(
    attempt_id: str,
    *,
    cluster: str = "cluster-a",
    scheduler_job_id: str | None = "1234",
    retry_index: int = 0,
) -> ExecutionAttempt:
    return ExecutionAttempt(
        attempt_id=attempt_id,
        task_id="task-1",
        submission_hash="c" * 40,
        job_hash="d" * 40,
        scheduler_job_id=scheduler_job_id,
        cluster_id=cluster,
        raw_state="waiting",
        normalized_state=NormalizedExecutionState.WAITING,
        retry_index=retry_index,
        reserved_budget=ResourceUsage(cpu_hours=2, gpu_hours=1),
        used_budget=ResourceUsage(),
    )


def test_ledger_maps_run_task_submission_job_and_sequences_events(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task())
    ledger.record_attempt(attempt("attempt-1"))

    first = ledger.append_state("attempt-1", "running")
    second = ledger.append_state("attempt-1", "finished")
    restored = ledger.get_attempt("attempt-1")

    assert first.sequence == 1
    assert second.sequence == 2
    assert restored.normalized_state is NormalizedExecutionState.FINISHED
    assert ledger.get_task("task-1").run_id == "run-1"
    assert ledger.find_scheduler_job("cluster-a", "1234").attempt_id == "attempt-1"


def test_reconciliation_appends_provenance_without_erasing_prior_state(
    tmp_path: Path,
) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task())
    ledger.record_attempt(attempt("attempt-1"))
    original = ledger.append_state("attempt-1", "terminated")

    corrected = ledger.reconcile_state(
        "attempt-1",
        "finished",
        source="slurm-sacct",
        reason="scheduler completion and output marker were independently verified",
        evidence_refs=("scheduler://cluster-a/1234", "artifact://result.json"),
    )

    events = ledger.events("attempt-1")
    assert [event.normalized_state for event in events] == [
        NormalizedExecutionState.TERMINATED,
        NormalizedExecutionState.FINISHED,
    ]
    assert corrected.event_kind == "reconciliation"
    assert corrected.corrects_sequence == original.sequence
    assert corrected.source == "slurm-sacct"
    assert corrected.evidence_refs == (
        "scheduler://cluster-a/1234",
        "artifact://result.json",
    )
    assert ledger.get_attempt("attempt-1").normalized_state is NormalizedExecutionState.FINISHED


def test_scheduler_ids_are_cluster_scoped_and_retries_are_new_attempts(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task())
    ledger.record_attempt(attempt("attempt-a"))
    ledger.record_attempt(attempt("attempt-b", cluster="cluster-b"))

    with pytest.raises(LedgerConflict, match="scheduler job"):
        ledger.record_attempt(attempt("attempt-c"))

    retry = ledger.record_retry(
        "attempt-a",
        attempt("attempt-retry", scheduler_job_id="1235", retry_index=1),
    )

    assert retry.retry_index == 1
    assert [item.attempt_id for item in ledger.attempts_for_task("task-1")] == [
        "attempt-a",
        "attempt-b",
        "attempt-retry",
    ]
    assert sum(item.reserved_budget.gpu_hours for item in ledger.attempts_for_task("task-1")) == 3

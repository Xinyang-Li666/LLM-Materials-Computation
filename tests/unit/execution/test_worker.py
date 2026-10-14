from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from llm_materials.execution.ledger import ExecutionLedger, LeaseToken, LedgerConflict
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.execution.worker import (
    BackendObservation,
    BackendStatusUnavailableError,
    ExecutionWorker,
    SubmissionUncertainError,
)


class FakeBackend:
    def __init__(self) -> None:
        self.submit_count = 0
        self.reconcile_count = 0
        self.reconcile_state = "running"
        self.status_unavailable = False

    def submit(self, attempt: ExecutionAttempt) -> BackendObservation:
        self.submit_count += 1
        return BackendObservation("job-123", "waiting")

    def reconcile(self, attempt: ExecutionAttempt) -> BackendObservation:
        self.reconcile_count += 1
        if self.status_unavailable:
            raise BackendStatusUnavailableError("scheduler query unavailable")
        return BackendObservation(attempt.scheduler_job_id, self.reconcile_state)


def task(task_id: str, dependencies: list[str] | None = None) -> ExecutionTask:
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
        dependencies=dependencies or [],
    )


def attempt(
    attempt_id: str,
    task_id: str,
    *,
    reserved: ResourceUsage | None = None,
) -> ExecutionAttempt:
    return ExecutionAttempt(
        attempt_id=attempt_id,
        task_id=task_id,
        submission_hash="c" * 40,
        job_hash="d" * 40,
        scheduler_job_id=None,
        cluster_id="cluster-a",
        raw_state="unsubmitted",
        normalized_state=NormalizedExecutionState.UNSUBMITTED,
        retry_index=0,
        reserved_budget=reserved or ResourceUsage(cpu_hours=1),
        used_budget=ResourceUsage(),
    )


def test_only_one_worker_leases_and_submits_then_expired_owner_is_safely_replaced(
    tmp_path: Path,
) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    ledger.record_attempt(attempt("attempt-1", "task-1"))
    backend = FakeBackend()
    start = datetime(2026, 9, 9, tzinfo=UTC)
    first = ExecutionWorker("worker-a", ledger, backend, lease_seconds=30)
    second = ExecutionWorker("worker-b", ledger, backend, lease_seconds=30)

    assert first.run_once("attempt-1", now=start) is True
    assert second.run_once("attempt-1", now=start + timedelta(seconds=1)) is False
    assert backend.submit_count == 1
    assert first.renew("attempt-1", now=start + timedelta(seconds=10)) is True

    restored_ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    restarted = ExecutionWorker("worker-c", restored_ledger, backend, lease_seconds=30)
    assert restarted.run_once("attempt-1", now=start + timedelta(seconds=41)) is True
    assert backend.submit_count == 1
    assert backend.reconcile_count == 1
    assert restarted.status("attempt-1").normalized_state is NormalizedExecutionState.RUNNING
    assert [event.sequence for event in restored_ledger.events("attempt-1")] == [1, 2]


def test_restart_reconciles_lost_submission_receipt_without_second_submit(
    tmp_path: Path,
) -> None:
    ledger_path = tmp_path / "execution.sqlite3"
    ledger = ExecutionLedger(ledger_path)
    ledger.register_task(task("task-1"))
    ledger.record_attempt(attempt("attempt-1", "task-1"))

    class LostReceiptBackend(FakeBackend):
        def __init__(self) -> None:
            super().__init__()
            self.remote_visible = False

        def submit(self, item: ExecutionAttempt) -> BackendObservation:
            self.submit_count += 1
            raise SubmissionUncertainError("scheduler accepted but receipt was lost")

        def reconcile_intent(self, item, intent):  # type: ignore[no-untyped-def]
            return BackendObservation("job-123", "waiting") if self.remote_visible else None

    backend = LostReceiptBackend()
    start = datetime(2026, 9, 9, tzinfo=UTC)
    first = ExecutionWorker("worker-a", ledger, backend, lease_seconds=10)
    assert first.run_once("attempt-1", now=start)
    assert backend.submit_count == 1
    assert ledger.get_attempt("attempt-1").normalized_state is (
        NormalizedExecutionState.SUBMISSION_UNCERTAIN
    )

    backend.remote_visible = True
    restarted = ExecutionWorker(
        "worker-b", ExecutionLedger(ledger_path), backend, lease_seconds=10
    )
    assert restarted.run_once("attempt-1", now=start + timedelta(seconds=11))
    assert backend.submit_count == 1
    current = restarted.status("attempt-1")
    assert current.scheduler_job_id == "job-123"
    assert current.normalized_state is NormalizedExecutionState.WAITING


def test_worker_requires_reserved_budget_and_finished_dependencies(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("parent"))
    ledger.record_attempt(attempt("parent-attempt", "parent"))
    ledger.register_task(task("child", ["parent"]))
    ledger.record_attempt(attempt("child-attempt", "child"))
    ledger.register_task(task("no-budget"))
    ledger.record_attempt(
        attempt("no-budget-attempt", "no-budget", reserved=ResourceUsage())
    )
    backend = FakeBackend()
    worker = ExecutionWorker("worker", ledger, backend)

    assert worker.run_once("child-attempt") is False
    assert worker.run_once("no-budget-attempt") is False
    assert backend.submit_count == 0

    ledger.append_state("parent-attempt", "finished")
    assert worker.run_once("child-attempt") is True
    assert backend.submit_count == 1


def test_status_query_outage_needs_attention_without_resubmission(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    ledger.record_attempt(attempt("attempt-1", "task-1"))
    backend = FakeBackend()
    start = datetime(2026, 9, 9, tzinfo=UTC)
    first = ExecutionWorker("worker-a", ledger, backend, lease_seconds=10)
    assert first.run_once("attempt-1", now=start) is True

    backend.status_unavailable = True
    restarted = ExecutionWorker("worker-b", ledger, backend, lease_seconds=10)
    assert restarted.run_once("attempt-1", now=start + timedelta(seconds=11)) is True

    current = restarted.status("attempt-1")
    assert current.raw_state == "unknown"
    assert current.normalized_state is NormalizedExecutionState.NEEDS_ATTENTION
    assert backend.submit_count == 1


def test_stale_status_failure_cannot_overwrite_replacement_worker_result(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    ledger.record_attempt(attempt("attempt-1", "task-1"))
    start = datetime(2026, 9, 9, tzinfo=UTC)
    backend = FakeBackend()
    worker = ExecutionWorker("old", ledger, backend, lease_seconds=10)
    worker.run_once("attempt-1", now=start)

    def delayed_failure(current: ExecutionAttempt) -> BackendObservation:
        replacement = ledger.acquire_lease(
            current.attempt_id, "replacement", now=start + timedelta(seconds=22),
            expires_at=start + timedelta(seconds=32),
        )
        assert isinstance(replacement, LeaseToken)
        ledger.append_state(current.attempt_id, "finished", lease_token=replacement)
        raise BackendStatusUnavailableError("late query failure")

    backend.reconcile = delayed_failure
    worker.run_once("attempt-1", now=start + timedelta(seconds=11))
    assert ledger.get_attempt("attempt-1").normalized_state is NormalizedExecutionState.FINISHED
    assert backend.submit_count == 1


def test_expired_worker_cannot_write_after_new_generation_takes_lease(
    tmp_path: Path,
) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    ledger.record_attempt(attempt("attempt-1", "task-1"))
    start = datetime(2026, 9, 9, tzinfo=UTC)
    first = ledger.acquire_lease(
        "attempt-1", "worker-a", now=start, expires_at=start + timedelta(seconds=10)
    )
    second = ledger.acquire_lease(
        "attempt-1",
        "worker-b",
        now=start + timedelta(seconds=11),
        expires_at=start + timedelta(seconds=21),
    )

    assert isinstance(first, LeaseToken)
    assert isinstance(second, LeaseToken)
    assert second.generation > first.generation
    assert ledger.is_current_lease(first) is False
    assert ledger.is_current_lease(second) is True
    assert ledger.renew_lease(
        first,
        now=start + timedelta(seconds=11),
        expires_at=start + timedelta(seconds=30),
    ) is False
    with pytest.raises(LedgerConflict, match="stale lease"):
        ledger.append_state("attempt-1", "running", lease_token=first)

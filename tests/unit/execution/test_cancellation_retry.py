from pathlib import Path

import pytest
from llm_materials.execution.control import (
    CancellationCoordinator,
    CancellationPhase,
    RetryBudgetError,
    RetryCoordinator,
)
from llm_materials.execution.ledger import ExecutionLedger
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.execution.worker import BackendObservation


class CancelBackend:
    def __init__(self, ledger: ExecutionLedger) -> None:
        self.ledger = ledger
        self.calls = 0

    def cancel(self, attempt: ExecutionAttempt) -> BackendObservation:
        intent = self.ledger.get_cancellation_intent(attempt.attempt_id)
        assert intent.phase is CancellationPhase.REQUESTED
        self.calls += 1
        return BackendObservation(attempt.scheduler_job_id, "cancelled")


class DelayedCancelBackend(CancelBackend):
    def cancel(self, attempt: ExecutionAttempt) -> BackendObservation:
        intent = self.ledger.get_cancellation_intent(attempt.attempt_id)
        assert intent.phase is CancellationPhase.REQUESTED
        self.calls += 1
        state = "running" if self.calls == 1 else "cancelled"
        return BackendObservation(attempt.scheduler_job_id, state)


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
    state: NormalizedExecutionState,
    *,
    scheduler_job_id: str | None = "job-1",
    retry_index: int = 0,
) -> ExecutionAttempt:
    return ExecutionAttempt(
        attempt_id=attempt_id,
        task_id=task_id,
        submission_hash="c" * 40,
        job_hash="d" * 40,
        scheduler_job_id=scheduler_job_id,
        cluster_id="cluster-a",
        raw_state=state.value.lower(),
        normalized_state=state,
        retry_index=retry_index,
        reserved_budget=ResourceUsage(cpu_hours=2, gpu_hours=1),
        used_budget=ResourceUsage(),
    )


@pytest.mark.parametrize(
    ("state", "backend_calls", "final_state"),
    [
        (NormalizedExecutionState.UNSUBMITTED, 0, NormalizedExecutionState.TERMINATED),
        (NormalizedExecutionState.WAITING, 1, NormalizedExecutionState.TERMINATED),
        (NormalizedExecutionState.RUNNING, 1, NormalizedExecutionState.TERMINATED),
        (NormalizedExecutionState.FINISHED, 0, NormalizedExecutionState.FINISHED),
        (NormalizedExecutionState.NEEDS_ATTENTION, 1, NormalizedExecutionState.TERMINATED),
    ],
)
def test_cancel_intent_precedes_backend_and_handles_all_all_states(
    tmp_path: Path,
    state: NormalizedExecutionState,
    backend_calls: int,
    final_state: NormalizedExecutionState,
) -> None:
    ledger = ExecutionLedger(tmp_path / state.value / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    job_id = None if state is NormalizedExecutionState.UNSUBMITTED else "job-1"
    ledger.record_attempt(attempt("attempt-1", "task-1", state, scheduler_job_id=job_id))
    backend = CancelBackend(ledger)

    coordinator = CancellationCoordinator(ledger, backend)
    result = coordinator.cancel(
        "attempt-1", reason="user requested cancellation"
    )

    assert result.phase is CancellationPhase.CONFIRMED
    assert backend.calls == backend_calls
    assert ledger.get_attempt("attempt-1").normalized_state is final_state
    assert coordinator.cancel(
        "attempt-1", reason="user requested cancellation"
    ) == result
    assert backend.calls == backend_calls


def test_partial_group_cancel_requires_user_decision(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    ledger.record_attempt(attempt("attempt-1", "task-1", NormalizedExecutionState.RUNNING))
    backend = CancelBackend(ledger)

    result = CancellationCoordinator(ledger, backend).cancel(
        "attempt-1",
        reason="cancel one task",
        requested_task_ids=["task-1"],
        grouped_task_ids=["task-1", "task-2"],
    )

    assert result.phase is CancellationPhase.NEEDS_USER_DECISION
    assert result.collateral_task_ids == ["task-2"]
    assert backend.calls == 0


def test_scheduler_cancellation_can_remain_pending_until_confirmed(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    ledger.record_attempt(attempt("attempt-1", "task-1", NormalizedExecutionState.RUNNING))
    backend = DelayedCancelBackend(ledger)
    coordinator = CancellationCoordinator(ledger, backend)

    pending = coordinator.cancel("attempt-1", reason="user requested cancellation")
    confirmed = coordinator.cancel("attempt-1", reason="user requested cancellation")

    assert pending.phase is CancellationPhase.REQUESTED
    assert confirmed.phase is CancellationPhase.CONFIRMED
    assert backend.calls == 2


def test_all_retry_sources_share_attempt_budget_and_cancel_blocks_retry(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    ledger.register_task(task("task-1"))
    first = attempt("attempt-1", "task-1", NormalizedExecutionState.FAILED)
    ledger.record_attempt(first)
    retries = RetryCoordinator(ledger, max_attempts=2)
    second = attempt(
        "attempt-2",
        "task-1",
        NormalizedExecutionState.UNSUBMITTED,
        scheduler_job_id=None,
        retry_index=1,
    )

    retries.record_retry("attempt-1", second, source="dpdispatcher")
    third = attempt(
        "attempt-3",
        "task-1",
        NormalizedExecutionState.UNSUBMITTED,
        scheduler_job_id=None,
        retry_index=2,
    )
    with pytest.raises(RetryBudgetError, match="max_attempts"):
        retries.record_retry("attempt-2", third, source="workflow")

    ledger.append_state("attempt-2", "failed")
    CancellationCoordinator(ledger, CancelBackend(ledger)).cancel(
        "attempt-2", reason="stop retries"
    )
    ledger.register_task(task("child", ["task-1"]))
    assert ledger.dependencies_finished("child") is False
    with pytest.raises(RetryBudgetError, match="cancel"):
        retries.record_retry("attempt-2", third, source="workflow")

    assert sum(item.reserved_budget.gpu_hours for item in ledger.attempts_for_task("task-1")) == 2

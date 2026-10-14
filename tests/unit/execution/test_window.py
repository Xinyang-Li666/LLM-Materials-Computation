from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from filelock import FileLock
from llm_materials.execution.ledger import ExecutionLedger
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.execution.window import SlidingWindowController, WindowBusy
from llm_materials.execution.worker import BackendObservation, ExecutionWorker


def _attempt(name: str) -> ExecutionAttempt:
    return ExecutionAttempt(
        attempt_id=name,
        task_id=name.replace("attempt", "task"),
        submission_hash="a" * 40,
        job_hash="b" * 40,
        scheduler_job_id=None,
        cluster_id="cluster-a",
        raw_state="unsubmitted",
        normalized_state=NormalizedExecutionState.UNSUBMITTED,
        retry_index=0,
        reserved_budget=ResourceUsage(cpu_hours=1),
        used_budget=ResourceUsage(),
    )


class FakeWorker:
    def __init__(self, attempts: list[ExecutionAttempt]) -> None:
        self.attempts = {item.attempt_id: item for item in attempts}
        self.calls: list[str] = []
        self.finish_active = False

    def status(self, attempt_id: str) -> ExecutionAttempt:
        return self.attempts[attempt_id]

    def run_once(self, attempt_id: str) -> bool:
        current = self.attempts[attempt_id]
        self.calls.append(attempt_id)
        if current.normalized_state is NormalizedExecutionState.UNSUBMITTED:
            self.attempts[attempt_id] = current.model_copy(
                update={
                    "raw_state": "waiting",
                    "normalized_state": NormalizedExecutionState.WAITING,
                    "scheduler_job_id": f"job-{attempt_id}",
                }
            )
        elif self.finish_active and current.normalized_state in {
            NormalizedExecutionState.WAITING,
            NormalizedExecutionState.RUNNING,
        }:
            self.attempts[attempt_id] = current.model_copy(
                update={
                    "raw_state": "finished",
                    "normalized_state": NormalizedExecutionState.FINISHED,
                }
            )
        return True


def test_window_counts_queued_and_running_and_refills_after_terminal(tmp_path: Path) -> None:
    ids = ["attempt-1", "attempt-2", "attempt-3"]
    worker = FakeWorker([_attempt(item) for item in ids])
    status_path = tmp_path / "status.json"
    controller = SlidingWindowController(
        worker,
        max_unfinished=2,
        lock_path=tmp_path / "w.lock",
        status_path=status_path,
    )

    first = controller.run_cycle(ids)
    repeated = controller.run_cycle(ids)
    worker.finish_active = True
    refilled = controller.run_cycle(ids)

    assert first.active_count == 2
    assert first.unsubmitted_count == 1
    assert repeated.active_count == 2
    assert worker.calls[:2] == ["attempt-1", "attempt-2"]
    assert refilled.scheduler_success_count == 2
    assert refilled.active_count == 1
    assert refilled.unsubmitted_count == 0
    assert json.loads(status_path.read_text(encoding="utf-8"))["phase"] == "executing"


def test_uncertain_state_holds_slot_and_pauses_refill(tmp_path: Path) -> None:
    ids = ["attempt-1", "attempt-2"]
    worker = FakeWorker([_attempt(item) for item in ids])
    worker.attempts[ids[0]] = worker.attempts[ids[0]].model_copy(
        update={
            "raw_state": "unknown",
            "normalized_state": NormalizedExecutionState.NEEDS_ATTENTION,
        }
    )
    controller = SlidingWindowController(worker, max_unfinished=2, lock_path=tmp_path / "w.lock")

    status = controller.run_cycle(ids)

    assert status.refill_paused is True
    assert status.phase == "needs_attention"
    assert status.active_count == 1
    assert status.unsubmitted_count == 1
    assert "attempt-2" not in worker.calls


def test_reconcile_only_checks_active_attempts_without_refilling(tmp_path: Path) -> None:
    ids = ["attempt-1", "attempt-2"]
    worker = FakeWorker([_attempt(item) for item in ids])
    worker.attempts[ids[0]] = worker.attempts[ids[0]].model_copy(
        update={
            "raw_state": "waiting",
            "normalized_state": NormalizedExecutionState.WAITING,
            "scheduler_job_id": "job-attempt-1",
        }
    )
    status_path = tmp_path / "status.json"
    controller = SlidingWindowController(
        worker,
        max_unfinished=2,
        lock_path=tmp_path / "w.lock",
        status_path=status_path,
    )

    status = controller.run_cycle(ids, reconcile_only=True)

    assert worker.calls == ["attempt-1"]
    assert status.reconcile_only is True
    assert status.active_count == 1
    assert status.unsubmitted_count == 1
    assert json.loads(status_path.read_text(encoding="utf-8"))["reconcile_only"] is True


def test_scheduler_completion_is_not_scientific_acceptance(tmp_path: Path) -> None:
    ids = ["attempt-1"]
    worker = FakeWorker([_attempt(ids[0])])
    worker.attempts[ids[0]] = worker.attempts[ids[0]].model_copy(
        update={
            "raw_state": "finished",
            "normalized_state": NormalizedExecutionState.FINISHED,
        }
    )
    controller = SlidingWindowController(worker, max_unfinished=1, lock_path=tmp_path / "w.lock")

    status = controller.run_cycle(ids)

    assert status.phase == "scheduler_complete_awaiting_output_validation"
    assert status.scheduler_success_count == 1
    assert status.output_complete_count == 0
    assert status.scientifically_accepted_count == 0


@pytest.mark.parametrize(
    "state", [NormalizedExecutionState.FAILED, NormalizedExecutionState.TERMINATED]
)
def test_failed_member_pauses_window_refill(tmp_path: Path, state) -> None:
    ids = ["attempt-1", "attempt-2"]
    worker = FakeWorker([_attempt(item) for item in ids])
    worker.attempts[ids[0]] = worker.attempts[ids[0]].model_copy(
        update={"raw_state": state.value.lower(), "normalized_state": state}
    )
    controller = SlidingWindowController(worker, max_unfinished=2, lock_path=tmp_path / "w.lock")
    status = controller.run_cycle(ids)
    assert status.refill_paused
    assert not worker.calls


class LedgerBackend:
    def __init__(self) -> None:
        self.submitted: list[str] = []

    def submit(self, attempt: ExecutionAttempt) -> BackendObservation:
        self.submitted.append(attempt.attempt_id)
        return BackendObservation(f"job-{attempt.attempt_id}", "waiting")

    def reconcile(self, attempt: ExecutionAttempt) -> BackendObservation:
        return BackendObservation(attempt.scheduler_job_id, "waiting")

    def reconcile_intent(self, attempt, intent):  # type: ignore[no-untyped-def]
        del attempt, intent
        return None


def test_window_composes_with_durable_worker_without_duplicate_submit(tmp_path: Path) -> None:
    ledger = ExecutionLedger(tmp_path / "execution.sqlite3")
    attempts = [_attempt("attempt-1"), _attempt("attempt-2")]
    for item in attempts:
        ledger.register_task(
            ExecutionTask(
                task_id=item.task_id,
                run_id="round-1",
                command="lmp -in in.lammps",
                work_path=f"tasks/{item.task_id}",
                forward_files=["in.lammps"],
                backward_files=["trajectory.lammpstrj"],
                expected_outputs=["trajectory.lammpstrj"],
                input_hash="c" * 64,
                approval_hash="d" * 64,
                dependencies=[],
            )
        )
        ledger.record_attempt(item)
    backend = LedgerBackend()
    worker = ExecutionWorker("window-worker", ledger, backend)
    controller = SlidingWindowController(
        worker, max_unfinished=1, lock_path=tmp_path / "window.lock"
    )

    first = controller.run_cycle([item.attempt_id for item in attempts])
    second = controller.run_cycle([item.attempt_id for item in attempts])

    assert first.active_count == 1
    assert second.active_count == 1
    assert backend.submitted == ["attempt-1"]


def test_reconcile_only_recovers_unsubmitted_attempt_with_durable_intent(
    tmp_path: Path,
) -> None:
    ledger_path = tmp_path / "execution.sqlite3"
    ledger = ExecutionLedger(ledger_path)
    item = _attempt("attempt-1")
    ledger.register_task(
        ExecutionTask(
            task_id=item.task_id,
            run_id="round-1",
            command="lmp -in in.lammps",
            work_path="tasks/task-1",
            forward_files=["in.lammps"],
            backward_files=["trajectory.lammpstrj"],
            expected_outputs=["trajectory.lammpstrj"],
            input_hash="c" * 64,
            approval_hash="d" * 64,
            dependencies=[],
        )
    )
    ledger.record_attempt(item)
    old = datetime(2026, 1, 1, tzinfo=UTC)
    lease = ledger.acquire_lease(
        item.attempt_id,
        "previous-process",
        now=old,
        expires_at=old + timedelta(seconds=1),
    )
    assert lease is not None
    ledger.record_submission_intent(item, lease_token=lease)

    class AcceptedBackend(LedgerBackend):
        def reconcile_intent(self, attempt, intent):  # type: ignore[no-untyped-def]
            del attempt, intent
            return BackendObservation("job-recovered", "waiting")

    backend = AcceptedBackend()
    worker = ExecutionWorker("new-process", ExecutionLedger(ledger_path), backend)
    controller = SlidingWindowController(
        worker, max_unfinished=1, lock_path=tmp_path / "window.lock"
    )
    status = controller.run_cycle([item.attempt_id], reconcile_only=True)

    assert backend.submitted == []
    assert worker.status(item.attempt_id).scheduler_job_id == "job-recovered"
    assert status.active_count == 1


def test_second_controller_cannot_enter_same_batch_cycle(tmp_path: Path) -> None:
    worker = FakeWorker([_attempt("attempt-1")])
    lock_path = tmp_path / "window.lock"
    controller = SlidingWindowController(worker, max_unfinished=1, lock_path=lock_path)

    with FileLock(lock_path), pytest.raises(WindowBusy, match="another controller"):
        controller.run_cycle(["attempt-1"])

from datetime import UTC, datetime, timedelta
from pathlib import Path

from llm_materials.execution.ledger import ExecutionLedger, SubmissionIntentPhase
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.execution.worker import (
    BackendObservation,
    ExecutionWorker,
    SubmissionUncertainError,
)


class AcceptedWithoutResponseBackend:
    def __init__(self) -> None:
        self.submit_count = 0
        self.receipt_visible = False

    def submit(self, attempt: ExecutionAttempt) -> BackendObservation:
        self.submit_count += 1
        raise SubmissionUncertainError("scheduler accepted but response was lost")

    def reconcile_intent(self, attempt, intent):
        if self.receipt_visible:
            return BackendObservation("job-777", "waiting")
        return None

    def reconcile(self, attempt: ExecutionAttempt) -> BackendObservation:
        return BackendObservation(attempt.scheduler_job_id, "waiting")


class LeaseStealingBackend(AcceptedWithoutResponseBackend):
    def __init__(self, ledger: ExecutionLedger, takeover_at: datetime) -> None:
        super().__init__()
        self.ledger = ledger
        self.takeover_at = takeover_at

    def submit(self, attempt: ExecutionAttempt) -> BackendObservation:
        self.submit_count += 1
        token = self.ledger.acquire_lease(
            attempt.attempt_id,
            "worker-b",
            now=self.takeover_at,
            expires_at=self.takeover_at + timedelta(seconds=10),
        )
        assert token is not None
        self.receipt_visible = True
        return BackendObservation("job-lease", "waiting")

    def reconcile_intent(self, attempt, intent):
        return BackendObservation("job-lease", "waiting")


def setup_ledger(path: Path) -> ExecutionLedger:
    ledger = ExecutionLedger(path)
    ledger.register_task(
        ExecutionTask(
            task_id="task-1",
            run_id="run-1",
            execution_profile_id="test-profile",
            execution_profile_hash="c" * 64,
            command="lmp -in in.lammps",
            work_path="runs/task-1",
            forward_files=["in.lammps"],
            backward_files=["result.json"],
            expected_outputs=["result.json"],
            input_hash="a" * 64,
            approval_hash="b" * 64,
            dependencies=[],
        )
    )
    ledger.record_attempt(
        ExecutionAttempt(
            attempt_id="attempt-1",
            task_id="task-1",
            submission_hash="c" * 40,
            job_hash="d" * 40,
            scheduler_job_id=None,
            cluster_id="cluster-a",
            raw_state="unsubmitted",
            normalized_state=NormalizedExecutionState.UNSUBMITTED,
            retry_index=0,
            reserved_budget=ResourceUsage(cpu_hours=1),
            used_budget=ResourceUsage(),
        )
    )
    return ledger


def test_uncertain_submit_is_reconciled_without_a_second_scheduler_job(
    tmp_path: Path,
) -> None:
    path = tmp_path / "execution.sqlite3"
    ledger = setup_ledger(path)
    backend = AcceptedWithoutResponseBackend()
    worker = ExecutionWorker("worker-a", ledger, backend, lease_seconds=10)
    start = datetime(2026, 9, 9, tzinfo=UTC)

    assert worker.run_once("attempt-1", now=start) is True
    uncertain = worker.status("attempt-1")
    intent = ledger.get_submission_intent("attempt-1")
    assert uncertain.normalized_state is NormalizedExecutionState.SUBMISSION_UNCERTAIN
    assert intent.phase is SubmissionIntentPhase.UNCERTAIN
    assert intent.scheduler_job_id is None
    assert backend.submit_count == 1

    backend.receipt_visible = True
    restarted = ExecutionWorker(
        "worker-b", ExecutionLedger(path), backend, lease_seconds=10
    )
    assert restarted.run_once("attempt-1", now=start + timedelta(seconds=11)) is True
    recovered = restarted.status("attempt-1")
    receipt = restarted.ledger.get_submission_intent("attempt-1")

    assert backend.submit_count == 1
    assert recovered.scheduler_job_id == "job-777"
    assert recovered.normalized_state is NormalizedExecutionState.WAITING
    assert receipt.phase is SubmissionIntentPhase.RECEIVED
    assert receipt.scheduler_job_id == "job-777"


def test_repeated_intent_for_same_attempt_is_idempotent(tmp_path: Path) -> None:
    ledger = setup_ledger(tmp_path / "execution.sqlite3")
    attempt = ledger.get_attempt("attempt-1")

    first = ledger.record_submission_intent(attempt)
    second = ledger.record_submission_intent(attempt)

    assert first == second
    assert len(ledger.submission_intents()) == 1


def test_restart_after_intent_recorded_reconciles_before_any_submit(
    tmp_path: Path,
) -> None:
    ledger = setup_ledger(tmp_path / "execution.sqlite3")
    ledger.record_submission_intent(ledger.get_attempt("attempt-1"))
    backend = AcceptedWithoutResponseBackend()
    backend.receipt_visible = True

    worker = ExecutionWorker("worker-b", ledger, backend, lease_seconds=10)
    assert worker.run_once(
        "attempt-1", now=datetime(2026, 9, 9, tzinfo=UTC)
    ) is True

    assert backend.submit_count == 0
    assert worker.status("attempt-1").scheduler_job_id == "job-777"


def test_lease_expiry_during_submit_fences_old_worker_and_reconciles_once(
    tmp_path: Path,
) -> None:
    ledger = setup_ledger(tmp_path / "execution.sqlite3")
    start = datetime(2026, 9, 9, tzinfo=UTC)
    backend = LeaseStealingBackend(ledger, start + timedelta(seconds=11))
    first = ExecutionWorker("worker-a", ledger, backend, lease_seconds=10)

    assert first.run_once("attempt-1", now=start) is True
    fenced = ledger.get_attempt("attempt-1")
    assert fenced.scheduler_job_id is None
    assert fenced.normalized_state is NormalizedExecutionState.UNSUBMITTED

    second = ExecutionWorker("worker-b", ledger, backend, lease_seconds=10)
    assert second.run_once("attempt-1", now=start + timedelta(seconds=12)) is True
    recovered = ledger.get_attempt("attempt-1")

    assert backend.submit_count == 1
    assert recovered.scheduler_job_id == "job-lease"
    assert recovered.normalized_state is NormalizedExecutionState.WAITING

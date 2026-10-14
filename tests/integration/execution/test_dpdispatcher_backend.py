from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
from llm_materials.execution.dpdispatcher_backend import DPDispatcherExecutionBackend
from llm_materials.execution.models import (
    ExecutionAttempt,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.execution.worker import (
    BackendStatusUnavailableError,
    SubmissionUncertainError,
)


def attempt() -> ExecutionAttempt:
    return ExecutionAttempt(
        attempt_id="attempt-1",
        task_id="task-1",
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


class FakeMachine:
    def __init__(self) -> None:
        self.killed: list[str] = []

    def kill(self, job: Any) -> None:
        self.killed.append(job.job_id)
        job.job_state = SimpleNamespace(name="terminated")


class FakeSubmission:
    def __init__(
        self, *, fail_after_receipt: bool = False, status_error: bool = False
    ) -> None:
        self.machine = FakeMachine()
        self.submission_hash = "a" * 40
        self.job = SimpleNamespace(
            job_id=None,
            job_hash="b" * 40,
            job_state=SimpleNamespace(name="unsubmitted"),
        )
        self.belonging_jobs = [self.job]
        self.fail_after_receipt = fail_after_receipt
        self.status_error = status_error
        self.run_arguments: dict[str, object] = {}
        self.recovered = 0

    def run_submission(self, **kwargs: object) -> None:
        self.run_arguments = kwargs
        self.job.job_id = "8123"
        self.job.job_state = SimpleNamespace(name="waiting")
        if self.fail_after_receipt:
            raise ConnectionError("response lost")

    def update_submission_state(self) -> None:
        if self.status_error:
            raise ConnectionError("scheduler query unavailable")
        if self.job.job_id and self.job.job_state.name != "terminated":
            self.job.job_state = SimpleNamespace(name="running")

    def try_recover_from_json(self) -> None:
        self.recovered += 1


@dataclass
class FakePrepared:
    submission: FakeSubmission


class FakePreparedStore:
    def __init__(self, submission: FakeSubmission) -> None:
        self.value = FakePrepared(submission)
        self.checkpoints = 0
        self.validations = 0

    def prepared(self, _attempt_id: str) -> FakePrepared:
        return self.value

    def checkpoint(self, _attempt_id: str) -> None:
        self.checkpoints += 1

    def validate_prepared(self, _attempt_id: str) -> None:
        self.validations += 1


def test_submit_is_non_blocking_and_checkpoints_scheduler_receipt() -> None:
    submission = FakeSubmission()
    store = FakePreparedStore(submission)

    observed = DPDispatcherExecutionBackend(store).submit(attempt())

    assert submission.run_arguments == {"exit_on_submit": True, "clean": False}
    assert observed.scheduler_job_id == "8123"
    assert observed.raw_state == "waiting"
    assert store.checkpoints == 1
    assert store.validations == 1


def test_lost_submit_response_is_uncertain_but_reconcilable() -> None:
    submission = FakeSubmission(fail_after_receipt=True)
    store = FakePreparedStore(submission)
    backend = DPDispatcherExecutionBackend(store)

    with pytest.raises(SubmissionUncertainError, match="response lost"):
        backend.submit(attempt())

    observed = backend.reconcile_intent(attempt(), SimpleNamespace())  # type: ignore[arg-type]
    assert observed is not None
    assert observed.scheduler_job_id == "8123"
    assert submission.recovered == 1


def test_reconcile_and_cancel_use_dpdispatcher_job_object() -> None:
    submission = FakeSubmission()
    submission.job.job_id = "8123"
    submission.job.job_state = SimpleNamespace(name="waiting")
    store = FakePreparedStore(submission)
    backend = DPDispatcherExecutionBackend(store)

    running = backend.reconcile(attempt())
    cancelled = backend.cancel(attempt())

    assert running.raw_state == "running"
    assert cancelled.raw_state == "terminated"
    assert submission.machine.killed == ["8123"]
    assert store.checkpoints == 2


def test_reconcile_translates_scheduler_query_failure() -> None:
    submission = FakeSubmission(status_error=True)
    submission.job.job_id = "8123"
    store = FakePreparedStore(submission)

    with pytest.raises(BackendStatusUnavailableError, match="scheduler query unavailable"):
        DPDispatcherExecutionBackend(store).reconcile(attempt())


@pytest.mark.parametrize("changed", ["submission", "job"])
def test_recovered_identity_mismatch_pauses_before_submit_or_reconcile(
    changed: str,
) -> None:
    submission = FakeSubmission()
    if changed == "submission":
        submission.submission_hash = "c" * 40
    else:
        submission.job.job_hash = "d" * 40
    backend = DPDispatcherExecutionBackend(FakePreparedStore(submission))

    with pytest.raises(BackendStatusUnavailableError, match="identity"):
        backend.submit(attempt())
    with pytest.raises(BackendStatusUnavailableError, match="identity"):
        backend.reconcile(attempt())
    assert submission.run_arguments == {}

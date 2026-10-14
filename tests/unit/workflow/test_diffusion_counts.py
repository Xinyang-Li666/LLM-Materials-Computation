from copy import deepcopy

from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.workflow.diffusion_counts import summarize_diffusion_workload
from llm_materials.workflow.diffusion_models import DiffusionPreparationSnapshot

from tests.unit.workflow.test_diffusion_runtime_models import _analysis, _snapshot_data


def test_workload_counts_separate_state_route_replica_stage_and_job_units():
    data = _snapshot_data()
    second = deepcopy(data["cases"][0])
    second["case_id"] = "case-b"
    second["parameters"]["protocol"] = "staged_nve"
    second["parameters"]["nve_pre_equilibration_steps"] = 100
    data["cases"].append(second)
    data["model_evidence"]["allowed_case_ids"].append("case-b")
    data["analysis_requests"].append(_analysis("case-b"))
    snapshot = DiffusionPreparationSnapshot.model_validate(data)
    task = ExecutionTask(
        task_id="case-a-npt",
        run_id="p1",
        command="lmp_mpi -in input.lammps",
        work_path="work/a",
        forward_files=["input.lammps"],
        backward_files=["log.lammps"],
        expected_outputs=["log.lammps"],
        input_hash="a" * 64,
        approval_hash="b" * 64,
        dependencies=[],
    )
    result = summarize_diffusion_workload(snapshot, (task,))
    assert result.state_points == 1
    assert result.routes == 2
    assert result.replicas == 4
    assert result.stage_instances == result.planned_tasks == 1
    assert result.scheduler_jobs == result.submission_attempts == result.retry_attempts == 0


def test_uncertain_submission_does_not_report_scheduler_job_count_as_zero():
    snapshot = DiffusionPreparationSnapshot.model_validate(_snapshot_data())
    task = ExecutionTask(
        task_id="task-uncertain",
        run_id="p1",
        command="lmp_mpi -in input.lammps",
        work_path="work/uncertain",
        forward_files=["input.lammps"],
        backward_files=["log.lammps"],
        expected_outputs=["log.lammps"],
        input_hash="c" * 64,
        approval_hash="b" * 64,
        dependencies=[],
    )
    attempt = ExecutionAttempt(
        attempt_id="attempt-uncertain",
        task_id=task.task_id,
        submission_hash="a" * 40,
        job_hash="b" * 40,
        scheduler_job_id=None,
        cluster_id="site-a",
        raw_state="unknown",
        normalized_state=NormalizedExecutionState.SUBMISSION_UNCERTAIN,
        retry_index=0,
        reserved_budget=ResourceUsage(),
        used_budget=ResourceUsage(),
    )
    result = summarize_diffusion_workload(snapshot, (task,), (attempt,))
    assert result.planned_tasks == 1
    assert result.scheduler_jobs is None
    assert result.submission_attempts == 1

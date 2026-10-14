"""Submit and cancel a bounded DPDispatcher/Slurm acceptance job."""

import argparse
import json
import time
from pathlib import Path

from dpdispatcher import Machine, Resources, Submission, Task  # type: ignore[import-untyped]


def state_name(value: object) -> str:
    return str(getattr(value, "name", value)).lower()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--queue", required=True)
    args = parser.parse_args()

    root = args.root.resolve()
    work_base = root / "work"
    task_dir = work_base / "task"
    task_dir.mkdir(parents=True, exist_ok=False)
    payload_source = Path(__file__).parent / "fixtures" / "cancel_payload.sh"
    (task_dir / "cancel_payload.sh").write_bytes(payload_source.read_bytes())

    machine = Machine.load_from_dict(
        {
            "batch_type": "Slurm",
            "context_type": "LocalContext",
            "local_root": str(root / "local"),
            "remote_root": str(root / "remote"),
            "retry_count": 0,
        }
    )
    resources = Resources(
        number_node=1,
        cpu_per_node=1,
        gpu_per_node=0,
        queue_name=args.queue,
        group_size=1,
        custom_flags=["#SBATCH --time=00:10:00"],
    )
    task = Task(
        command="bash cancel_payload.sh",
        task_work_path="task",
        forward_files=["cancel_payload.sh"],
        backward_files=[],
        outlog="stdout.log",
        errlog="stderr.log",
    )
    submission = Submission(
        work_base=str(work_base),
        machine=machine,
        resources=resources,
        task_list=[task],
    )
    submission.run_submission(exit_on_submit=True, clean=False, check_interval=2)
    job = submission.belonging_jobs[0]
    submitted_state = state_name(job.job_state)
    machine.kill(job)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job.get_job_state()
        if state_name(job.job_state) in {"terminated", "finished"}:
            break
        time.sleep(1)
    final_state = state_name(job.job_state)
    summary = {
        "submission_hash": submission.submission_hash,
        "job_hash": job.job_hash,
        "scheduler_job_id": str(job.job_id),
        "submitted_state": submitted_state,
        "final_state": final_state,
    }
    (root / "cancellation-result.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, sort_keys=True))
    if final_state != "terminated":
        raise SystemExit(1)


if __name__ == "__main__":
    main()

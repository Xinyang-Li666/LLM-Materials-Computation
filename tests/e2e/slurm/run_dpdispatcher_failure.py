"""Verify that a failing Slurm task is not reported as successful."""

import argparse
import json
from pathlib import Path

from dpdispatcher import Machine, Resources, Submission, Task  # type: ignore[import-untyped]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--queue", required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    work_base = root / "work"
    task_dir = work_base / "task"
    task_dir.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).parent / "fixtures" / "failure_payload.sh"
    (task_dir / "failure_payload.sh").write_bytes(source.read_bytes())
    machine = Machine.load_from_dict(
        {
            "batch_type": "Slurm",
            "context_type": "LocalContext",
            "local_root": str(root / "local"),
            "remote_root": str(root / "remote"),
            "retry_count": 0,
        }
    )
    submission = Submission(
        work_base=str(work_base),
        machine=machine,
        resources=Resources(
            number_node=1,
            cpu_per_node=1,
            gpu_per_node=0,
            queue_name=args.queue,
            group_size=1,
            custom_flags=["#SBATCH --time=00:02:00"],
        ),
        task_list=[
            Task(
                command="bash failure_payload.sh",
                task_work_path="task",
                forward_files=["failure_payload.sh"],
                backward_files=[],
                outlog="stdout.log",
                errlog="stderr.log",
            )
        ],
    )
    caught: str | None = None
    try:
        submission.run_submission(clean=False, check_interval=2)
    except RuntimeError as exc:
        caught = type(exc).__name__
    job = submission.belonging_jobs[0]
    summary = {
        "scheduler_job_id": str(job.job_id),
        "job_state": getattr(job.job_state, "name", str(job.job_state)),
        "exception": caught,
        "retry_count": machine.retry_count,
    }
    (root / "failure-result.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, sort_keys=True))
    if summary["job_state"] != "terminated" or caught is None:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

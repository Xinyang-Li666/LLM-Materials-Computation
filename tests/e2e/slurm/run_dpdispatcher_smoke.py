"""Run a bounded, non-material DPDispatcher/Slurm acceptance job."""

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
    payload_source = Path(__file__).parent / "fixtures" / "payload.sh"
    (task_dir / "payload.sh").write_bytes(payload_source.read_bytes())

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
        custom_flags=["#SBATCH --time=00:02:00"],
    )
    task = Task(
        command="bash payload.sh",
        task_work_path="task",
        forward_files=["payload.sh"],
        backward_files=["result.json"],
        outlog="stdout.log",
        errlog="stderr.log",
    )
    submission = Submission(
        work_base=str(work_base),
        machine=machine,
        resources=resources,
        task_list=[task],
    )
    result = submission.run_submission(clean=False, check_interval=2)
    job = submission.belonging_jobs[0]
    summary = {
        "submission_hash": submission.submission_hash,
        "job_hash": job.job_hash,
        "scheduler_job_id": str(job.job_id),
        "job_state": getattr(job.job_state, "name", str(job.job_state)),
        "result": json.loads((task_dir / "result.json").read_text(encoding="utf-8")),
    }
    (root / "acceptance-result.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, sort_keys=True))
    if result is None or summary["job_state"] != "finished":
        raise SystemExit(1)


if __name__ == "__main__":
    main()

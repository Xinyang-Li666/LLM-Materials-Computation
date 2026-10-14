"""Two-process DPDispatcher recovery test for disconnect and worker restart."""

import argparse
import json
from pathlib import Path

from dpdispatcher import Machine, Resources, Submission, Task  # type: ignore[import-untyped]


def create_submission(root: Path, queue: str) -> Submission:
    work_base = root / "work"
    task_dir = work_base / "task"
    task_dir.mkdir(parents=True, exist_ok=False)
    payload_source = Path(__file__).parent / "fixtures" / "recovery_payload.sh"
    (task_dir / "recovery_payload.sh").write_bytes(payload_source.read_bytes())
    machine = Machine.load_from_dict(
        {
            "batch_type": "Slurm",
            "context_type": "LocalContext",
            "local_root": str(root / "local"),
            "remote_root": str(root / "remote"),
            "retry_count": 0,
        }
    )
    return Submission(
        work_base=str(work_base),
        machine=machine,
        resources=Resources(
            number_node=1,
            cpu_per_node=1,
            gpu_per_node=0,
            queue_name=queue,
            group_size=1,
            custom_flags=["#SBATCH --time=00:03:00"],
        ),
        task_list=[
            Task(
                command="bash recovery_payload.sh",
                task_work_path="task",
                forward_files=["recovery_payload.sh"],
                backward_files=["result.json"],
                outlog="stdout.log",
                errlog="stderr.log",
            )
        ],
    )


def checkpoint(path: Path, submission: Submission) -> None:
    path.write_text(
        json.dumps(submission.serialize(), indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def submit(root: Path, queue: str) -> None:
    submission = create_submission(root, queue)
    submission.run_submission(exit_on_submit=True, clean=False, check_interval=2)
    checkpoint(root / "checkpoint.json", submission)
    job = submission.belonging_jobs[0]
    print(json.dumps({"scheduler_job_id": str(job.job_id), "phase": "submitted"}))


def recover(root: Path) -> None:
    payload = json.loads((root / "checkpoint.json").read_text(encoding="utf-8"))
    submission = Submission.deserialize(payload)
    submission.submission_hash = submission.get_hash()
    submission.bind_machine(submission.machine)
    original_job_id = str(submission.belonging_jobs[0].job_id)
    submission.run_submission(clean=False, check_interval=2)
    job = submission.belonging_jobs[0]
    result = json.loads(
        (root / "work" / "task" / "result.json").read_text(encoding="utf-8")
    )
    summary = {
        "original_job_id": original_job_id,
        "recovered_job_id": str(job.job_id),
        "job_state": getattr(job.job_state, "name", str(job.job_state)),
        "result": result,
    }
    (root / "recovery-result.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, sort_keys=True))
    if original_job_id != str(job.job_id) or summary["job_state"] != "finished":
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("submit", "recover"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--queue")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.phase == "submit":
        if args.queue is None:
            parser.error("--queue is required during submit")
        root.mkdir(parents=True, exist_ok=False)
        submit(root, args.queue)
    else:
        recover(root)


if __name__ == "__main__":
    main()

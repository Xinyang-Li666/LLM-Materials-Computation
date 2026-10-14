"""Submit one hash-approved DeepMD/LAMMPS run-0 job through DPDispatcher."""

import argparse
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, cast

from dpdispatcher import Machine, Resources, Submission, Task  # type: ignore[import-untyped]

PACKAGE_FILES = (
    "in.run0.lammps",
    "model-contract.json",
    "potential.mod",
    "preflight-manifest.json",
    "structure.data",
    "structure.source.vasp",
)
RESULT_FILES = ("log.lammps", "run0.dump", "stdout.log", "stderr.log")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_package(package: Path, model: Path, approved_manifest_sha256: str) -> dict[str, Any]:
    manifest_path = package / "preflight-manifest.json"
    if sha256(manifest_path) != approved_manifest_sha256:
        raise ValueError("preflight manifest does not match the user-approved SHA256")
    manifest = cast(dict[str, Any], json.loads(manifest_path.read_text(encoding="utf-8")))
    if manifest["status"] != "awaiting_user_submission_approval":
        raise ValueError("unexpected preflight approval status")
    if manifest["intended_use"] != "technical_run0_only":
        raise ValueError("package is not restricted to technical_run0_only")
    if sha256(model) != manifest["model_sha256"]:
        raise ValueError("server model SHA256 does not match the approved manifest")
    for filename, expected_hash in {
        **manifest["review_inputs_sha256"],
        **manifest["generated_sha256"],
    }.items():
        if sha256(package / filename) != expected_hash:
            raise ValueError(f"approved package hash mismatch: {filename}")
    return manifest


def write_json(path: Path, payload: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True)
        stream.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--approved-manifest-sha256", required=True)
    parser.add_argument("--queue", default="ty_normal")
    parser.add_argument("--env-script", type=Path, required=True)
    parser.add_argument("--hyhal-bind", type=Path, required=True)
    args = parser.parse_args()

    root = args.root.resolve()
    package = args.package.resolve()
    model = args.model.resolve()
    manifest = validate_package(package, model, args.approved_manifest_sha256)

    work_base = root / "local" / "work"
    task_dir = work_base / "task"
    task_dir.mkdir(parents=True, exist_ok=False)
    for filename in PACKAGE_FILES:
        shutil.copy2(package / filename, task_dir / filename)
    model_link = work_base / model.name
    os.symlink(model, model_link)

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
        module_purge=True,
        source_list=[str(args.env_script.resolve())],
        custom_flags=["#SBATCH -c 8", "#SBATCH -x d08r1n05", "#SBATCH --time=00:05:00"],
        kwargs={"custom_gpu_line": "#SBATCH --gres=dcu:1"},
    )
    command = (
        "srun --mpi=pmix_v3 singularity exec "
        f"--bind {args.hyhal_bind.resolve()}:/opt/hyhal "
        "--bind /public/software/apprepo ${WHERE_IS_SIF} "
        "bash -lc 'source /opt/env.sh; lmp_mpi -i in.run0.lammps'"
    )
    task = Task(
        command=command,
        task_work_path="task",
        forward_files=["in.run0.lammps", "potential.mod", "structure.data"],
        backward_files=list(RESULT_FILES),
        outlog="stdout.log",
        errlog="stderr.log",
    )
    submission = Submission(
        work_base=str(work_base),
        machine=machine,
        resources=resources,
        forward_common_files=[model.name],
        task_list=[task],
    )

    started = time.time()
    error: str | None = None
    try:
        submission.run_submission(clean=False, check_interval=2)
    except Exception as caught:  # Preserve evidence before surfacing the failure.
        error = f"{type(caught).__name__}: {caught}"
    elapsed = time.time() - started

    job = submission.belonging_jobs[0]
    result_hashes = {
        filename: sha256(task_dir / filename)
        for filename in RESULT_FILES
        if (task_dir / filename).is_file()
    }
    summary = {
        "approved_manifest_sha256": args.approved_manifest_sha256,
        "elapsed_seconds": elapsed,
        "error": error,
        "job_hash": job.job_hash,
        "job_state": getattr(job.job_state, "name", str(job.job_state)),
        "model_sha256": manifest["model_sha256"],
        "resource_request": manifest["resource_request"],
        "result_sha256": result_hashes,
        "scheduler_job_id": str(job.job_id),
        "submission_hash": submission.submission_hash,
    }
    write_json(root / "acceptance-result.json", summary)
    print(json.dumps(summary, sort_keys=True))
    if error is not None or summary["job_state"] != "finished":
        raise SystemExit(1)
    missing = sorted(set(RESULT_FILES) - set(result_hashes))
    if missing:
        raise SystemExit(f"missing expected result files: {', '.join(missing)}")


if __name__ == "__main__":
    main()

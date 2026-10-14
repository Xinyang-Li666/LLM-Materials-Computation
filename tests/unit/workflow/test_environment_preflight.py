from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from llm_materials.execution.collection import ExecutionArtifact, ExecutionArtifactManifest
from llm_materials.execution.environment_cache import (
    declared_md_environment_key,
    resolve_md_environment_check,
)
from llm_materials.execution.ledger import ExecutionLedger
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionProfile,
    NormalizedExecutionState,
    ResourceRequest,
    ResourceUsage,
    profile_config_hash,
)
from llm_materials.storage.layout import StorageLayout
from llm_materials.validation.capabilities import LammpsRuntimeProfile
from llm_materials.workflow.artifacts import (
    CheckOutcome,
    ResearchArtifactStore,
    ResearchArtifactType,
)
from llm_materials.workflow.environment_preflight import (
    find_reusable_md_environment,
    prepare_md_environment_preflight,
)


def _profile() -> ExecutionProfile:
    data = {
        "profile_id": "site-a",
        "cluster_id": "cluster-a",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/tmp/local",
        "remote_root": "/tmp/remote",
        "queue_allowlist": ["ty_normal"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
        "lammps_executable": "lmp_mpi",
    }
    return ExecutionProfile.model_validate({**data, "config_hash": profile_config_hash(data)})


def _resources() -> ResourceRequest:
    return ResourceRequest(
        nodes=1,
        cpu_per_node=8,
        gpu_per_node=1,
        memory_gb=16,
        walltime_minutes=10,
        queue="ty_normal",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )


def _runtime(profile: ExecutionProfile) -> LammpsRuntimeProfile:
    return LammpsRuntimeProfile.create(
        execution_profile_id=profile.profile_id,
        execution_profile_hash=profile.config_hash,
        command_argv=("lmp_mpi",),
        lammps_version="LAMMPS test build",
        deepmd_version="DeepMD test build",
        executable_hash="a" * 64,
        capabilities=(
            "lammps:pair_style/deepmd",
            "lammps:compute/centroid-stress-atom",
        ),
        node_class="compute-node-family",
        accelerator_class="DCU test device",
        container_image_digest=None,
        runtime_libraries_hash="b" * 64,
    )


def _store_observation(tmp_path: Path, profile: ExecutionProfile):
    store = ResearchArtifactStore(StorageLayout(tmp_path / "data"))
    runtime = _runtime(profile)
    raw = runtime.model_dump(mode="json", exclude={"content_hash"})
    text = json.dumps(raw, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(text.encode()).hexdigest()
    archive = tmp_path / "outputs" / "attempt-1"
    archive.mkdir(parents=True)
    (archive / "runtime-observation.json").write_text(text, encoding="utf-8")
    manifest = ExecutionArtifactManifest(
        manifest_id="c" * 64,
        attempt_id="attempt-1",
        server_root=str(archive),
        artifacts=[
            ExecutionArtifact(
                relative_path="runtime-observation.json",
                category="output",
                sha256=digest,
                size_bytes=len(text.encode()),
            )
        ],
        archive_completed=True,
        created_at=datetime.now(UTC),
    )
    store.write_next(
        "source-project",
        ResearchArtifactType.EXECUTION_COLLECTION,
        {"archive": manifest.model_dump(mode="json")},
    )
    reference = f"artifact://attempt-1/runtime-observation.json#sha256={digest}"
    identity = resolve_md_environment_check(
        profile,
        runtime,
        (),
        resources=_resources(),
        evidence_resolver=lambda _ref: True,
    ).identity_hash
    assert identity is not None
    receipt = store.run_check_once(
        "source-project",
        "md-environment-node",
        dependency_hashes={"environment_identity": identity},
        checker_version="md-environment-node-v2",
        checker=lambda: CheckOutcome(status="passed", evidence_refs=(reference,)),
    )
    store.register_environment_check(
        "source-project",
        receipt,
        declared_identity_hash=declared_md_environment_key(profile, _resources()),
    )
    return store, runtime, receipt, reference


def test_second_project_reuses_only_collected_matching_node_environment(tmp_path: Path) -> None:
    profile = _profile()
    store, expected_runtime, _receipt, _reference = _store_observation(tmp_path, profile)

    observed, owner, decision = find_reusable_md_environment(
        profile=profile, resources=_resources(), artifacts=store
    )

    assert observed == expected_runtime
    assert owner == "source-project"
    assert decision is not None and decision.status == "reusable"


def test_newer_failed_environment_receipt_does_not_fall_back_to_passed(tmp_path: Path) -> None:
    profile = _profile()
    store, _runtime, receipt, _reference = _store_observation(tmp_path, profile)
    failed = store.run_check_once(
        "source-project",
        "md-environment-node",
        dependency_hashes=receipt.dependency_hashes,
        checker_version="md-environment-node-v2",
        checker=lambda: CheckOutcome(status="failed", failure_codes=("NODE_FAILURE",)),
        force_new_version=True,
    )
    store.register_environment_check(
        "source-project",
        failed,
        declared_identity_hash=declared_md_environment_key(profile, _resources()),
    )

    observed, _owner, decision = find_reusable_md_environment(
        profile=profile, resources=_resources(), artifacts=store
    )

    assert observed is None
    assert decision is not None
    assert decision.reason_codes == ("latest_receipt_failed",)


def test_first_use_preflight_uses_existing_adapter_and_is_idempotently_prepared(
    tmp_path: Path,
) -> None:
    from tests.unit.validation.test_preflight import (
        POTENTIAL,
        SETUP,
        model_binding,
        request,
        sha,
    )

    profile_data = {
        "profile_id": "site-a",
        "cluster_id": "cluster-a",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/tmp/local",
        "remote_root": "/tmp/remote",
        "queue_allowlist": ["ty_normal"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
        "lammps_executable": "lmp_mpi",
    }
    profile = ExecutionProfile.model_validate(
        {**profile_data, "config_hash": profile_config_hash(profile_data)}
    )
    work = tmp_path / "runs" / "environment-probe"
    work.mkdir(parents=True)
    (work / "structure.data").write_text("structure\n", encoding="utf-8")
    model_path = tmp_path / "runs" / "model.pb"
    model_path.write_bytes(b"test-model")
    probe_request = request(
        model_binding(sha(b"test-model")),
        input_id="environment-probe",
        run_id="md-environment-probe",
        work_path="runs/environment-probe",
        runtime_profile=None,
        declared_command_argv=("lmp_mpi",),
    )

    class Adapter:
        def __init__(self):
            self.workspace_root = tmp_path
            self.profile = profile
            self.prepared_calls = 0

        def authorize(self, **_kwargs):
            return None

        def prepare(self, task, _resources):
            self.prepared_calls += 1
            return ExecutionAttempt(
                attempt_id="attempt-environment-probe",
                task_id=task.task_id,
                submission_hash="a" * 40,
                job_hash="b" * 40,
                scheduler_job_id=None,
                cluster_id=profile.cluster_id,
                raw_state="unsubmitted",
                normalized_state=NormalizedExecutionState.UNSUBMITTED,
                retry_index=0,
                reserved_budget=ResourceUsage(),
                used_budget=ResourceUsage(),
            )

        def validate_prepared(self, _attempt_id):
            return None

    adapter = Adapter()
    context = type(
        "Context",
        (),
        {"adapter": adapter, "ledger": ExecutionLedger(tmp_path / "ledger.sqlite")},
    )()
    arguments = {
        "request": probe_request,
        "setup_input": SETUP,
        "potential_mod": POTENTIAL,
        "model_path": model_path,
        "resources": _resources(),
        "approval_hash": "d" * 64,
    }
    prepared, batch = prepare_md_environment_preflight(context, **arguments)
    repeated, repeated_batch = prepare_md_environment_preflight(context, **arguments)

    assert prepared.task.task_id == repeated.task.task_id
    assert batch["attempts"] == repeated_batch["attempts"]
    assert batch["submitted_count"] == 0
    assert adapter.prepared_calls == 1

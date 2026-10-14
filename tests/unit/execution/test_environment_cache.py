from datetime import UTC, datetime

from llm_materials.execution.environment_cache import (
    MDEnvironmentIdentity,
    resolve_md_environment_check,
)
from llm_materials.execution.models import ExecutionProfile, profile_config_hash
from llm_materials.validation.capabilities import LammpsRuntimeProfile
from llm_materials.workflow.approval import content_hash
from llm_materials.workflow.artifacts import CheckReceipt


def profile():
    data = {
        "profile_id": "site-a",
        "cluster_id": "site-a",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/tmp/local",
        "remote_root": "/tmp/remote",
        "queue_allowlist": ["gpu"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    return ExecutionProfile.model_validate({**data, "config_hash": profile_config_hash(data)})


def runtime(p=None, *, version="lmp 1", node_class="compute-dcu", image_digest="c" * 64):
    p = p or profile()
    return LammpsRuntimeProfile.create(
        execution_profile_id=p.profile_id,
        execution_profile_hash=p.config_hash,
        command_argv=("apptainer", "exec", "image.sif", "lmp_mpi"),
        lammps_version=version,
        deepmd_version="deepmd 3.1",
        executable_hash="a" * 64,
        capabilities=("lammps:pair_style/deepmd",),
        node_class=node_class,
        accelerator_class="dcu",
        container_image_digest=image_digest,
        runtime_libraries_hash="d" * 64,
        launcher_environment_hash="b" * 64,
    )


def receipt(p, observed, *, status="passed", evidence=("node://receipt/1",)):
    identity = MDEnvironmentIdentity(
        cluster_id=p.cluster_id,
        batch_type=p.batch_type.value,
        context_type=p.context_type.value,
        scheduler_queue="gpu",
        node_class=observed.node_class,
        accelerator_class=observed.accelerator_class,
        container_image_digest=observed.container_image_digest,
        runtime_libraries_hash=observed.runtime_libraries_hash,
        launcher_environment_hash=observed.launcher_environment_hash,
        launcher=observed.command_argv,
        configured_lammps_executable=p.lammps_executable,
        container_launcher_hash=None,
        lammps_version=observed.lammps_version,
        deepmd_version=observed.deepmd_version,
        executable_hash=observed.executable_hash,
        software_content_hash=content_hash(
            {
                "lammps_version": observed.lammps_version,
                "deepmd_version": observed.deepmd_version,
                "executable_hash": observed.executable_hash,
                "capabilities": observed.capabilities,
            }
        ),
    )
    deps = {"environment_identity": content_hash(identity)}
    return CheckReceipt(
        check_id=content_hash(
            {
                "check_name": "md-environment-node",
                "dependency_hashes": deps,
                "checker_version": "v1",
            }
        ),
        check_name="md-environment-node",
        dependency_hashes=deps,
        checker_version="v1",
        status=status,
        evidence_refs=evidence,
        checked_at=datetime.now(UTC),
    )


def test_reuses_same_node_environment_identity():
    p, observed = profile(), runtime()
    decision = resolve_md_environment_check(
        p,
        observed,
        (receipt(p, observed),),
        resources=resources(),
        evidence_resolver=lambda ref: True,
    )
    assert decision.status == "reusable"
    assert decision.receipt_ref is not None


def test_unrelated_profile_path_change_does_not_invalidate_environment_receipt():
    p, observed = profile(), runtime()
    changed_data = p.model_dump(mode="json", exclude={"config_hash"})
    changed_data["local_root"] = "/tmp/another-staging-root"
    for optional in ("container_launcher", "lammps_executable", "approved_remote_root"):
        if changed_data[optional] is None:
            changed_data.pop(optional)
    changed_profile = ExecutionProfile.model_validate(
        {**changed_data, "config_hash": profile_config_hash(changed_data)}
    )
    assert (
        resolve_md_environment_check(
            changed_profile,
            observed,
            (receipt(p, observed),),
            resources=resources(),
            evidence_resolver=lambda ref: True,
        ).status
        == "reusable"
    )


def test_requires_recheck_for_changed_runtime_or_failed_or_missing_evidence():
    p, observed = profile(), runtime()
    assert (
        resolve_md_environment_check(
            p,
            runtime(version="lmp 2"),
            (receipt(p, observed),),
            resources=resources(),
            evidence_resolver=lambda ref: True,
        ).status
        == "verification_required"
    )
    assert (
        resolve_md_environment_check(
            p,
            observed,
            (receipt(p, observed, status="failed"),),
            resources=resources(),
            evidence_resolver=lambda ref: True,
        ).status
        == "verification_required"
    )
    assert (
        resolve_md_environment_check(
            p,
            observed,
            (receipt(p, observed),),
            resources=resources(),
            evidence_resolver=lambda _ref: False,
        ).status
        == "verification_required"
    )


def resources(queue="gpu"):
    from llm_materials.execution.models import ResourceRequest

    return ResourceRequest(
        nodes=1,
        cpu_per_node=1,
        gpu_per_node=0,
        memory_gb=1,
        walltime_minutes=5,
        queue=queue,
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )


def test_actual_queue_or_node_identity_change_invalidates_environment_receipt():
    p, observed = profile(), runtime()
    saved = receipt(p, observed)
    def check(current, resource):
        return resolve_md_environment_check(
            p, current, (saved,), resources=resource, evidence_resolver=lambda _ref: True
        )

    assert check(observed, resources(queue="cpu")).status == "verification_required"
    assert (
        check(runtime(node_class="other-node-class"), resources()).status
        == "verification_required"
    )
    assert check(runtime(image_digest="e" * 64), resources()).status == "verification_required"


def test_unresolved_or_missing_evidence_never_reuses_receipt():
    p, observed = profile(), runtime()
    saved = receipt(p, observed, evidence=("artifact://missing",))
    assert resolve_md_environment_check(
        p, observed, (saved,), resources=resources()
    ).status == "verification_required"
    assert resolve_md_environment_check(
        p, observed, (saved,), resources=resources(), evidence_resolver=lambda _ref: False
    ).status == "verification_required"


def test_newer_failed_receipt_dominates_older_passed_receipt():
    p, observed = profile(), runtime()
    passed = receipt(p, observed)
    failed = receipt(p, observed, status="failed", evidence=("artifact://failure",))
    assert resolve_md_environment_check(
        p,
        observed,
        (failed, passed),  # authoritative newest-first order is supplied by M2's store API
        resources=resources(),
        evidence_resolver=lambda _ref: True,
    ).status == "verification_required"


def test_control_side_without_observed_runtime_is_not_node_evidence():
    assert resolve_md_environment_check(
        profile(), None, (), resources=resources(), evidence_resolver=lambda _ref: True
    ).reason_codes == (
        "runtime_identity_unobserved",
    )

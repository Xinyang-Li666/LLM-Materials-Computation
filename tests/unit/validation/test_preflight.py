from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from llm_materials.execution.dispatcher import execution_input_hash
from llm_materials.execution.models import ResourceRequest
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.validation.capabilities import LammpsRuntimeProfile
from llm_materials.validation.preflight import (
    PreflightBuildError,
    PreflightDiagnosticRule,
    PreflightKind,
    PreflightOutputBundle,
    PreflightPackage,
    PreflightRequest,
    PreflightStatus,
    StalePreflightError,
    _runtime_probe_script,
    assert_preflight_current,
    diagnostic_signature,
    evaluate_preflight_outputs,
    materialize_preflight_task,
    render_preflight_input,
)
from llm_materials.validation.static import StaticValidationReport, validate_lammps_static
from llm_materials.validation.static import StaticValidationRequest as StaticRequest


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def model_binding(model_hash: str) -> DPModelBinding:
    return DPModelBinding(
        model_contract_id="dp-test-v1",
        model_ref="models/dp-test-v1/model.pb",
        model_hash=model_hash,
        model_format="deepmd",
        type_map={"Hf": 0, "C": 1},
        lammps_type_ids={"Hf": 1, "C": 2},
        atomic_masses={"Hf": 178.49, "C": 12.011},
        pair_style="deepmd ../model.pb",
        pair_coeff="* *",
        supported_computes=("energy", "force", "virial"),
        software_constraints=("LAMMPS with DeePMD-kit",),
        temperature_range_K=(0.0, 4000.0),
        pressure_range_GPa=(-1.0, 20.0),
    )


def runtime() -> LammpsRuntimeProfile:
    return LammpsRuntimeProfile.create(
        execution_profile_id="slurm-dcu",
        execution_profile_hash="e" * 64,
        command_argv=("lmp_mpi",),
        lammps_version="2 Aug 2023 Update 4",
        deepmd_version="3.0.0-e695a91",
        executable_hash="c" * 64,
        capabilities=(
            "lammps:pair_style/deepmd",
            "lammps:compute/centroid-stress-atom",
        ),
        node_class="test-node",
        accelerator_class="test-dcu",
        runtime_libraries_hash="d" * 64,
    )


def test_launcher_profile_change_invalidates_runtime_identity() -> None:
    original = runtime()
    changed = LammpsRuntimeProfile.create(
        **(
            original.model_dump(exclude={"content_hash", "execution_profile_hash"})
            | {"execution_profile_hash": "f" * 64}
        )
    )

    assert changed.content_hash != original.content_hash


def passing_static_report() -> StaticValidationReport:
    return validate_lammps_static(
        StaticRequest(
            entrypoint="in.lammps",
            files={
                "in.lammps": (
                    "units metal\natom_style atomic\nread_data structure.data\n"
                    "include potential.mod\nrun 0\n"
                ),
                "potential.mod": (
                    "mass 1 178.49\nmass 2 12.011\npair_style deepmd ../model.pb\npair_coeff * *\n"
                ),
            },
            expected_lammps_type_ids={"Hf": 1, "C": 2},
            allowed_external_paths=("../model.pb",),
        )
    )


def resources(**overrides: object) -> ResourceRequest:
    data: dict[str, object] = {
        "nodes": 1,
        "cpu_per_node": 8,
        "gpu_per_node": 1,
        "memory_gb": 16,
        "walltime_minutes": 5,
        "queue": "debug",
        "group_size": 1,
        "parallel_degree": 1,
        "environment_modules": [],
        "source_files": [],
        "environment_values": {},
    }
    data.update(overrides)
    return ResourceRequest.model_validate(data)


def request(binding: DPModelBinding, **overrides: object) -> PreflightRequest:
    data: dict[str, object] = {
        "input_id": "elastic-xx-p0p005",
        "recipe_id": "elastic-finite-strain-dp",
        "run_id": "run-elastic-001",
        "work_path": "runs/preflight-elastic-001",
        "source_input_hash": "a" * 64,
        "model_binding": binding,
        "runtime_profile": runtime(),
        "static_report": passing_static_report(),
        "kind": "run_zero",
        "required_capabilities": ("lammps:pair_style/deepmd",),
    }
    data.update(overrides)
    return PreflightRequest.model_validate(data)


SETUP = """units metal
dimension 3
boundary p p p
atom_style atomic
read_data structure.data
include potential.mod
neighbor 2.0 bin
neigh_modify every 1 delay 0 check yes
"""

POTENTIAL = """mass 1 178.49
mass 2 12.011
pair_style deepmd ../model.pb
pair_coeff * *
"""


def test_run_zero_and_short_integration_inputs_are_bounded() -> None:
    run_zero = render_preflight_input(SETUP, kind=PreflightKind.RUN_ZERO)
    short = render_preflight_input(
        SETUP,
        kind=PreflightKind.SHORT_INTEGRATION,
        short_steps=25,
        temperature_K=300.0,
        velocity_seed=20260915,
    )

    assert "run 0 post no" in run_zero
    assert "fix preflight_integrator all nve" not in run_zero
    assert "velocity all create 300 20260915" in short
    assert "fix preflight_integrator all nve" in short
    assert "run 25" in short
    assert "compute preflight_virial all centroid/stress/atom NULL virial" in short
    assert "c_preflight_virial[6]" in short


def test_preflight_task_is_small_hash_bound_and_scheduler_neutral(tmp_path: Path) -> None:
    work = tmp_path / "runs" / "preflight-elastic-001"
    work.mkdir(parents=True)
    (work / "structure.data").write_text("LAMMPS data placeholder\n", encoding="utf-8")
    model = tmp_path / "runs" / "model.pb"
    model.write_bytes(b"test-model")
    binding = model_binding(sha(b"test-model"))

    package = materialize_preflight_task(
        workspace_root=tmp_path,
        request=request(binding),
        setup_input=SETUP,
        potential_mod=POTENTIAL,
        model_path=model,
        resources=resources(),
        approval_hash="d" * 64,
    )

    assert package.task.command == "lmp_mpi -in in.preflight.lammps"
    assert package.task.forward_files == [
        "in.preflight.lammps",
        "potential.mod",
        "structure.data",
        "model.pb",
    ]
    assert package.task.backward_files == [
        "log.lammps",
        "preflight.dump",
        "stdout.log",
        "stderr.log",
    ]
    assert package.resources.nodes == 1
    assert package.resources.walltime_minutes == 5
    assert package.binding.model_hash == binding.model_hash
    assert package.binding.software_hash == runtime().content_hash
    assert len(package.binding.preflight_input_hash) == 64
    assert (work / "in.preflight.lammps").is_file()
    assert (work / "model.pb").read_bytes() == b"test-model"
    assert "pair_style deepmd model.pb" in (work / "potential.mod").read_text(encoding="utf-8")
    assert "../model.pb" not in (work / "potential.mod").read_text(encoding="utf-8")
    assert package.task.input_hash == execution_input_hash(work, package.task.forward_files)


def test_preflight_refuses_to_overwrite_a_different_staged_model(tmp_path: Path) -> None:
    work = tmp_path / "runs" / "preflight-elastic-001"
    work.mkdir(parents=True)
    (work / "structure.data").write_text("LAMMPS data placeholder\n", encoding="utf-8")
    (work / "model.pb").write_bytes(b"existing-different-model")
    model = tmp_path / "runs" / "model.pb"
    model.write_bytes(b"test-model")

    with pytest.raises(PreflightBuildError, match="overwrite different preflight model"):
        materialize_preflight_task(
            workspace_root=tmp_path,
            request=request(model_binding(sha(b"test-model"))),
            setup_input=SETUP,
            potential_mod=POTENTIAL,
            model_path=model,
            resources=resources(),
            approval_hash="d" * 64,
        )


def test_container_runtime_probe_checks_the_observed_image_digest() -> None:
    script = _runtime_probe_script(
        command_argv=("lmp_mpi",),
        execution_profile_id="site-a",
        execution_profile_hash="e" * 64,
        required_capabilities=("lammps:pair_style/deepmd",),
        container_expected=True,
        gpu_required=True,
    )

    assert 'if p["container_expected"] and not data["container_image_digest"]:' in script
    assert 'if p["container_expected"] and not image:' not in script


def test_first_use_preflight_can_be_prepared_without_fabricated_runtime_profile(
    tmp_path: Path,
) -> None:
    from llm_materials.execution.models import ExecutionProfile, profile_config_hash

    work = tmp_path / "runs" / "preflight-elastic-001"
    work.mkdir(parents=True)
    (work / "structure.data").write_text("LAMMPS data placeholder\n", encoding="utf-8")
    model = tmp_path / "runs" / "model.pb"
    model.write_bytes(b"test-model")
    profile_data = {
        "profile_id": "slurm-dcu",
        "cluster_id": "test-cluster",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/tmp/local",
        "remote_root": "/tmp/remote",
        "queue_allowlist": ["debug"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
        "lammps_executable": "lmp_mpi",
    }
    execution_profile = ExecutionProfile.model_validate(
        {**profile_data, "config_hash": profile_config_hash(profile_data)}
    )
    request_without_observation = request(
        model_binding(sha(b"test-model")),
        runtime_profile=None,
        declared_command_argv=("lmp_mpi",),
    )

    package = materialize_preflight_task(
        workspace_root=tmp_path,
        request=request_without_observation,
        setup_input=SETUP,
        potential_mod=POTENTIAL,
        model_path=model,
        resources=resources(),
        approval_hash="d" * 64,
        execution_profile=execution_profile,
    )

    assert package.task.command == "bash runtime_probe.sh"
    assert "runtime_probe.sh" in package.task.forward_files
    assert "runtime-observation.json" in package.task.expected_outputs
    assert package.binding.software_hash is None
    assert package.request.runtime_profile is None
    missing_observation = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-first-use",
        outputs=output_bundle(),
    )
    assert missing_observation.status is PreflightStatus.FAILED
    assert "RUNTIME_OBSERVATION_MISSING" in missing_observation.failure_codes

    observed = LammpsRuntimeProfile.create(
        **(
            runtime().model_dump(exclude={"content_hash", "execution_profile_hash"})
            | {"execution_profile_hash": execution_profile.config_hash}
        )
    )
    matched_observation = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-first-use",
        outputs=output_bundle(
            observed_runtime_profile=observed,
            exit_code=0,
        ),
    )
    assert "RUNTIME_OBSERVATION_MISMATCH" not in matched_observation.failure_codes
    assert matched_observation.status is PreflightStatus.PASSED


def test_static_failure_missing_capability_hash_mismatch_and_large_resources_block_build(
    tmp_path: Path,
) -> None:
    work = tmp_path / "runs" / "preflight-elastic-001"
    work.mkdir(parents=True)
    (work / "structure.data").write_text("data\n", encoding="utf-8")
    model = tmp_path / "model.pb"
    model.write_bytes(b"test-model")
    binding = model_binding(sha(b"test-model"))
    failed_static = StaticValidationReport(
        validator_version="lammps-static-v1",
        entrypoint="in.lammps",
        command_count=0,
        issues=(
            {
                "code": "TEST_ERROR",
                "severity": "error",
                "message": "test-only failure",
            },
        ),
        can_generate_preflight=False,
    )

    cases = [
        (request(binding, static_report=failed_static), resources(), model, "static"),
        (
            request(binding, required_capabilities=("lammps:compute/heat-flux",)),
            resources(),
            model,
            "capabilit",
        ),
        (request(binding), resources(nodes=2), model, "resource"),
        (request(binding), resources(), tmp_path / "missing.pb", "model"),
    ]
    for item, resource, model_path, message in cases:
        with pytest.raises(PreflightBuildError, match=message):
            materialize_preflight_task(
                workspace_root=tmp_path,
                request=item,
                setup_input=SETUP,
                potential_mod=POTENTIAL,
                model_path=model_path,
                resources=resource,
                approval_hash="d" * 64,
            )


SUCCESS_LOG = """LAMMPS (2 Aug 2023 - Update 4)
DeePMD-kit v3.0.0 loading model
Step Atoms Temp PotEng TotEng Press Pxx Pyy Pzz Pxy Pxz Pyz
0 2 0 -20 -20 100 100 100 100 0 0 0
Loop time of 0.01 on 1 procs for 0 steps with 2 atoms
"""

SUCCESS_DUMP = """ITEM: TIMESTEP
0
ITEM: NUMBER OF ATOMS
2
ITEM: BOX BOUNDS pp pp pp
0 1
0 1
0 1
ITEM: ATOMS id type x y z fx fy fz c_preflight_pe c_preflight_virial[1] \
c_preflight_virial[2] c_preflight_virial[3] c_preflight_virial[4] \
c_preflight_virial[5] c_preflight_virial[6]
1 1 0 0 0 0.1 0.2 0.3 -11 1 2 3 4 5 6
2 2 0.5 0.5 0.5 -0.1 -0.2 -0.3 -9 -1 -2 -3 -4 -5 -6
"""


def output_bundle(**overrides: object) -> PreflightOutputBundle:
    data: dict[str, object] = {
        "scheduler_succeeded": True,
        "exit_code": 0,
        "log_text": SUCCESS_LOG,
        "dump_text": SUCCESS_DUMP,
        "stdout_text": "completed",
        "stderr_text": "",
    }
    data.update(overrides)
    if "observed_runtime_profile" in overrides and "runtime_observation_text" not in overrides:
        data["runtime_observation_text"] = json.dumps(
            overrides["observed_runtime_profile"].model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        )
    if "artifact_hashes" not in overrides:
        hashes = {
            "log.lammps": sha(str(data["log_text"]).encode()),
            "preflight.dump": sha(str(data["dump_text"]).encode()),
            "stdout.log": sha(str(data["stdout_text"]).encode()),
            "stderr.log": sha(str(data["stderr_text"]).encode()),
        }
        if data.get("runtime_observation_text") is not None:
            hashes["runtime-observation.json"] = sha(
                str(data["runtime_observation_text"]).encode()
            )
        data["artifact_hashes"] = hashes
    return PreflightOutputBundle.model_validate(data)


def make_package(tmp_path: Path, **request_overrides: object) -> PreflightPackage:
    work = tmp_path / "runs" / "preflight-elastic-001"
    work.mkdir(parents=True)
    (work / "structure.data").write_text("data\n", encoding="utf-8")
    model = tmp_path / "runs" / "model.pb"
    model.write_bytes(b"test-model")
    binding = model_binding(sha(b"test-model"))
    return materialize_preflight_task(
        workspace_root=tmp_path,
        request=request(binding, **request_overrides),
        setup_input=SETUP,
        potential_mod=POTENTIAL,
        model_path=model,
        resources=resources(),
        approval_hash="d" * 64,
    )


def test_successful_run_zero_reports_metrics_but_no_scientific_conclusion(tmp_path: Path) -> None:
    package = make_package(tmp_path)
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(),
    )

    assert report.status is PreflightStatus.PASSED
    assert report.permits_production_submission is True
    assert report.scientific_conclusion_allowed is False
    assert report.metrics["atom_count"] == 2
    assert report.metrics["max_force_eV_per_A"] == pytest.approx(0.3741657)
    assert report.metrics["potential_energy_eV"] == -20.0
    assert "deepmd:model-loaded" in report.observed_capabilities
    assert not report.failure_codes


def test_only_passed_report_can_become_elastic_preflight_receipt(tmp_path: Path) -> None:
    from llm_materials.runtime import ElasticPreflightReceipt

    package = make_package(tmp_path)
    passed = evaluate_preflight_outputs(
        package=package, attempt_id="attempt-001", outputs=output_bundle()
    )
    receipt = ElasticPreflightReceipt.from_report(
        passed,
        task_id="reference-relax-al",
        input_hash=package.request.source_input_hash,
        profile_hash="a" * 64,
    )
    assert receipt.report_id == passed.report_id
    assert receipt.status == "passed"
    assert receipt.evidence_refs == passed.evidence_refs

    failed = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-002",
        outputs=output_bundle(log_text="ERROR: DeePMD-kit failed to load model graph\n"),
    )
    with pytest.raises(ValueError, match="passed"):
        ElasticPreflightReceipt.from_report(
            failed,
            task_id="reference-relax-al",
            input_hash=package.request.source_input_hash,
            profile_hash="a" * 64,
        )


@pytest.mark.parametrize(
    ("dump_text", "failure_code"),
    [
        (SUCCESS_DUMP.replace("-11 1 2", "nan 1 2"), "NONFINITE_ENERGY"),
        (SUCCESS_DUMP.replace("0.1 0.2 0.3", "nan 0.2 0.3"), "NONFINITE_FORCE"),
        (SUCCESS_DUMP.replace("1 2 3 4 5 6", "nan 2 3 4 5 6"), "NONFINITE_VIRIAL"),
    ],
)
def test_nonfinite_energy_force_or_virial_fails(
    tmp_path: Path, dump_text: str, failure_code: str
) -> None:
    package = make_package(tmp_path)
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(dump_text=dump_text),
    )

    assert report.status is PreflightStatus.FAILED
    assert failure_code in report.failure_codes
    assert report.permits_production_submission is False


@pytest.mark.parametrize(
    ("log_text", "failure_code"),
    [
        ("ERROR: DeePMD-kit failed to load model graph\n", "MODEL_LOAD_FAILED"),
        ("ERROR: Invalid compute heat/flux arguments\n", "HEAT_FLUX_INTERFACE_ERROR"),
    ],
)
def test_known_lammps_interface_failures_are_diagnosed(
    tmp_path: Path, log_text: str, failure_code: str
) -> None:
    package = make_package(tmp_path)
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(log_text=log_text),
    )

    assert report.status is PreflightStatus.FAILED
    assert failure_code in report.failure_codes


def test_any_bound_input_model_or_software_change_invalidates_preflight(tmp_path: Path) -> None:
    package = make_package(tmp_path)
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(),
    )

    assert_preflight_current(
        report,
        source_input_hash="a" * 64,
        model_hash=package.binding.model_hash,
        software_hash=package.binding.software_hash,
    )
    with pytest.raises(StalePreflightError, match="validator version"):
        assert_preflight_current(
            report.model_copy(update={"validator_version": "lammps-dynamic-preflight-v2"}),
            source_input_hash="a" * 64,
            model_hash=package.binding.model_hash,
            software_hash=package.binding.software_hash,
        )
    for field, value in (
        ("source_input_hash", "9" * 64),
        ("model_hash", "8" * 64),
        ("software_hash", "7" * 64),
    ):
        current = {
            "source_input_hash": "a" * 64,
            "model_hash": package.binding.model_hash,
            "software_hash": package.binding.software_hash,
        }
        current[field] = value
        with pytest.raises(StalePreflightError, match=field):
            assert_preflight_current(report, **current)


def test_collected_artifact_hash_mismatch_fails_preflight(tmp_path: Path) -> None:
    package = make_package(tmp_path)
    hashes = output_bundle().artifact_hashes
    hashes["preflight.dump"] = "f" * 64

    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(artifact_hashes=hashes),
    )

    assert report.status is PreflightStatus.FAILED
    assert "ARTIFACT_HASH_MISMATCH" in report.failure_codes


def test_nonfinite_thermo_is_reported_without_serializing_nan(tmp_path: Path) -> None:
    package = make_package(tmp_path)
    nonfinite_log = SUCCESS_LOG.replace("0 2 0 -20 -20", "0 2 0 nan -20")

    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(log_text=nonfinite_log),
    )

    assert report.status is PreflightStatus.FAILED
    assert "NONFINITE_THERMO" in report.failure_codes
    assert "potential_energy_eV" not in report.metrics


def test_short_integration_checks_every_dump_frame(tmp_path: Path) -> None:
    package = make_package(
        tmp_path,
        kind="short_integration",
        short_steps=2,
        temperature_K=300.0,
        velocity_seed=20260915,
    )
    short_log = SUCCESS_LOG.replace(
        "0 2 0 -20 -20 100 100 100 100 0 0 0\n",
        ("0 2 300 -20 -20 100 100 100 100 0 0 0\n2 2 301 -19.9 -19.8 110 110 110 110 1 1 1\n"),
    )
    bad_second_frame = SUCCESS_DUMP + SUCCESS_DUMP.replace(
        "ITEM: TIMESTEP\n0",
        "ITEM: TIMESTEP\n2",
    ).replace("0.1 0.2 0.3", "nan 0.2 0.3")

    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-short-001",
        outputs=output_bundle(log_text=short_log, dump_text=bad_second_frame),
    )

    assert report.status is PreflightStatus.FAILED
    assert "NONFINITE_FORCE" in report.failure_codes


PMIX_DIAGNOSTIC = "PMIX ERROR: UNREACHABLE in reviewed launcher cleanup\n"


def diagnostic_rule(**changes: object) -> PreflightDiagnosticRule:
    return PreflightDiagnosticRule.model_validate(
        {
            "rule_id": "reviewed-launcher-cleanup",
            "stderr_sha256": sha(PMIX_DIAGNOSTIC.encode()),
            "software_hash": runtime().content_hash,
            "model_hash": sha(b"test-model"),
            "run_id": "run-elastic-001",
            "input_id": "elastic-xx-p0p005",
            "attempt_ids": ("attempt-001",),
            "evidence_ref": "project://diagnostics/reviewed-cleanup",
            **changes,
        }
    )


def test_scoped_pmix_diagnostic_requires_successful_complete_evidence(tmp_path: Path) -> None:
    package = make_package(tmp_path, diagnostic_rules=(diagnostic_rule(),))
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(stderr_text=PMIX_DIAGNOSTIC, exit_code=0),
    )
    assert report.status is PreflightStatus.PASSED
    assert report.metrics["accepted_diagnostic_rules"] == ["reviewed-launcher-cleanup"]
    generated = tmp_path / package.request.work_path / "in.preflight.lammps"
    assert "diagnostic-policy-sha256" in generated.read_text()


@pytest.mark.parametrize(
    "changes",
    [
        {"exit_code": None},
        {"exit_code": 1},
        {"scheduler_succeeded": False},
        {"stderr_text": PMIX_DIAGNOSTIC + "ERROR: additional failure\n"},
        {"log_text": SUCCESS_LOG.split("Loop time")[0]},
        {"log_text": SUCCESS_LOG + "ERROR: Lost atoms\n"},
        {"dump_text": SUCCESS_DUMP.replace("0.1 0.2 0.3", "nan 0.2 0.3")},
        {"dump_text": SUCCESS_DUMP.rsplit("2 2 0.5", 1)[0]},
    ],
)
def test_diagnostic_exception_never_overrides_missing_or_failed_evidence(
    tmp_path: Path,
    changes: dict[str, object],
) -> None:
    package = make_package(tmp_path, diagnostic_rules=(diagnostic_rule(),))
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(**{"stderr_text": PMIX_DIAGNOSTIC, "exit_code": 0, **changes}),
    )
    assert report.status is PreflightStatus.FAILED
    assert "UNCLASSIFIED_STDERR_ERROR" in report.failure_codes


@pytest.mark.parametrize(
    "changes",
    [
        {"software_hash": "1" * 64},
        {"model_hash": "1" * 64},
        {"run_id": "other-run"},
        {"input_id": "other-input"},
        {"attempt_ids": ("other-attempt",)},
    ],
)
def test_diagnostic_rule_cannot_escape_its_scope(
    tmp_path: Path, changes: dict[str, object]
) -> None:
    package = make_package(tmp_path, diagnostic_rules=(diagnostic_rule(**changes),))
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="attempt-001",
        outputs=output_bundle(stderr_text=PMIX_DIAGNOSTIC, exit_code=0),
    )
    assert report.status is PreflightStatus.FAILED


def test_unknown_pmix_is_not_a_builtin_whitelist(tmp_path: Path) -> None:
    report = evaluate_preflight_outputs(
        package=make_package(tmp_path),
        attempt_id="attempt-001",
        outputs=output_bundle(stderr_text=PMIX_DIAGNOSTIC, exit_code=0),
    )
    assert "UNCLASSIFIED_STDERR_ERROR" in report.failure_codes
    assert "LAMMPS_ERROR" not in report.failure_codes


def test_postrun_diagnostic_review_does_not_change_frozen_input(tmp_path: Path) -> None:
    package = make_package(tmp_path)
    frozen = package.model_dump_json()
    report = evaluate_preflight_outputs(
        package=package, attempt_id="attempt-001",
        outputs=output_bundle(stderr_text=PMIX_DIAGNOSTIC, exit_code=0),
        reviewed_diagnostic_rules=(diagnostic_rule(),),
    )
    assert report.status is PreflightStatus.PASSED
    assert package.model_dump_json() == frozen
    for changes in ({"exit_code": 1}, {"stderr_text": PMIX_DIAGNOSTIC + "ERROR: different\n"}):
        failed = evaluate_preflight_outputs(
            package=package, attempt_id="attempt-001",
            outputs=output_bundle(**{"stderr_text": PMIX_DIAGNOSTIC, "exit_code": 0, **changes}),
            reviewed_diagnostic_rules=(diagnostic_rule(),),
        )
        assert failed.status is PreflightStatus.FAILED


def test_diagnostic_policy_is_part_of_task_identity(tmp_path: Path) -> None:
    original = make_package(tmp_path / "original")
    scoped = make_package(tmp_path / "scoped", diagnostic_rules=(diagnostic_rule(),))
    changed = make_package(
        tmp_path / "changed",
        diagnostic_rules=(diagnostic_rule(attempt_ids=("attempt-002",)),),
    )
    assert len({p.binding.binding_hash for p in (original, scoped, changed)}) == 3
    assert len({p.task.input_hash for p in (original, scoped, changed)}) == 3


def test_opt_in_pid_normalization_preserves_all_other_diagnostic_content(tmp_path: Path) -> None:
    reviewed = "[node-a:123] PMIX ERROR: UNREACHABLE in reviewed cleanup\n"
    observed = reviewed.replace(":123]", ":456]")
    rule = diagnostic_rule(
        signature_mode="pmix_pid_v1",
        stderr_sha256=diagnostic_signature(reviewed, "pmix_pid_v1"),
        input_id=None,
        input_ids=("elastic-xx-p0p005", "elastic-yy-p0p005"),
        attempt_ids=(),
    )
    package = make_package(tmp_path, diagnostic_rules=(rule,))
    report = evaluate_preflight_outputs(
        package=package,
        attempt_id="generated-at-dispatch",
        outputs=output_bundle(stderr_text=observed, exit_code=0),
    )
    assert report.status is PreflightStatus.PASSED
    assert report.artifact_hashes["stderr.log"] == sha(observed.encode())
    assert diagnostic_signature(reviewed) != diagnostic_signature(observed)
    for modified in (
        observed.replace("node-a", "node-b"),
        observed.replace("UNREACHABLE", "NOMEM"),
        observed + "ERROR: another failure\n",
        observed.replace("cleanup", "cleanup 456"),
    ):
        rejected = evaluate_preflight_outputs(
            package=package,
            attempt_id="attempt-001",
            outputs=output_bundle(stderr_text=modified, exit_code=0),
        )
        assert rejected.status is PreflightStatus.FAILED

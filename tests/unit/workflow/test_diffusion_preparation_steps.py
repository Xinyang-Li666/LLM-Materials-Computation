from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest
from llm_materials.execution.dispatcher import execution_input_hash
from llm_materials.execution.models import ExecutionTask
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.recipes.diffusion import DiffusionParameters, build_diffusion_inputs
from llm_materials.recipes.render import SimulationStatePoint
from llm_materials.workflow.approval import content_hash
from llm_materials.workflow.diffusion_steps import DiffusionPreparationSteps
from llm_materials.workflow.ports import StepStatus, WorkflowStepRequest

from tests.unit.workflow.test_diffusion_runtime_models import _analysis, _snapshot_data


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _prepared_snapshot(root: Path, *, two_protocols: bool = False) -> tuple[dict, dict[str, str]]:
    data = _snapshot_data()
    contract_path = root / "sources/model-contract.json"
    evidence_path = root / "sources/model-evidence.txt"
    evidence_hash = _write(evidence_path, b"user-attested model scope")
    evidence_ref = data["model_evidence"]["evidence_refs"][0]
    data["model_evidence"]["evidence_hashes"] = {evidence_ref: evidence_hash}
    model_hash = _write(root / "sources/model.pb", b"synthetic deepmd graph")
    structure_hash = _write(root / "sources/case-a.data", b"four atom lammps structure")
    data["model_contract"]["file_hash"] = model_hash
    data["model_binding"]["model_hash"] = model_hash
    data["model_evidence"]["model_sha256"] = model_hash
    data["model_evidence"]["contract_hash"] = content_hash(data["model_contract"])
    _write(contract_path, json.dumps(data["model_contract"], sort_keys=True).encode())
    data["cases"][0]["structure_hash"] = structure_hash
    receipt = {
        "project_id": "p1",
        "structure_hash": structure_hash,
        "composition_counts": data["cases"][0]["structure_composition_counts"],
        "metadata": {"atom_style": "atomic"},
    }
    receipt_hash = _write(
        root / "sources/case-a-receipt.json", json.dumps(receipt, sort_keys=True).encode()
    )
    data["cases"][0]["structure_receipt_hash"] = receipt_hash
    binding = DPModelBinding.model_validate(data["model_binding"])
    case = data["cases"][0]
    bundle = build_diffusion_inputs(
        binding=binding,
        state=SimulationStatePoint.model_validate(case["state"]),
        parameters=DiffusionParameters.model_validate(case["parameters"]),
        structure_path="structure.data",
        replica_seed=case["parameters"]["replica_seeds"][0],
    )
    potential = bundle.tasks[0].potential_mod.strip().encode()
    potential_hash = _write(root / "sources/potential.mod", potential)
    data["model_evidence"]["potential_sha256"] = potential_hash
    data["source_hashes"] = {
        "model.pb": model_hash,
        "potential.mod": potential_hash,
        "structure/case-a.data": structure_hash,
        "structure-receipt/case-a.json": receipt_hash,
    }
    source_paths = {
        data["model_evidence"]["contract_ref"]: "sources/model-contract.json",
        evidence_ref: "sources/model-evidence.txt",
        data["model_binding"]["model_ref"]: "sources/model.pb",
        "potential.mod": "sources/potential.mod",
        data["cases"][0]["structure_ref"]: "sources/case-a.data",
        data["cases"][0]["structure_receipt_ref"]: "sources/case-a-receipt.json",
    }
    if two_protocols:
        second = deepcopy(data["cases"][0])
        second["case_id"] = "case-b"
        second["parameters"]["protocol"] = "staged_nve"
        second["parameters"]["nve_pre_equilibration_steps"] = 100
        second["structure_ref"] = "artifact://projects/p1/structures/case-b.data"
        second["structure_receipt_ref"] = "artifact://projects/p1/receipts/case-b.json"
        data["cases"].append(second)
        data["model_evidence"]["allowed_case_ids"] = ["case-a", "case-b"]
        data["source_hashes"].update(
            {
                "structure/case-b.data": structure_hash,
                "structure-receipt/case-b.json": second["structure_receipt_hash"],
            }
        )
        data["analysis_requests"].append(_analysis("case-b"))
        source_paths[second["structure_ref"]] = "sources/case-a.data"
        source_paths[second["structure_receipt_ref"]] = "sources/case-a-receipt.json"
    return data, source_paths


def _request(
    root: Path, snapshot: dict, source_paths: dict[str, str], **extra
) -> WorkflowStepRequest:
    inputs = {
        "snapshot": snapshot,
        "stage": "npt_equilibration",
        "case_ids": [case["case_id"] for case in snapshot["cases"]],
        "workspace_root": root.as_posix(),
        "source_paths": source_paths,
        "parent_receipts": {},
        "profile_id": "cluster-a",
        "profile_hash": snapshot["profile_hash"],
        "approval_hash": "d" * 64,
        "run_id": "diffusion-run",
        "lammps_executable": "lmp",
    }
    inputs.update(extra)
    return WorkflowStepRequest(
        project_id="p1",
        action_id="prepare-diffusion",
        inputs=json.loads(json.dumps(inputs)),
    )


def test_npt_prepares_each_case_replica_for_two_protocols_with_actual_hashes(
    tmp_path: Path,
) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path, two_protocols=True)

    result = DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))

    assert result.status is StepStatus.COMPLETED
    tasks = [ExecutionTask.model_validate(item) for item in result.payload["execution_tasks"]]
    assert len(tasks) == 4
    assert len({task.task_id for task in tasks}) == 4
    assert {item["protocol"] for item in result.payload["identity_map"].values()} == {
        "staged_nve",
        "staged_nvt",
    }
    for task in tasks:
        assert task.dependencies == []
        assert task.input_hash == execution_input_hash(
            tmp_path / task.work_path, task.forward_files
        )
        assert set(result.payload["task_files"][task.task_id]) == {
            "input.lammps",
            "potential.mod",
            "diffusion-contract.json",
        }
        potential = result.payload["task_files"][task.task_id]["potential.mod"]
        assert "pair_coeff * * " + " ".join(f"E{i:02d}" for i in range(53)) in potential
    assert result.payload["submitted_count"] == 0
    assert result.payload["preparation_hash"] == content_hash(
        {key: value for key, value in result.payload.items() if key != "preparation_hash"}
    )


def _cell_receipt(seed: int) -> dict:
    return {
        "parent_task_id": f"diffusion-npt-{seed}",
        "parent_attempt_id": f"attempt-npt-{seed}",
        "source_hash": "1" * 64,
        "window_start_step": 500,
        "window_end_step": 1000,
        "mean_cell": [[10.0, 0.0, 0.0], [0.0, 10.0, 0.0], [0.0, 0.0, 10.0]],
        "lower_bounds_A": [0.0, 0.0, 0.0],
        "mean_temperature_K": 1200.0,
        "mean_pressure_GPa": 0.0,
        "relative_cell_spread": 0.001,
        "qualified": True,
        "failure_codes": [],
    }


def _fixed_receipt(seed: int) -> dict:
    return {
        "parent_task_id": f"diffusion-fixed-cell-{seed}",
        "parent_attempt_id": f"attempt-fixed-{seed}",
        "replica_seed": seed,
        "source_hash": "2" * 64,
        "restart_path": "fixed-cell.restart",
        "mean_cell": [[10.0, 0.0, 0.0], [0.0, 10.0, 0.0], [0.0, 0.0, 10.0]],
        "mean_temperature_K": 1200.0,
        "max_cell_relative_deviation": 0.001,
        "temperature_trend_K_per_ns": 0.1,
        "qualified": True,
        "failure_codes": [],
    }


def _parent_record(
    root: Path, case: dict, seed: int, *, production: bool
) -> tuple[str, dict, dict]:
    key = f"{case['case_id']}/{case['parameters']['protocol']}/replica-{seed}"
    cell = _cell_receipt(seed)
    cell_path = root / f"parents/{case['case_id']}-{seed}-cell.json"
    cell_hash = _write(cell_path, json.dumps(cell, sort_keys=True).encode())
    restart_name = "fixed.restart" if production else "npt.restart"
    restart_path = root / f"parents/{case['case_id']}-{seed}-{restart_name}"
    restart_hash = _write(restart_path, f"restart {case['case_id']} {seed}".encode())
    record = {
        "cell_receipt": cell,
        "cell_receipt_ref": f"artifact://projects/p1/parents/{case['case_id']}/{seed}/cell",
        "cell_receipt_hash": cell_hash,
        "restart_ref": f"artifact://projects/p1/parents/{case['case_id']}/{seed}/restart",
        "restart_hash": restart_hash,
    }
    paths = {
        record["cell_receipt_ref"]: cell_path.relative_to(root).as_posix(),
        record["restart_ref"]: restart_path.relative_to(root).as_posix(),
    }
    if production:
        fixed = _fixed_receipt(seed)
        fixed_path = root / f"parents/{case['case_id']}-{seed}-fixed.json"
        fixed_hash = _write(fixed_path, json.dumps(fixed, sort_keys=True).encode())
        record.update(
            fixed_cell_receipt=fixed,
            fixed_cell_receipt_ref=f"artifact://projects/p1/parents/{case['case_id']}/{seed}/fixed",
            fixed_cell_receipt_hash=fixed_hash,
        )
        paths[record["fixed_cell_receipt_ref"]] = fixed_path.relative_to(root).as_posix()
    parent_stage = "fixed_cell_equilibration" if production else "npt_equilibration"
    envelope = {
        "identity": {
            "project_id": "p1",
            "case_id": case["case_id"],
            "protocol": case["parameters"]["protocol"],
            "replica_id": f"replica-{seed}",
            "stage": parent_stage,
        },
        "parent_task_id": "--".join(
            (
                "p1",
                case["case_id"],
                case["parameters"]["protocol"],
                f"replica-{seed}",
                parent_stage,
            )
        ),
        "cell_receipt_ref": record["cell_receipt_ref"],
        "cell_receipt_hash": record["cell_receipt_hash"],
        "fixed_cell_receipt_ref": record.get("fixed_cell_receipt_ref"),
        "fixed_cell_receipt_hash": record.get("fixed_cell_receipt_hash"),
        "restart_ref": record["restart_ref"],
        "restart_hash": record["restart_hash"],
    }
    envelope_path = root / f"parents/{case['case_id']}-{seed}-{parent_stage}-envelope.json"
    record["parent_envelope_ref"] = (
        f"artifact://projects/p1/parents/{case['case_id']}/{seed}/{parent_stage}-envelope"
    )
    record["parent_envelope_hash"] = _write(
        envelope_path, json.dumps(envelope, sort_keys=True).encode()
    )
    paths[record["parent_envelope_ref"]] = envelope_path.relative_to(root).as_posix()
    return key, record, paths


def test_later_stage_requires_parent_receipts_and_namespaces_dependencies(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    waiting = DiffusionPreparationSteps().prepare(
        _request(tmp_path, snapshot, source_paths, stage="fixed_cell_equilibration")
    )
    assert waiting.status is StepStatus.WAITING
    assert waiting.error_code == "PARENT_QUALIFICATION_REQUIRED"

    parents, extra_paths = {}, {}
    for seed in snapshot["cases"][0]["parameters"]["replica_seeds"]:
        key, record, paths = _parent_record(tmp_path, snapshot["cases"][0], seed, production=False)
        parents[key] = record
        extra_paths.update(paths)
    source_paths.update(extra_paths)
    result = DiffusionPreparationSteps().prepare(
        _request(
            tmp_path,
            snapshot,
            source_paths,
            stage="fixed_cell_equilibration",
            parent_receipts=parents,
        )
    )
    for task_data in result.payload["execution_tasks"]:
        task = ExecutionTask.model_validate(task_data)
        identity = result.payload["identity_map"][task.task_id]
        assert task.dependencies == [
            task.task_id.replace("fixed_cell_equilibration", "npt_equilibration")
        ]
        assert identity["stage"] == "fixed_cell_equilibration"


def test_production_rejects_replaced_restart_file(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    parents, extra_paths = {}, {}
    for seed in snapshot["cases"][0]["parameters"]["replica_seeds"]:
        key, record, paths = _parent_record(tmp_path, snapshot["cases"][0], seed, production=True)
        parents[key] = record
        extra_paths.update(paths)
    source_paths.update(extra_paths)
    replaced = tmp_path / source_paths[next(iter(parents.values()))["restart_ref"]]
    replaced.write_bytes(b"replacement")

    with pytest.raises(ValueError, match="restart.*hash"):
        DiffusionPreparationSteps().prepare(
            _request(
                tmp_path,
                snapshot,
                source_paths,
                stage="production",
                parent_receipts=parents,
            )
        )


def test_parent_envelope_cannot_be_exchanged_between_cases_with_same_seed(
    tmp_path: Path,
) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path, two_protocols=True)
    first, second = snapshot["cases"]
    key_a, _, paths_a = _parent_record(tmp_path, first, 11, production=False)
    _, parent_b, paths_b = _parent_record(tmp_path, second, 11, production=False)
    source_paths.update(paths_a)
    source_paths.update(paths_b)

    with pytest.raises(ValueError, match="parent envelope identity"):
        DiffusionPreparationSteps().prepare(
            _request(
                tmp_path,
                snapshot,
                source_paths,
                stage="fixed_cell_equilibration",
                case_ids=[first["case_id"]],
                parent_receipts={key_a: parent_b},
            )
        )


def test_production_uses_each_replica_restart_and_namespaced_parent(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    parents, extra_paths = {}, {}
    for seed in snapshot["cases"][0]["parameters"]["replica_seeds"]:
        key, record, paths = _parent_record(tmp_path, snapshot["cases"][0], seed, production=True)
        parents[key] = record
        extra_paths.update(paths)
    source_paths.update(extra_paths)

    result = DiffusionPreparationSteps().prepare(
        _request(
            tmp_path,
            snapshot,
            source_paths,
            stage="production",
            parent_receipts=parents,
        )
    )

    assert result.status is StepStatus.COMPLETED
    for task_data in result.payload["execution_tasks"]:
        task = ExecutionTask.model_validate(task_data)
        assert task.dependencies == [task.task_id.replace("production", "fixed_cell_equilibration")]
        assert task.input_hash == execution_input_hash(
            tmp_path / task.work_path, task.forward_files
        )


def test_changed_parameters_with_same_task_identity_refuse_to_overwrite_prepared_files(
    tmp_path: Path,
) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    first = DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))
    first_task = first.payload["execution_tasks"][0]
    input_path = tmp_path / first_task["work_path"] / "input.lammps"
    original = input_path.read_bytes()
    snapshot["cases"][0]["state"]["temperature_K"] = 1300.0
    snapshot["cases"][0]["parameters"]["temperature_K"] = 1300.0

    with pytest.raises(ValueError, match="existing prepared input"):
        DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))

    assert input_path.read_bytes() == original


def test_all_destination_conflicts_are_checked_before_any_task_is_written(
    tmp_path: Path,
) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    task_ids = [
        "--".join(
            (
                "p1",
                "case-a",
                "staged_nvt",
                f"replica-{seed}",
                "npt_equilibration",
            )
        )
        for seed in (11, 13)
    ]
    work_dirs = [
        tmp_path / ".diffusion-prepared" / hashlib.sha256(task_id.encode()).hexdigest()[:24]
        for task_id in task_ids
    ]
    _write(work_dirs[1] / "input.lammps", b"conflicting approved input")

    with pytest.raises(ValueError, match="existing prepared input"):
        DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))

    assert not work_dirs[0].exists()


def test_source_potential_allows_normalized_trailing_newline(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    potential_path = tmp_path / source_paths["potential.mod"]
    potential_path.write_bytes(potential_path.read_bytes() + b"\n")
    digest = _sha(potential_path)
    snapshot["model_evidence"]["potential_sha256"] = digest
    snapshot["source_hashes"]["potential.mod"] = digest

    result = DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))

    assert result.status is StepStatus.COMPLETED


def test_model_evidence_must_resolve_to_actual_unchanged_files(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    evidence_ref = snapshot["model_evidence"]["evidence_refs"][0]
    (tmp_path / source_paths[evidence_ref]).write_bytes(b"replaced assertion")

    with pytest.raises(ValueError, match="model evidence.*hash"):
        DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))


def test_missing_preflight_package_returns_waiting(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)

    result = DiffusionPreparationSteps().prepare(
        _request(tmp_path, snapshot, source_paths, stage="preflight", case_ids=[])
    )

    assert result.status is StepStatus.WAITING
    assert result.error_code == "PREFLIGHT_PACKAGE_REQUIRED"


def test_preflight_uses_one_frozen_task_and_actual_checker_and_sources(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    input_path = tmp_path / "preflight/input.lammps"
    input_hash = _write(input_path, b"run 0")
    digest = hashlib.sha256()
    digest.update(b"input.lammps\0")
    digest.update(bytes.fromhex(input_hash))
    task = ExecutionTask(
        task_id="frozen-preflight",
        run_id="diffusion-run",
        execution_profile_id="cluster-a",
        execution_profile_hash=snapshot["profile_hash"],
        command="lmp -in input.lammps",
        work_path=".diffusion-preflight/frozen-preflight",
        forward_files=["input.lammps"],
        backward_files=["log.lammps"],
        expected_outputs=["log.lammps"],
        input_hash=digest.hexdigest(),
        approval_hash="d" * 64,
        dependencies=[],
    )
    task_path = tmp_path / "preflight/task.json"
    checker_path = tmp_path / "preflight/checker.py"
    snapshot["short_test_package"].update(
        task_hash=_write(
            task_path, json.dumps(task.model_dump(mode="json"), sort_keys=True).encode()
        ),
        checker_hash=_write(checker_path, b"CHECKER_VERSION = '1'"),
        source_hashes={"input.lammps": input_hash},
    )
    source_paths.update(
        {
            snapshot["short_test_package"]["task_ref"]: task_path.relative_to(tmp_path).as_posix(),
            snapshot["short_test_package"]["checker_ref"]: checker_path.relative_to(
                tmp_path
            ).as_posix(),
            "input.lammps": input_path.relative_to(tmp_path).as_posix(),
        }
    )

    result = DiffusionPreparationSteps().prepare(
        _request(tmp_path, snapshot, source_paths, stage="preflight", case_ids=[])
    )

    assert result.status is StepStatus.COMPLETED
    assert result.payload["execution_tasks"] == [task.model_dump(mode="json")]
    assert result.payload["identity_map"]["frozen-preflight"]["stage"] == "preflight"


def test_preflight_rejects_wrong_run_or_dependencies(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    input_path = tmp_path / "preflight/input.lammps"
    input_hash = _write(input_path, b"run 0")
    digest = hashlib.sha256(b"input.lammps\0" + bytes.fromhex(input_hash)).hexdigest()
    task = ExecutionTask(
        task_id="frozen-preflight",
        run_id="another-project-run",
        execution_profile_id="cluster-a",
        execution_profile_hash=snapshot["profile_hash"],
        command="lmp -in input.lammps",
        work_path=".diffusion-preflight/frozen-preflight",
        forward_files=["input.lammps"],
        backward_files=["log.lammps"],
        expected_outputs=["log.lammps"],
        input_hash=digest,
        approval_hash="d" * 64,
        dependencies=["foreign-task"],
    )
    task_path = tmp_path / "preflight/task.json"
    checker_path = tmp_path / "preflight/checker.py"
    snapshot["short_test_package"].update(
        task_hash=_write(task_path, json.dumps(task.model_dump(mode="json")).encode()),
        checker_hash=_write(checker_path, b"CHECKER_VERSION = '1'"),
        source_hashes={"input.lammps": input_hash},
    )
    source_paths.update(
        {
            snapshot["short_test_package"]["task_ref"]: task_path.relative_to(tmp_path).as_posix(),
            snapshot["short_test_package"]["checker_ref"]: checker_path.relative_to(
                tmp_path
            ).as_posix(),
            "input.lammps": input_path.relative_to(tmp_path).as_posix(),
        }
    )

    with pytest.raises(ValueError, match="run_id|dependencies"):
        DiffusionPreparationSteps().prepare(
            _request(tmp_path, snapshot, source_paths, stage="preflight", case_ids=[])
        )


def test_structure_receipt_integer_counts_are_read_from_actual_file(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    receipt_path = tmp_path / source_paths[snapshot["cases"][0]["structure_receipt_ref"]]
    receipt = json.loads(receipt_path.read_text("utf-8"))
    receipt["composition_counts"] = {"E00": 2, "E52": 2}
    snapshot["cases"][0]["structure_receipt_hash"] = _write(
        receipt_path, json.dumps(receipt, sort_keys=True).encode()
    )
    snapshot["source_hashes"]["structure-receipt/case-a.json"] = snapshot["cases"][0][
        "structure_receipt_hash"
    ]

    with pytest.raises(ValueError, match="integer composition counts"):
        DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))


def test_workspace_and_source_paths_cannot_escape(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    source_paths[snapshot["cases"][0]["structure_ref"]] = "../outside.data"

    with pytest.raises(ValueError, match="workspace"):
        DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))


def test_prepared_work_directory_symlink_cannot_escape_workspace(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    link = tmp_path / ".diffusion-prepared"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable on this platform")

    with pytest.raises(ValueError, match="work directory.*workspace"):
        DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))


def test_diffusion_requires_explicit_safe_lammps_executable(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    with pytest.raises(ValueError, match="explicitly configured"):
        DiffusionPreparationSteps().prepare(
            _request(tmp_path, snapshot, source_paths, lammps_executable=None)
        )
    with pytest.raises(ValueError, match="unsafe syntax"):
        DiffusionPreparationSteps().prepare(
            _request(tmp_path, snapshot, source_paths, lammps_executable="lmp -in")
        )
    result = DiffusionPreparationSteps().prepare(
        _request(tmp_path, snapshot, source_paths, lammps_executable="/opt/LAMMPS MPI/lmp")
    )
    task = ExecutionTask.model_validate(result.payload["execution_tasks"][0])
    assert task.command == "'/opt/LAMMPS MPI/lmp' -in input.lammps"


def test_structure_receipt_atom_style_is_used_in_lammps_input(tmp_path: Path) -> None:
    snapshot, source_paths = _prepared_snapshot(tmp_path)
    receipt_path = tmp_path / source_paths[snapshot["cases"][0]["structure_receipt_ref"]]
    receipt = json.loads(receipt_path.read_text("utf-8"))
    receipt["metadata"]["atom_style"] = "charge"
    snapshot["cases"][0]["structure_receipt_hash"] = _write(
        receipt_path, json.dumps(receipt, sort_keys=True).encode()
    )
    snapshot["source_hashes"]["structure-receipt/case-a.json"] = snapshot["cases"][0][
        "structure_receipt_hash"
    ]
    result = DiffusionPreparationSteps().prepare(_request(tmp_path, snapshot, source_paths))
    task = ExecutionTask.model_validate(result.payload["execution_tasks"][0])
    input_path = tmp_path / task.work_path / "input.lammps"
    assert "atom_style charge" in input_path.read_text()

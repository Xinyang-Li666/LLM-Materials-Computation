from __future__ import annotations

from copy import deepcopy

import pytest
from llm_materials.contracts.model import ModelUsageContract
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.workflow.approval import content_hash
from llm_materials.workflow.diffusion_models import (
    DiffusionAnalysisPlan,
    DiffusionExecutionReceipt,
    DiffusionPreparationSnapshot,
)
from pydantic import ValidationError

H = "a" * 64
H2 = "b" * 64
H3 = "c" * 64


def _parameters(*, protocol: str = "staged_nvt", seeds: tuple[int, ...] = (11, 13)) -> dict:
    return {
        "protocol": protocol,
        "temperature_K": 1200.0,
        "pressure_GPa": 0.0,
        "timestep_ps": 0.001,
        "warmup_steps": 100,
        "npt_equilibration_steps": 1000,
        "nvt_equilibration_steps": 1000,
        "nve_pre_equilibration_steps": 100 if protocol == "staged_nve" else 0,
        "production_steps": 4000,
        "dump_every": 100,
        "thermo_every": 100,
        "tdamp_ps": 0.1,
        "pdamp_ps": 1.0,
        "max_temperature_deviation_K": 50.0,
        "max_pressure_deviation_GPa": 0.5,
        "max_cell_relative_deviation": 0.01,
        "max_nve_energy_drift_eV_per_atom_ps": 0.001,
        "max_temperature_trend_K_per_ns": 5.0,
        "replica_seeds": seeds,
    }


def _analysis(case_id: str) -> dict:
    return {
        "analysis_id": f"analysis-{case_id}",
        "study_id": case_id,
        "recipe_ref": "recipe://diffusion/v1",
        "parameters": {
            "selection": "type E00",
            "reference_frame": "lab",
            "maximum_lag_ps": 0.05,
            "block_length_ps": 0.2,
            "minimum_blocks": 8,
            "bootstrap_samples": 100,
            "bootstrap_seed": 37,
            "maximum_working_memory_bytes": 1_000_000,
            "window_mode": "pre_registered",
            "window_start_ps": 0.0,
            "window_end_ps": 4.0,
        },
        "unit_system": {
            "time": "ps",
            "length": "angstrom",
            "energy": "eV",
            "pressure": "GPa",
            "volume": "angstrom^3",
        },
        "output_root": f"analysis/{case_id}",
        "input_roles": ["trajectory", "thermo", "archive_manifest"],
    }


def _resource() -> dict:
    return {
        "nodes": 1,
        "cpu_per_node": 8,
        "gpu_per_node": 1,
        "memory_gb": 32,
        "walltime_minutes": 60,
        "queue": "gpu",
        "group_size": 1,
        "parallel_degree": 1,
        "environment_modules": [],
        "source_files": [],
        "environment_values": {},
    }


def _remove_binding_element(data: dict) -> None:
    for field in ("type_map", "lammps_type_ids", "atomic_masses"):
        data["model_binding"][field] = dict(data["model_binding"][field])
        data["model_binding"][field].pop("E51")


def _snapshot_data() -> dict:
    elements = [f"E{i:02d}" for i in range(53)]
    type_map = {element: index for index, element in enumerate(elements)}
    lammps_ids = {element: index + 1 for index, element in enumerate(elements)}
    masses = {element: float(index + 1) for index, element in enumerate(elements)}
    contract = {
        "model_id": "dp-53",
        "file_ref": "models/dp-53.pb",
        "file_hash": H,
        "model_format": "deepmd",
        "type_map": type_map,
        "material_scope": ["synthetic binary liquids"],
        "composition_ranges": {
            "E00": {"minimum": 0.75, "maximum": 0.75},
            "E52": {"minimum": 0.25, "maximum": 0.25},
        },
        "structure_types": ["liquid"],
        "temperature_range_K": {"minimum": 1000.0, "maximum": 1500.0},
        "pressure_range_GPa": {"minimum": -1.0, "maximum": 1.0},
        "supported_properties": ["energy", "force", "virial"],
        "forbidden_regions": [],
        "known_limitations": ["project evidence remains user attested"],
        "source": "user_provided",
        "citation": "user supplied",
        "license": "private",
        "distribution_policy": "private",
    }
    binding = {
        "model_contract_id": "dp-53",
        "model_ref": "models/dp-53.pb",
        "model_hash": H,
        "model_format": "deepmd",
        "type_map": type_map,
        "lammps_type_ids": lammps_ids,
        "atomic_masses": masses,
        "pair_style": "deepmd ../dp-53.pb",
        "pair_coeff": "* * " + " ".join(elements),
        "supported_computes": ["energy", "force", "virial"],
        "software_constraints": ["DeePMD enabled LAMMPS"],
        "temperature_range_K": [1000.0, 1500.0],
        "pressure_range_GPa": [-1.0, 1.0],
    }
    case = {
        "case_id": "case-a",
        "state": {"elements": ["E00", "E52"], "temperature_K": 1200.0, "pressure_GPa": 0.0},
        "composition": {"E00": 0.75, "E52": 0.25},
        "phase": "liquid",
        "parameters": _parameters(),
        "structure_ref": "artifact://projects/p1/structures/case-a.data",
        "structure_hash": H2,
        "structure_receipt_ref": "artifact://projects/p1/receipts/case-a.json",
        "structure_receipt_hash": H,
        "structure_composition_counts": {"E00": 3, "E52": 1},
    }
    stages = [
        "preflight",
        "npt_equilibration",
        "fixed_cell_equilibration",
        "production",
        "analysis",
    ]
    resources_by_stage = {
        stage: {
            "resources": _resource(),
            "max_tasks": 4 if stage != "preflight" else 1,
            "cost_summary": {
                "gpu_hours": 4.0 if stage != "preflight" else 1.0,
                "cpu_hours": 32.0 if stage != "preflight" else 8.0,
                "storage_gb": 2.0,
                "walltime_hours": 4.0 if stage != "preflight" else 1.0,
                "money": 0.0,
            },
        }
        for stage in stages
    }
    return {
        "schema_version": 1,
        "project_id": "p1",
        "campaign_kind": "atomic_self_diffusion",
        "design_hash": H,
        "plan_hash": H2,
        "cases": [case],
        "model_binding": binding,
        "model_contract": contract,
        "model_evidence": {
            "contract_ref": "artifact://projects/p1/contracts/dp-53.json",
            "contract_hash": content_hash(contract),
            "model_sha256": H,
            "potential_sha256": H3,
            "evidence_refs": ["artifact://projects/p1/evidence/user-statement.json"],
            "evidence_hashes": {"artifact://projects/p1/evidence/user-statement.json": H},
            "level": "user_attested",
            "allowed_case_ids": ["case-a"],
        },
        "profile_ref": "profile://cluster-a/v1",
        "profile_hash": H,
        "resources_by_stage": resources_by_stage,
        "strategy": {"mode": "sliding_window", "max_unfinished": 2},
        "short_test_package": {
            "task_ref": "artifact://projects/p1/preflight/task.json",
            "task_hash": H,
            "source_hashes": {"in.lammps": H, "structure.data": H2, "model.pb": H},
            "resources": _resource(),
            "checker_ref": "artifact://projects/p1/checkers/preflight.json",
            "checker_hash": H2,
        },
        "source_hashes": {
            "model.pb": H,
            "potential.mod": H3,
            "structure/case-a.data": H2,
            "structure-receipt/case-a.json": H,
        },
        "qualification_windows": {
            "npt_equilibration": {
                "start_step": 500,
                "end_step": 1000,
                "parameters": {"max_temperature_deviation_K": 50.0},
            },
            "fixed_cell_equilibration": {
                "start_step": 500,
                "end_step": 1000,
                "parameters": {"max_cell_relative_deviation": 0.01},
            },
            "production": {
                "start_step": 0,
                "end_step": 4000,
                "parameters": {"phase_evidence_required": True},
            },
        },
        "analysis_requests": [_analysis("case-a")],
        "budget": {
            "gpu_hours": 21.0,
            "cpu_hours": 168.0,
            "storage_gb": 12.0,
            "walltime_hours": 21.0,
            "max_concurrent_jobs": 2,
            "max_attempts": 21,
            "currency_code": None,
            "money_limit": 0.0,
        },
        "execution_context_ref": "artifact://projects/p1/execution/context.json",
        "collection_mode": "server_archive",
        "collection_parameters": {
            "archive_root": "/persistent/diffusion",
            "approved_persistent_root": "/persistent",
            "manifest_name": "archive-manifest.json",
        },
    }


def test_complete_53_type_model_accepts_two_present_elements_and_keeps_attestation() -> None:
    snapshot = DiffusionPreparationSnapshot.model_validate(_snapshot_data())

    assert len(snapshot.model_binding.type_map) == 53
    assert snapshot.cases[0].state.elements == ("E00", "E52")
    assert snapshot.model_evidence.level.value == "user_attested"
    assert isinstance(snapshot.model_binding, DPModelBinding)
    assert isinstance(snapshot.model_contract, ModelUsageContract)
    assert isinstance(snapshot.analysis_requests[0], DiffusionAnalysisPlan)
    assert "artifact_hashes" not in DiffusionAnalysisPlan.model_fields


@pytest.mark.parametrize(
    ("mutation", "match"),
    [
        (lambda data: data["cases"].append(deepcopy(data["cases"][0])), "case IDs"),
        (lambda data: data["cases"][0]["composition"].update(E00=0.7), "sum to one"),
        (
            lambda data: data["cases"][0]["structure_composition_counts"].update(E00=2),
            "integer counts",
        ),
        (lambda data: data["cases"][0]["parameters"].update(temperature_K=1250.0), "state point"),
        (lambda data: data["model_evidence"].update(allowed_case_ids=[]), "allowed_case_ids"),
        (lambda data: data["model_binding"].update(model_hash=H2), "model binding"),
        (lambda data: data["model_evidence"].update(contract_hash=H2), "contract hash"),
        (lambda data: data["model_evidence"].update(potential_sha256=H2), "source_hashes"),
        (_remove_binding_element, "type map"),
        (lambda data: data["resources_by_stage"].pop("production"), "every execution stage"),
        (lambda data: data["budget"].update(gpu_hours=1.0), "budget"),
        (
            lambda data: data.update(execution_context_ref="artifact://projects/other/context"),
            "project",
        ),
        (lambda data: data["cases"][0].update(structure_ref="../outside.data"), "reference"),
        (lambda data: data["model_evidence"].update(level="validated"), "level"),
        (lambda data: data["model_evidence"].update(evidence_refs=[]), "evidence"),
        (lambda data: data["short_test_package"].update(source_hashes={}), "source_hashes"),
        (lambda data: data.update(collection_parameters={}), "collection_parameters"),
        (
            lambda data: data["collection_parameters"].update(
                archive_root="/outside/diffusion"
            ),
            "approved persistent root",
        ),
    ],
)
def test_snapshot_rejects_incomplete_or_inconsistent_contract(mutation, match: str) -> None:
    data = _snapshot_data()
    mutation(data)

    with pytest.raises(ValidationError, match=match):
        DiffusionPreparationSnapshot.model_validate(data)


def test_same_contract_program_accepts_another_material_configuration() -> None:
    data = _snapshot_data()
    case = data["cases"][0]
    case["case_id"] = "case-z"
    case["structure_ref"] = "artifact://projects/p1/structures/case-z.data"
    case["structure_receipt_ref"] = "artifact://projects/p1/receipts/case-z.json"
    data["model_evidence"]["allowed_case_ids"] = ["case-z"]
    data["source_hashes"] = {
        "model.pb": H,
        "potential.mod": H3,
        "structure/case-z.data": H2,
        "structure-receipt/case-z.json": H,
    }
    data["analysis_requests"] = [_analysis("case-z")]

    snapshot = DiffusionPreparationSnapshot.model_validate(data)

    assert snapshot.cases[0].case_id == "case-z"


def test_different_cases_may_reuse_replica_seed_without_identity_collision() -> None:
    data = _snapshot_data()
    second = deepcopy(data["cases"][0])
    second.update(
        case_id="case-b",
        structure_ref="artifact://projects/p1/structures/case-b.data",
        structure_receipt_ref="artifact://projects/p1/receipts/case-b.json",
    )
    data["cases"].append(second)
    data["model_evidence"]["allowed_case_ids"] = ["case-a", "case-b"]
    data["source_hashes"].update(
        {
            "structure/case-b.data": H2,
            "structure-receipt/case-b.json": H,
        }
    )
    data["analysis_requests"].append(_analysis("case-b"))

    snapshot = DiffusionPreparationSnapshot.model_validate(data)

    assert snapshot.cases[0].parameters.replica_seeds == snapshot.cases[1].parameters.replica_seeds


def test_npt_stage_limit_covers_every_case_replica() -> None:
    data = _snapshot_data()
    data["cases"][0]["parameters"]["replica_seeds"] = [11, 13, 17, 19, 23]

    with pytest.raises(ValidationError, match="npt_equilibration"):
        DiffusionPreparationSnapshot.model_validate(data)


def test_execution_receipt_binds_project_identity_and_status() -> None:
    receipt = DiffusionExecutionReceipt.model_validate(
        {
            "project_id": "p1",
            "case_id": "case-a",
            "protocol": "staged_nvt",
            "replica_id": "replica-11",
            "stage": "production",
            "preparation_hash": H,
            "submission_version": 1,
            "submission_hash": H2,
            "task_id": "p1-case-a-staged_nvt-replica-11-production",
            "attempt_id": "attempt-1",
            "job_id": None,
            "output_manifest_ref": "artifact://projects/p1/outputs/attempt-1.json",
            "output_manifest_hash": H,
            "qualification_ref": "artifact://projects/p1/qualification/attempt-1.json",
            "qualification_hash": H2,
            "scheduler_status": "FINISHED",
            "output_status": "complete",
            "scientific_status": "qualified",
            "failure_codes": [],
        }
    )
    assert receipt.stage.value == "production"

    bad = receipt.model_dump(mode="json")
    bad["qualification_ref"] = "artifact://projects/other/qualification/attempt-1.json"
    with pytest.raises(ValidationError, match="project"):
        DiffusionExecutionReceipt.model_validate(bad)

    bad = receipt.model_dump(mode="json")
    bad["failure_codes"] = ["TEMPERATURE_DRIFT"]
    with pytest.raises(ValidationError, match="scientific status"):
        DiffusionExecutionReceipt.model_validate(bad)

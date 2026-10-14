import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from llm_materials.analysis.elastic import (
    ElasticAnalysisParameters,
    ElasticObservation,
    analyze_elastic_tensor,
)
from llm_materials.analysis.models import TerminalStatus
from llm_materials.contracts.decision import ResourceCost
from llm_materials.execution.control import (
    CancellationCoordinator,
    RetryBudgetError,
    RetryCoordinator,
)
from llm_materials.execution.ledger import CancellationPhase, ExecutionLedger
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceRequest,
    ResourceUsage,
)
from llm_materials.execution.worker import (
    BackendObservation,
    ExecutionWorker,
    SubmissionUncertainError,
)
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.reporting.builder import ReportBuilder, ReportRequest
from llm_materials.reporting.export import write_markdown
from llm_materials.reporting.models import (
    ClaimCategory,
    ReportClaim,
    ReproducibilityLevel,
)
from llm_materials.reporting.release_audit import audit_release_tree
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.validation.capabilities import LammpsRuntimeProfile
from llm_materials.validation.preflight import (
    PreflightOutputBundle,
    PreflightRequest,
    PreflightStatus,
    evaluate_preflight_outputs,
    materialize_preflight_task,
)
from llm_materials.validation.static import StaticValidationRequest, validate_lammps_static
from llm_materials.workflow.resume import (
    AuthoritativeSessionData,
    CancellationSyncState,
    ReconciliationStatus,
    SessionStateReader,
    TaskResumeItem,
)
from llm_materials.workflow.service import WorkflowService
from llm_materials.workflow.states import WorkflowPhase
from scientific_reasoning.adapter import (
    SciCrucibleAdapter,
    SciCrucibleHealthPayload,
    SciCrucibleHit,
    SciCrucibleReasoningPayload,
    SciCrucibleSearchPayload,
    SciCrucibleStatement,
)
from scientific_reasoning.models import (
    KnowledgeScope,
    PermissionLevel,
    PublicationScope,
    ReasoningBudget,
    ReasoningRequest,
    SourceType,
)

ROOT = Path(__file__).parents[3]
NOW = datetime(2026, 9, 17, tzinfo=UTC)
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
pair_style deepmd ../synthetic-model.pb
pair_coeff * *
"""
SUCCESS_LOG = """LAMMPS (synthetic local acceptance)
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


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def model_binding(model_hash: str) -> DPModelBinding:
    return DPModelBinding(
        model_contract_id="synthetic-contract-not-user-dp",
        model_ref="models/synthetic-model.pb",
        model_hash=model_hash,
        model_format="deepmd",
        type_map={"Hf": 0, "C": 1},
        lammps_type_ids={"Hf": 1, "C": 2},
        atomic_masses={"Hf": 178.49, "C": 12.011},
        pair_style="deepmd ../synthetic-model.pb",
        pair_coeff="* *",
        supported_computes=("energy", "force", "virial"),
        software_constraints=("synthetic local acceptance only",),
        temperature_range_K=(0.0, 4000.0),
        pressure_range_GPa=(-1.0, 20.0),
    )


def runtime() -> LammpsRuntimeProfile:
    return LammpsRuntimeProfile.create(
        execution_profile_id="synthetic-local",
        execution_profile_hash="e" * 64,
        command_argv=("lmp_mpi",),
        lammps_version="synthetic-not-executed",
        deepmd_version="synthetic-not-executed",
        executable_hash="c" * 64,
        capabilities=(
            "lammps:pair_style/deepmd",
            "lammps:compute/centroid-stress-atom",
        ),
    )


def resources() -> ResourceRequest:
    return ResourceRequest(
        nodes=1,
        cpu_per_node=4,
        gpu_per_node=1,
        memory_gb=8,
        walltime_minutes=5,
        queue="local-test",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )


def output_bundle(
    log_text: str = SUCCESS_LOG, dump_text: str = SUCCESS_DUMP
) -> PreflightOutputBundle:
    content = {
        "log.lammps": log_text,
        "preflight.dump": dump_text,
        "stdout.log": "completed" if log_text else "",
        "stderr.log": "",
    }
    return PreflightOutputBundle(
        scheduler_succeeded=bool(log_text),
        log_text=log_text,
        dump_text=dump_text,
        stdout_text=content["stdout.log"],
        stderr_text=content["stderr.log"],
        artifact_hashes={name: digest(value.encode()) for name, value in content.items()},
    )


def preflight_package(tmp_path: Path):
    model_bytes = b"synthetic placeholder; never a scientific model"
    model_path = tmp_path / "runs" / "synthetic-model.pb"
    model_path.parent.mkdir(parents=True)
    model_path.write_bytes(model_bytes)
    work = tmp_path / "runs" / "preflight-elastic"
    work.mkdir()
    (work / "structure.data").write_text("synthetic LAMMPS data\n", encoding="utf-8")
    binding = model_binding(digest(model_bytes))
    static = validate_lammps_static(
        StaticValidationRequest(
            entrypoint="in.setup",
            files={"in.setup": SETUP, "potential.mod": POTENTIAL},
            expected_lammps_type_ids=binding.lammps_type_ids,
            allowed_external_paths=("../synthetic-model.pb",),
        )
    )
    request = PreflightRequest(
        input_id="elastic-local",
        recipe_id="elastic-finite-strain-v1",
        run_id="run-elastic-local",
        work_path="runs/preflight-elastic",
        source_input_hash="a" * 64,
        model_binding=binding,
        runtime_profile=runtime(),
        static_report=static,
        kind="run_zero",
        required_capabilities=("lammps:pair_style/deepmd",),
    )
    return materialize_preflight_task(
        workspace_root=tmp_path,
        request=request,
        setup_input=SETUP,
        potential_mod=POTENTIAL,
        model_path=model_path,
        resources=resources(),
        approval_hash="d" * 64,
    )


def elastic_observations(*, omit_mode: int | None = None) -> tuple[ElasticObservation, ...]:
    diagonal = (500.0, 500.0, 500.0, 175.0, 175.0, 175.0)
    observations = []
    for mode, modulus in enumerate(diagonal):
        if mode == omit_mode:
            continue
        for strain in (-0.01, -0.005, 0.005, 0.01):
            observations.append(
                ElasticObservation(
                    task_id=f"elastic-{mode}-{strain:+.3f}",
                    engineering_strain=tuple(
                        strain if column == mode else 0.0 for column in range(6)
                    ),
                    stress_GPa=tuple(
                        modulus * strain if row == mode else 0.0 for row in range(6)
                    ),
                )
            )
    return tuple(observations)


class KnowledgeBackend:
    def search(self, query: str, topic_paths: tuple[str, ...], limit: int):
        return SciCrucibleSearchPayload(
            hits=(
                SciCrucibleHit(
                    page_id="elastic-method",
                    page_kind="method",
                    title="Finite-strain elastic method",
                    locator="knowledge://scicrucible/elastic-method",
                    content_hash="f" * 64,
                    excerpt_ref="knowledge://scicrucible/elastic-method#approved-excerpt",
                    retrieved_at=NOW,
                ),
            )
        )

    def reason(self, question: str, evidence_ids: tuple[str, ...]):
        return SciCrucibleReasoningPayload(
            supported_interpretations=(
                SciCrucibleStatement(
                    statement="The complete strain basis supports tensor fitting.",
                    evidence_ids=("elastic-method",),
                ),
            )
        )

    def health(self, topic_paths: tuple[str, ...]):
        return SciCrucibleHealthPayload(metrics={"indexed_pages": 1})


def reasoning_result():
    scope = KnowledgeScope(
        project_id="local-elastic",
        topic_paths=("ultra-high-temperature-ceramics",),
        allowed_source_types=(SourceType.KNOWLEDGE_METHOD,),
        allow_external_llm=False,
        allow_full_text_external=False,
        publication_scope=PublicationScope.PRIVATE_RESEARCH,
    )
    return SciCrucibleAdapter(KnowledgeBackend()).reason(
        ReasoningRequest(
            request_id="reason-local-elastic",
            research_contract_ref="contract://local-elastic/v1",
            analysis_refs=("analysis://local-elastic",),
            question="Is the elastic tensor fit supported?",
            knowledge_scope=scope,
            permission_level=PermissionLevel.L0,
            budget=ReasoningBudget(max_search_hits=5, max_tool_calls=2, max_model_tokens=2000),
        )
    )


def test_local_elastic_workflow_closes_trusted_and_anomaly_paths(tmp_path: Path) -> None:
    workflow = WorkflowService(EventStore(StorageLayout(tmp_path / "state")))
    workflow.create_project("local-elastic", "researcher")
    workflow.approve_design("local-elastic", "1" * 64, "researcher")
    workflow.approve_plan("local-elastic", "2" * 64, "researcher")
    workflow.authorize_start("local-elastic", "researcher")
    assert workflow.status("local-elastic").phase is WorkflowPhase.READY

    package = preflight_package(tmp_path)
    preflight = evaluate_preflight_outputs(
        package=package, attempt_id="local-preflight", outputs=output_bundle()
    )
    assert preflight.status is PreflightStatus.PASSED
    assert preflight.scientific_conclusion_allowed is False

    trusted = analyze_elastic_tensor(elastic_observations(), ElasticAnalysisParameters())
    anomaly = analyze_elastic_tensor(
        elastic_observations(omit_mode=5), ElasticAnalysisParameters()
    )
    assert trusted.terminal_status is TerminalStatus.VERIFIED_RESULT
    assert anomaly.terminal_status is TerminalStatus.INCONCLUSIVE
    assert anomaly.failure_codes == ("MISSING_STRAIN_MODE",)

    reasoning = reasoning_result()
    assert reasoning.supported_interpretations
    report = ReportBuilder().build(
        ReportRequest(
            report_id="report-local-elastic",
            project_id="local-elastic",
            title="Local Synthetic Elastic Acceptance",
            research_contract_hash="1" * 64,
            claims=(
                ReportClaim(
                    claim_id="synthetic-elastic-tensor",
                    category=ClaimCategory.DERIVED,
                    statement="Synthetic complete-basis elasticity passed deterministic gates.",
                    value=[list(row) for row in trusted.symmetrized_tensor_GPa],
                    unit="GPa",
                    uncertainty=0.0,
                    conditions={"fixture": "exact synthetic linear response"},
                    structure_ref="artifact://fixtures/synthetic-hfc.data",
                    dp_model_ref="contract://synthetic-not-user-dp",
                    analysis_id="local-elastic-analysis",
                    evidence_refs=("artifact://analysis/local-elastic.json",),
                    limitations=("No real DP model or Slurm job was used.",),
                    formal_conclusion=True,
                ),
                ReportClaim(
                    claim_id="missing-mode",
                    category=ClaimCategory.LIMITATION,
                    statement="A missing shear strain mode is correctly inconclusive.",
                    evidence_refs=("artifact://analysis/missing-mode.json",),
                    limitations=("Synthetic fault injection only.",),
                    formal_conclusion=False,
                ),
            ),
            decision_ids=(),
            artifact_refs=("artifact://validation/local-preflight.json",),
            reproducibility_level=ReproducibilityLevel.PUBLIC_REPRODUCIBLE,
        )
    )
    public = tmp_path / "public-reproduction"
    write_markdown(public / "report.md", report.markdown)
    (public / "report-manifest.json").write_text(
        report.manifest.model_dump_json(indent=2), encoding="utf-8"
    )
    assert audit_release_tree(public).passed is True

    acceptance = json.loads(
        (ROOT / "examples/research-project/local-elastic-acceptance.json").read_text(
            encoding="utf-8"
        )
    )
    assert acceptance["execution_mode"] == "synthetic_local"
    assert acceptance["real_slurm_executed"] is False
    assert acceptance["user_dp_binary_used"] is False
    assert acceptance["trusted_case"] == "VERIFIED_RESULT"
    assert acceptance["anomaly_case"] == "MISSING_STRAIN_MODE"


class UncertainBackend:
    def __init__(self) -> None:
        self.submit_count = 0
        self.receipt_visible = False

    def submit(self, attempt: ExecutionAttempt) -> BackendObservation:
        self.submit_count += 1
        raise SubmissionUncertainError("scheduler accepted but response was lost")

    def reconcile_intent(self, attempt, intent):
        if self.receipt_visible:
            return BackendObservation("job-local-1", "waiting")
        return None

    def reconcile(self, attempt: ExecutionAttempt) -> BackendObservation:
        return BackendObservation(attempt.scheduler_job_id, "waiting")


class PendingCancelBackend:
    def cancel(self, attempt: ExecutionAttempt) -> BackendObservation:
        return BackendObservation(attempt.scheduler_job_id, "running")


def execution_task() -> ExecutionTask:
    return ExecutionTask(
        task_id="elastic-task",
        run_id="elastic-run",
        execution_profile_id="local-test",
        execution_profile_hash="c" * 64,
        command="synthetic-no-execution",
        work_path="runs/elastic",
        forward_files=["in.elastic"],
        backward_files=["elastic.json"],
        expected_outputs=["elastic.json"],
        input_hash="a" * 64,
        approval_hash="b" * 64,
        dependencies=[],
    )


def attempt(identifier: str, retry_index: int = 0) -> ExecutionAttempt:
    return ExecutionAttempt(
        attempt_id=identifier,
        task_id="elastic-task",
        submission_hash=("c" if retry_index == 0 else "e") * 40,
        job_hash=("d" if retry_index == 0 else "f") * 40,
        scheduler_job_id=None,
        cluster_id="synthetic-local",
        raw_state="unsubmitted",
        normalized_state=NormalizedExecutionState.UNSUBMITTED,
        retry_index=retry_index,
        reserved_budget=ResourceUsage(cpu_hours=1),
        used_budget=ResourceUsage(),
    )


def test_local_fault_matrix_preserves_idempotency_and_uncertainty(tmp_path: Path) -> None:
    ledger_path = tmp_path / "execution.sqlite3"
    ledger = ExecutionLedger(ledger_path)
    ledger.register_task(execution_task())
    ledger.record_attempt(attempt("attempt-1"))
    backend = UncertainBackend()
    first_worker = ExecutionWorker("worker-a", ledger, backend, lease_seconds=10)
    start = NOW

    assert first_worker.run_once("attempt-1", now=start) is True
    assert backend.submit_count == 1
    backend.receipt_visible = True
    restarted = ExecutionWorker(
        "worker-b", ExecutionLedger(ledger_path), backend, lease_seconds=10
    )
    assert restarted.run_once("attempt-1", now=start + timedelta(seconds=11)) is True
    assert backend.submit_count == 1

    restarted.ledger.append_state("attempt-1", "running")
    cancellation = CancellationCoordinator(
        restarted.ledger, PendingCancelBackend()
    ).cancel("attempt-1", reason="fault injection")
    assert cancellation.phase is CancellationPhase.REQUESTED

    snapshot = AuthoritativeSessionData(
        project_id="local-elastic",
        event_revision=4,
        last_event_hash="a" * 64,
        approvals=(),
        tasks=(
            TaskResumeItem(
                task_id="elastic-task",
                normalized_state=NormalizedExecutionState.RUNNING,
                scheduler_job_id="job-local-1",
                failure_code=None,
                last_local_sequence=2,
                observed_remote_sequence=5,
                cancellation_state=CancellationSyncState.REQUESTED,
            ),
        ),
        analyses=(),
        pending_questions=(),
        next_action=None,
        cache_updated_at=NOW - timedelta(hours=1),
    )

    class Source:
        def load(self, project_id: str) -> AuthoritativeSessionData:
            return snapshot

    resume = SessionStateReader(Source(), now=lambda: NOW).read("local-elastic")
    assert resume.reconciliation_status is ReconciliationStatus.REQUIRED
    assert {item.code for item in resume.reconciliation_issues} == {
        "SERVER_EVENT_SEQUENCE_GAP",
        "CANCELLATION_UNCONFIRMED",
        "LOCAL_CACHE_STALE",
    }

    limit_ledger = ExecutionLedger(tmp_path / "retry-limit.sqlite3")
    limit_ledger.register_task(execution_task())
    limit_ledger.record_attempt(attempt("limit-attempt-1"))
    retry = attempt("limit-attempt-2", retry_index=1)
    with pytest.raises(RetryBudgetError, match="max_attempts"):
        RetryCoordinator(limit_ledger, max_attempts=1).record_retry(
            "limit-attempt-1", retry, source="fault-injection"
        )

    package = preflight_package(tmp_path / "missing-output-case")
    failed = evaluate_preflight_outputs(
        package=package,
        attempt_id="partial-failure",
        outputs=output_bundle(log_text="", dump_text=""),
    )
    assert failed.status is PreflightStatus.FAILED
    assert {"EXECUTION_FAILED", "MODEL_LOAD_FAILED"} <= set(failed.failure_codes)
    assert ResourceCost(cpu_hours=2, walltime_hours=1).cpu_hours == 2

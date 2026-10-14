"""Connect a frozen approved batch to the existing worker and scheduling policies."""

from __future__ import annotations

import copy
from dataclasses import asdict
from pathlib import Path
from typing import Any

from filelock import FileLock

from llm_materials.contracts.execution import ApprovalStage
from llm_materials.execution.array_backend import DPDispatcherArrayBackend, FixedArrayController
from llm_materials.execution.collection import (
    ExecutionArtifactManifest,
    ResultCollector,
    collection_request_for_task,
)
from llm_materials.execution.dpdispatcher_backend import DPDispatcherExecutionBackend
from llm_materials.execution.environment_cache import declared_md_environment_key
from llm_materials.execution.models import NormalizedExecutionState
from llm_materials.execution.strategy import ExecutionStrategyRequest, resolve_execution_strategy
from llm_materials.execution.window import SlidingWindowController
from llm_materials.execution.worker import ExecutionBackend, ExecutionWorker
from llm_materials.validation.preflight import PreflightDiagnosticRule

from .approval import ApprovalError
from .artifacts import ResearchArtifactType
from .events import EventType, make_event
from .research_authorization import ResearchAuthorizationService
from .service import WorkflowService
from .states import WorkflowPhase


class ApprovedExecutionRuntime:
    def __init__(self, workflow: WorkflowService, scopes: ResearchAuthorizationService) -> None:
        self.workflow, self.scopes = workflow, scopes

    def run_cycle(
        self,
        project_id: str,
        *,
        collect_outputs: bool = False,
        reviewed_diagnostic_rules: tuple[PreflightDiagnosticRule, ...] | None = None,
    ) -> dict[str, Any] | None:
        if reviewed_diagnostic_rules is not None and not collect_outputs:
            raise ValueError("diagnostic review requires collect_outputs=True")
        directory = self.workflow.event_store.layout.project_dir(project_id)
        with FileLock(directory / ".execution-runtime.lock", timeout=10):
            return self._run_cycle(
                project_id,
                collect_outputs=collect_outputs,
                reviewed_diagnostic_rules=reviewed_diagnostic_rules,
            )

    def _run_cycle(
        self,
        project_id: str,
        *,
        collect_outputs: bool,
        reviewed_diagnostic_rules: tuple[PreflightDiagnosticRule, ...] | None = None,
    ) -> dict[str, Any] | None:
        state = self.workflow.status(project_id)
        allowed = {WorkflowPhase.READY_TO_SUBMIT, WorkflowPhase.EXECUTING}
        if collect_outputs:
            allowed.add(WorkflowPhase.EXECUTION_COMPLETED)
        if state.phase not in allowed:
            return None
        approval = (
            self.workflow._approval_lineage(project_id).get(ApprovalStage.SUBMISSION)
            if collect_outputs
            else self.workflow.current_approval(project_id, ApprovalStage.SUBMISSION)
        )
        if approval is None:
            raise ApprovalError("exact submission approval is absent or revoked")
        artifact = self.workflow.artifacts.read(
            project_id, ResearchArtifactType.SUBMISSION, approval.artifact_version
        )
        if artifact is None or artifact.content_hash != approval.artifact_hash:
            raise ApprovalError("approved submission manifest is unavailable")
        raw_strategy = artifact.content.get("execution_strategy")
        if raw_strategy is None:
            return None  # Legacy adapters keep their existing entry points.
        context = self.scopes.execution_context(project_id)
        strategy = resolve_execution_strategy(
            context.adapter.profile, ExecutionStrategyRequest.model_validate(raw_strategy)
        )
        raw_attempts, raw_tasks = artifact.content.get("attempts"), artifact.content.get("tasks")
        if (
            not isinstance(raw_attempts, list)
            or not raw_attempts
            or not isinstance(raw_tasks, list)
        ):
            raise ApprovalError("batch manifest requires its actual tasks and prepared attempts")
        attempts = []
        for item in raw_attempts:
            if not isinstance(item, dict):
                raise ApprovalError("invalid prepared attempt reference")
            attempt_id = item.get("attempt_id")
            if not isinstance(attempt_id, str):
                raise ApprovalError("invalid prepared attempt reference")
            attempt = context.ledger.get_attempt(attempt_id)
            if attempt.task_id != item.get("task_id"):
                raise ApprovalError("prepared attempt belongs to another task")
            attempts.append(attempt)
        identifiers = [item.attempt_id for item in attempts]
        task_hashes = {
            item["task_id"]: item.get("execution_input_hash") or item["input_hash"]
            for item in raw_tasks
            if isinstance(item, dict) and isinstance(item.get("task_id"), str)
        }
        if (
            len(set(identifiers)) != len(identifiers)
            or len(task_hashes) != len(raw_tasks)
            or set(task_hashes) != {item.task_id for item in attempts}
        ):
            raise ApprovalError("fixed batch tasks and attempts are inconsistent")
        for attempt in attempts:
            task = context.ledger.get_task(attempt.task_id)
            prepared = context.adapter.prepared(attempt.attempt_id)
            if (
                task.input_hash != task_hashes[task.task_id]
                or prepared.binding.input_hash != task.input_hash
                or prepared.binding.profile_hash != context.adapter.profile.config_hash
                or attempt.retry_index != 0
            ):
                raise ApprovalError("batch input, profile or attempt identity changed")

        def require_approval(_contract: dict[str, Any] | None = None) -> None:
            current = self.workflow.current_approval(project_id, ApprovalStage.SUBMISSION)
            if current is None or current.approval_id != approval.approval_id:
                raise ApprovalError("batch approval changed before submission")
            if _contract is not None and (
                _contract.get("max_running") != strategy.max_running
                or set(_contract["members"]) != set(identifiers)
            ):
                raise ApprovalError("array strategy differs from the approved manifest")

        directory = self.workflow.event_store.layout.project_dir(project_id)
        backend: ExecutionBackend
        controller: SlidingWindowController
        if strategy.mode == "scheduler_array":
            assert strategy.max_running is not None
            backend = DPDispatcherArrayBackend(
                context.adapter,
                tuple(attempts),
                max_running=strategy.max_running,
                ledger=context.ledger,
                strategy_authorizer=require_approval,
            )
        else:
            backend = DPDispatcherExecutionBackend(context.adapter)
        collected_ids: set[str] = set()
        archives: dict[str, ExecutionArtifactManifest] = {}
        environment_finalization: list[dict[str, str]] = []
        collection_kind = ResearchArtifactType.EXECUTION_COLLECTION
        for version in range(1, self.workflow.artifacts.next_version(project_id, collection_kind)):
            receipt = self.workflow.artifacts.read(project_id, collection_kind, version)
            if (
                receipt is not None
                and receipt.content.get("submission_hash") == artifact.content_hash
            ):
                archived = ExecutionArtifactManifest.model_validate(receipt.content["archive"])
                root = Path(archived.server_root)
                if not (root / "archive-completed.json").is_file() or any(
                    not (root / item.relative_path).is_file()
                    or ResultCollector._file_hash(root / item.relative_path) != item.sha256
                    for item in archived.artifacts
                ):
                    raise ApprovalError("collected outputs are missing; inspect affected archive")
                archives[archived.attempt_id] = archived
                if not receipt.content.get("diagnostics_only", False):
                    collected_ids.add(archived.attempt_id)
        if collect_outputs:
            for attempt in attempts:
                if attempt.attempt_id in archives or attempt.normalized_state not in {
                    NormalizedExecutionState.FINISHED,
                    NormalizedExecutionState.FAILED,
                    NormalizedExecutionState.TERMINATED,
                }:
                    continue
                task = context.ledger.get_task(attempt.task_id)
                diagnostics_only = attempt.normalized_state is not NormalizedExecutionState.FINISHED
                if isinstance(backend, DPDispatcherArrayBackend):
                    if diagnostics_only:
                        backend.download_outputs(attempt.attempt_id, diagnostics_only=True)
                    else:
                        backend.download_outputs(attempt.attempt_id)
                else:
                    prepared = context.adapter.prepared(attempt.attempt_id)
                    subset = copy.copy(prepared.submission)
                    subset.belonging_tasks = [prepared.task]
                    subset.backward_common_files = []
                    if diagnostics_only:
                        prepared.machine.context.download(
                            subset, check_exists=True, mark_failure=False
                        )
                    else:
                        prepared.machine.context.download(subset)
                archived = ResultCollector().archive_server(
                    collection_request_for_task(
                        task,
                        attempt_id=attempt.attempt_id,
                        scratch_base=context.adapter.workspace_root,
                        persistent_root=directory / "outputs",
                        diagnostic_files=[
                            item
                            for item in task.backward_files
                            if item not in task.expected_outputs
                        ],
                    ),
                    diagnostics_only=diagnostics_only,
                )
                self.workflow.artifacts.write_next(
                    project_id,
                    collection_kind,
                    {
                        "submission_hash": artifact.content_hash,
                        "archive": archived.model_dump(mode="json"),
                        "diagnostics_only": diagnostics_only,
                        "scheduler_state": attempt.normalized_state.value,
                        "missing_files": sorted(
                            set(task.backward_files)
                            - {item.relative_path for item in archived.artifacts}
                        ),
                    },
                )
                archives[attempt.attempt_id] = archived
                if not diagnostics_only:
                    collected_ids.add(attempt.attempt_id)
            for attempt in attempts:
                archived = archives.get(attempt.attempt_id)
                if (
                    archived is not None
                    and artifact.content.get("campaign_kind") == "md_environment_preflight"
                ):
                    from llm_materials.validation.preflight import PreflightPackage

                    from .environment_preflight import finalize_md_environment_preflight

                    preflight_state = artifact.content.get("environment_preflight")
                    if not isinstance(preflight_state, dict):
                        raise ApprovalError("environment preflight package is missing")
                    preflight_package = PreflightPackage.model_validate(
                        preflight_state.get("package")
                    )
                    required = {
                        "log.lammps",
                        "preflight.dump",
                        "stdout.log",
                        "stderr.log",
                        "runtime-observation.json",
                    }
                    if not required.issubset({item.relative_path for item in archived.artifacts}):
                        environment_finalization.append(
                            {
                                "attempt_id": attempt.attempt_id,
                                "status": "evidence_incomplete",
                            }
                        )
                        continue
                    source = self.workflow.artifacts.read_environment_check_for_declared_source(
                        declared_md_environment_key(
                            context.adapter.profile, preflight_package.resources
                        )
                    )
                    if (
                        reviewed_diagnostic_rules is None
                        and source is not None
                        and any(
                            ref.startswith(f"artifact://{attempt.attempt_id}/")
                            for ref in source[1].evidence_refs
                        )
                    ):
                        environment_finalization.append(
                            {
                                "attempt_id": attempt.attempt_id,
                                "status": source[1].status,
                            }
                        )
                        continue
                    _, receipt = finalize_md_environment_preflight(
                        package=preflight_package,
                        attempt_id=attempt.attempt_id,
                        collected_manifest=archived,
                        artifacts=self.workflow.artifacts,
                        project_id=project_id,
                        execution_profile=context.adapter.profile,
                        scheduler_succeeded=(
                            attempt.normalized_state is NormalizedExecutionState.FINISHED
                        ),
                        reviewed_diagnostic_rules=reviewed_diagnostic_rules or (),
                    )
                    environment_finalization.append(
                        {
                            "attempt_id": attempt.attempt_id,
                            "status": receipt.status,
                        }
                    )
        worker = ExecutionWorker(f"batch-{artifact.content_hash[:16]}", context.ledger, backend)
        options = {
            "lock_path": directory / "execution-cycle.lock",
            "status_path": directory / "execution-status.json",
        }
        if strategy.mode == "scheduler_array":
            controller = FixedArrayController(worker, attempt_ids=identifiers, **options)
        else:
            assert strategy.max_unfinished is not None
            controller = SlidingWindowController(
                worker, max_unfinished=strategy.max_unfinished, **options
            )
        if not collect_outputs:
            require_approval()
        # A failure pauses replenishment; monitoring existing jobs remains useful.
        failed = any(
            item.normalized_state
            in {NormalizedExecutionState.FAILED, NormalizedExecutionState.TERMINATED}
            for item in attempts
        )
        status = controller.run_cycle(
            identifiers,
            reconcile_only=failed or collect_outputs,
            output_complete_ids=collected_ids,
        )
        state = self.workflow.status(project_id)
        if state.phase is WorkflowPhase.READY_TO_SUBMIT and any(
            worker.has_submission_intent(item) for item in identifiers
        ):
            self._event(project_id, EventType.EXECUTION_STARTED)
        if (
            status.active_count == 0
            and status.unsubmitted_count == 0
            and self.workflow.status(project_id).phase is WorkflowPhase.EXECUTING
        ):
            self._event(project_id, EventType.EXECUTION_COMPLETED)
        result = asdict(status)
        if failed:
            result["refill_paused"] = True
        return {
            "phase": self.workflow.status(project_id).phase.value,
            "execution_status": result,
            "execution_strategy": strategy.model_dump(mode="json"),
            "paused": failed or status.needs_attention_count > 0,
            "environment_finalization": environment_finalization,
        }

    def _event(self, project_id: str, kind: EventType) -> None:
        state = self.workflow.status(project_id)
        self.workflow.event_store.append(
            make_event(
                project_id,
                state.revision + 1,
                kind,
                "approved-execution-runtime",
                {},
                previous_hash=state.last_event_hash,
            ),
            expected_revision=state.revision,
        )

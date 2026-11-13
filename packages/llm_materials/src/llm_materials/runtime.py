"""Production composition root for the Codex research workflow."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, cast

from pydantic import Field, JsonValue
from scientific_reasoning.clients.config import (
    OpenAICompatibleSettings,
    ProviderCapabilities,
)
from scientific_reasoning.clients.factory import build_model_router
from scientific_reasoning.models import PermissionLevel
from scientific_reasoning.routing import LLMOutput, OutputValidation, ScientificTask

from llm_materials.campaigns.r2scan.coordinator import (
    STRUCTURE_CAPABILITY_ROUTES,
    R2ScanCampaignCoordinator,
)
from llm_materials.campaigns.r2scan.registry import RemoteFunctionRegistry
from llm_materials.codex_bridge import IntentKind, UserIntent, WorkflowCodexBackend
from llm_materials.config import (
    ComponentBindingError,
    ConfigLoadError,
    LoadedLocalConfig,
    load_local_config,
    validate_llm_matgen_binding,
)
from llm_materials.config.components import assess_llm_matgen_lammps_export
from llm_materials.config.models import (
    LlmMode,
    ResearchCollaborationMode,
    resolve_collaboration_mode,
)
from llm_materials.contracts.common import NonEmptyStr, Sha256Hex, StrictContract
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.execution.strategy import ExecutionStrategyRequest
from llm_materials.matgen.capabilities import describe_capabilities
from llm_materials.matgen.operations import StructureOperationService
from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.codex_policy import CodexModelPolicy
from llm_materials.routing.host_bridge import CoResearchHostBridge
from llm_materials.routing.planning_artifact import CodexArtifactPlanningSteps
from llm_materials.routing.session_identity import CodexSessionIdentityReader
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.validation.preflight import PreflightStatus, ValidationReport
from llm_materials.workflow.artifacts import (
    ResearchArtifact,
    ResearchArtifactStore,
    ResearchArtifactType,
)
from llm_materials.workflow.discussion import (
    DiscussionState,
    DiscussionStore,
    PlannedArtifact,
    ResearchDimension,
    RoutedPlanningSteps,
    assess_discussion,
)
from llm_materials.workflow.elastic_campaign import (
    ElasticBindingSet,
    ElasticCampaignCoordinator,
    ElasticPreparedAttempt,
    ElasticReferenceQualification,
    ElasticReferenceStructure,
)
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.execution_runtime import ApprovedExecutionRuntime
from llm_materials.workflow.orchestration import CapabilityUnavailable
from llm_materials.workflow.research_authorization import (
    ResearchAuthorization,
    ResearchAuthorizationService,
    ResearchExecutionContext,
    SubmissionScopeEvidence,
)
from llm_materials.workflow.research_context import ResearchContext, ResearchContextService
from llm_materials.workflow.service import WorkflowService
from llm_materials.workflow.states import WorkflowPhase
from llm_materials.workflow.web_evidence import WebEvidencePacket, WebEvidenceStore


class RuntimeSettings(StrictContract):
    data_root: Path
    knowledge_roots: tuple[Path, ...] = ()
    model_config_ref: str = "env://LLM_MC_LLM_*"
    execution_profile_ref: str | None = None
    config_path: Path | None = None
    project_root: Path | None = None


class ConfigurationRequired(RuntimeError):
    code = "CONFIGURATION_REQUIRED"


class ElasticPreflightReceipt(StrictContract):
    task_id: NonEmptyStr
    report_id: Sha256Hex
    status: Literal["passed"]
    input_hash: Sha256Hex
    model_hash: Sha256Hex
    profile_hash: Sha256Hex
    evidence_refs: Annotated[tuple[NonEmptyStr, ...], Field(min_length=1)]

    @classmethod
    def from_report(
        cls,
        report: ValidationReport,
        *,
        task_id: str,
        input_hash: str,
        profile_hash: str,
    ) -> ElasticPreflightReceipt:
        if (
            report.status is not PreflightStatus.PASSED
            or not report.permits_production_submission
            or report.failure_codes
        ):
            raise ValueError("only a passed dynamic preflight can authorize production")
        if report.binding.source_input_hash != input_hash:
            raise ValueError("preflight source input does not match production input")
        return cls(
            task_id=task_id,
            report_id=report.report_id,
            status="passed",
            input_hash=input_hash,
            model_hash=report.binding.model_hash,
            profile_hash=profile_hash,
            evidence_refs=report.evidence_refs,
        )


class PlanningSteps(Protocol):
    def generate_design(
        self, state: DiscussionState, permission_level: PermissionLevel
    ) -> PlannedArtifact: ...

    def generate_plan(
        self,
        design: ResearchArtifact,
        *,
        design_approved: bool,
        permission_level: PermissionLevel,
    ) -> PlannedArtifact: ...


PlanningFactory = Callable[[ResearchArtifactStore], PlanningSteps]


@dataclass(frozen=True)
class RuntimeOverrides:
    planning_factory: PlanningFactory | None = None
    phase_operations: Mapping[WorkflowPhase, Callable[[UserIntent], object]] | None = None
    research_execution_context: Callable[[str], ResearchExecutionContext] | None = None


class _JsonValidator:
    def validate(self, task: ScientificTask, output: LLMOutput) -> OutputValidation:
        del task
        try:
            json.loads(output.content)
        except (TypeError, ValueError):
            return OutputValidation(valid=False, failure_codes=("INVALID_JSON",))
        return OutputValidation(valid=True, failure_codes=())


class _RuntimeOperations:
    def __init__(
        self,
        workflow: WorkflowService,
        artifacts: ResearchArtifactStore,
        discussions: DiscussionStore,
        web_evidence: WebEvidenceStore,
        layout: StorageLayout,
        planning_factory: PlanningFactory,
        phase_operations: Mapping[WorkflowPhase, Callable[[UserIntent], object]] | None = None,
        research_execution_context: Callable[[str], ResearchExecutionContext] | None = None,
        research_contexts: ResearchContextService | None = None,
        collaboration_default: ResearchCollaborationMode = ResearchCollaborationMode.COLLABORATIVE,
    ) -> None:
        self.workflow = workflow
        self.artifacts = artifacts
        self.discussions = discussions
        self.web_evidence = web_evidence
        self.layout = layout
        self._planning_factory = planning_factory
        self._planning: PlanningSteps | None = None
        self._phase_operations = dict(phase_operations or {})
        self._research_execution_context = research_execution_context
        self.research_contexts = research_contexts
        self.collaboration_default = collaboration_default

    @property
    def planning(self) -> PlanningSteps:
        if self._planning is None:
            self._planning = self._planning_factory(self.artifacts)
        return self._planning

    def discuss(self, intent: UserIntent) -> object:
        if intent.message is None:
            raise ValueError("discuss intent requires a message")
        self.workflow.status(intent.project_id)
        previous = self.discussions.read(intent.project_id)
        facts = dict(previous.confirmed_facts) if previous is not None else {}
        raw_facts = intent.payload.get("confirmed_facts", {})
        if not isinstance(raw_facts, dict):
            raise ValueError("confirmed_facts must be an object")
        for raw_dimension, raw_value in raw_facts.items():
            dimension = ResearchDimension(str(raw_dimension))
            if not isinstance(raw_value, str) or not raw_value.strip():
                raise ValueError(f"confirmed fact is empty: {dimension.value}")
            facts[dimension] = raw_value.strip()

        candidate = DiscussionState(
            project_id=intent.project_id,
            user_messages=(
                *(previous.user_messages if previous is not None else ()),
                intent.message,
            ),
            confirmed_facts=facts,
            assumptions=_strings(intent.payload.get("assumptions"), previous, "assumptions"),
            open_questions=(),
            evidence_requests=_strings(
                intent.payload.get("evidence_requests"), previous, "evidence_requests"
            ),
            asked_dimensions=previous.asked_dimensions if previous is not None else (),
        )
        assessment = assess_discussion(candidate)
        questions = tuple(item.question for item in assessment.questions)
        asked = candidate.asked_dimensions
        if assessment.questions:
            asked = tuple(dict.fromkeys((*asked, assessment.questions[0].dimension)))
        state = candidate.model_copy(
            update={"open_questions": questions, "asked_dimensions": asked}
        )
        self.discussions.write(state)
        if not assessment.ready_for_design:
            return {
                "phase": self.workflow.status(intent.project_id).phase.value,
                "ready_for_design": False,
                "unresolved_questions": list(questions),
            }

        planned = self.planning.generate_design(state, PermissionLevel.L1)
        self._append_draft(planned, EventType.DESIGN_DRAFTED)
        return self._planned_result(planned, WorkflowPhase.DESIGN_REVIEW)

    def advance(self, intent: UserIntent) -> object:
        state = self.workflow.status(intent.project_id)
        if state.phase is WorkflowPhase.DRAFT:
            discussion = self.discussions.read(intent.project_id)
            if discussion is not None and assess_discussion(discussion).ready_for_design:
                planned = self.planning.generate_design(discussion, PermissionLevel.L1)
                self._append_draft(planned, EventType.DESIGN_DRAFTED)
                return self._planned_result(planned, WorkflowPhase.DESIGN_REVIEW)
        if state.phase is WorkflowPhase.DESIGN_APPROVED:
            approval = self.workflow.current_approval(intent.project_id, stage=ApprovalStage.DESIGN)
            assert approval is not None
            design = self.artifacts.read(
                intent.project_id,
                ResearchArtifactType.DESIGN,
                approval.artifact_version,
            )
            if design is None or design.content_hash != approval.artifact_hash:
                raise RuntimeError("approved design artifact is unavailable")
            planned = self.planning.generate_plan(
                design,
                design_approved=True,
                permission_level=PermissionLevel.L1,
            )
            self._append_draft(planned, EventType.PLAN_DRAFTED)
            return self._planned_result(planned, WorkflowPhase.PLAN_REVIEW)
        operation = self._phase_operations.get(state.phase)
        if operation is not None:
            return operation(intent)
        if state.phase is WorkflowPhase.PREPARING:
            prepared_package_status = self._prepare_execution_package(intent.project_id)
            if prepared_package_status is not None:
                return prepared_package_status
            diffusion_status = self._prepare_diffusion_stage(intent.project_id)
            if diffusion_status is not None:
                return diffusion_status
        if state.phase is WorkflowPhase.READY:
            prepared_package_status = self._prepare_execution_package(intent.project_id)
            if prepared_package_status is not None:
                return prepared_package_status
            diffusion_status = self._prepare_diffusion_stage(intent.project_id)
            if diffusion_status is not None:
                return diffusion_status
            campaign_status = self._r2scan_campaign_status(intent.project_id)
            if campaign_status is not None:
                return campaign_status
            transport_status = self._prepare_transport_stage(intent.project_id)
            if transport_status is not None:
                return transport_status
            elastic_status = self._prepare_elastic_reference_stage(intent.project_id)
            if elastic_status is not None:
                return elastic_status
            raise CapabilityUnavailable(
                "preparation adapter is not connected to the production runtime"
            )
        if state.phase in {
            WorkflowPhase.READY_TO_SUBMIT,
            WorkflowPhase.EXECUTING,
            WorkflowPhase.EXECUTION_COMPLETED,
            WorkflowPhase.ANALYZING,
            WorkflowPhase.REASONING,
            WorkflowPhase.REPORTING,
        }:
            if state.phase is WorkflowPhase.EXECUTION_COMPLETED:
                prepared_package_status = self._prepare_execution_package(intent.project_id)
                if prepared_package_status is not None:
                    return prepared_package_status
                diffusion_status = self._prepare_diffusion_stage(intent.project_id)
                if diffusion_status is not None:
                    return diffusion_status
                transport_status = self._prepare_transport_stage(intent.project_id)
                if transport_status is not None:
                    return transport_status
            execution_status = self._execution_status(intent.project_id)
            if state.phase is not WorkflowPhase.READY_TO_SUBMIT and execution_status is not None:
                return {
                    "phase": state.phase.value,
                    "paused": True,
                    **self._execution_status_payload(execution_status),
                }
            raise CapabilityUnavailable(
                f"runtime adapter is not connected for phase {state.phase.value}"
            )
        return {
            "phase": state.phase.value,
            "paused": True,
            "next_safe_actions": ["resume from authoritative project state"],
        }

    def _prepare_execution_package(self, project_id: str) -> dict[str, object] | None:
        from llm_materials.workflow.prepared_package import freeze_prepared_execution_package

        return freeze_prepared_execution_package(
            self.workflow,
            self.artifacts,
            self.workflow.event_store.layout,
            project_id,
            scopes=ResearchAuthorizationService(self.workflow, self._research_execution_context),
        )

    def _r2scan_campaign_status(self, project_id: str) -> dict[str, object] | None:
        approval = self.workflow.current_approval(project_id, ApprovalStage.DESIGN)
        if approval is None:
            return None
        design = self.artifacts.read(
            project_id,
            ResearchArtifactType.DESIGN,
            approval.artifact_version,
        )
        if design is None or design.content_hash != approval.artifact_hash:
            raise RuntimeError("approved design artifact is unavailable")
        if design.content.get("campaign_kind") != "r2scan_candidate_library":
            return None

        registry = RemoteFunctionRegistry(self.artifacts, project_id=project_id)
        coordinator = R2ScanCampaignCoordinator(
            self.artifacts,
            registry=registry,
            project_id=project_id,
        )
        state = coordinator.inspect()
        next_stage = coordinator.next_gate(state)
        result: dict[str, object] = {
            "phase": WorkflowPhase.READY.value,
            "paused": True,
            "pause_code": "HUMAN_REVIEW_REQUIRED",
            "campaign_kind": "r2scan_candidate_library",
            "campaign_version": state.campaign_version,
            "campaign_stage": state.current_stage.value,
            "next_stage": next_stage.value,
            "registered_functions": list(state.registered_functions),
            "missing_functions": list(state.missing_functions),
            "structure_capability_routes": STRUCTURE_CAPABILITY_ROUTES,
            "next_safe_actions": [
                "review LLM-MatGen structure-generation request manifest",
                "request explicit approval before generating structures",
            ],
        }
        execution_status = self._execution_status(project_id)
        if execution_status is not None:
            result.update(self._execution_status_payload(execution_status))
        return result

    @classmethod
    def _execution_status_payload(cls, execution_status: dict[str, object]) -> dict[str, object]:
        phase = str(execution_status["phase"])
        actions = {
            "executing": ["continue scheduled monitoring"],
            "needs_attention": ["reconcile uncertain scheduler state"],
            "scheduler_complete_with_failures": [
                "review recorded failures and request any retry explicitly"
            ],
            "scheduler_complete_awaiting_output_validation": [
                "collect and validate expected outputs"
            ],
            "output_complete_awaiting_scientific_acceptance": ["perform scientific acceptance"],
            "scientifically_accepted": ["continue the next approved stage"],
        }
        pause_codes = {
            "executing": "EXECUTION_IN_PROGRESS",
            "needs_attention": "EXECUTION_NEEDS_ATTENTION",
            "scheduler_complete_with_failures": "USER_DECISION_REQUIRED",
            "scheduler_complete_awaiting_output_validation": "OUTPUT_VALIDATION_REQUIRED",
            "output_complete_awaiting_scientific_acceptance": "SCIENTIFIC_REVIEW_REQUIRED",
            "scientifically_accepted": "NEXT_STAGE_READY",
        }
        return {
            "execution_status": execution_status,
            **cls._execution_status_dimensions(phase),
            "pause_code": pause_codes[phase],
            "next_safe_actions": actions[phase],
        }

    @staticmethod
    def _execution_status_dimensions(phase: str) -> dict[str, str]:
        scheduler = {
            "executing": "in_progress",
            "needs_attention": "needs_attention",
            "scheduler_complete_with_failures": "failed",
        }.get(phase, "completed")
        output = (
            "complete"
            if phase
            in {
                "output_complete_awaiting_scientific_acceptance",
                "scientifically_accepted",
            }
            else "not_complete"
        )
        scientific = {
            "output_complete_awaiting_scientific_acceptance": "awaiting_review",
            "scientifically_accepted": "accepted",
        }.get(phase, "not_accepted")
        return {
            "scheduler_status": scheduler,
            "output_status": output,
            "scientific_status": scientific,
        }

    def _prepare_diffusion_stage(self, project_id: str) -> dict[str, object] | None:
        from llm_materials.workflow.diffusion_freeze import freeze_prepared_diffusion_stage

        approval = self.workflow.current_approval(project_id, ApprovalStage.DESIGN)
        if approval is None:
            return None
        design = self.artifacts.read(
            project_id, ResearchArtifactType.DESIGN, approval.artifact_version
        )
        if design is None or design.content_hash != approval.artifact_hash:
            raise RuntimeError("approved design artifact is unavailable")
        if design.content.get("campaign_kind") != "atomic_self_diffusion":
            return None
        return freeze_prepared_diffusion_stage(
            self.workflow,
            self.artifacts,
            self.layout,
            project_id,
            scopes=ResearchAuthorizationService(self.workflow, self._research_execution_context),
        )

    def _prepare_transport_stage(self, project_id: str) -> dict[str, object] | None:
        from llm_materials.workflow.transport_steps import freeze_prepared_transport_stage

        approval = self.workflow.current_approval(project_id, ApprovalStage.DESIGN)
        if approval is None:
            return None
        design = self.artifacts.read(
            project_id, ResearchArtifactType.DESIGN, approval.artifact_version
        )
        if design is None or design.content_hash != approval.artifact_hash:
            raise RuntimeError("approved design artifact is unavailable")
        if design.content.get("campaign_kind") != "green_kubo_transport":
            return None
        return freeze_prepared_transport_stage(
            self.workflow, self.artifacts, self.layout, project_id
        )

    def _prepare_elastic_reference_stage(self, project_id: str) -> dict[str, object] | None:
        approval = self.workflow.current_approval(project_id, ApprovalStage.DESIGN)
        if approval is None:
            return None
        design = self.artifacts.read(
            project_id,
            ResearchArtifactType.DESIGN,
            approval.artifact_version,
        )
        if design is None or design.content_hash != approval.artifact_hash:
            raise RuntimeError("approved design artifact is unavailable")
        searchable = " ".join(
            str(design.content.get(key, "")) for key in ("campaign_kind", "objective", "property")
        ).lower()
        if "elastic" not in searchable and "弹性" not in searchable:
            return None

        snapshot_path = self.layout.project_dir(project_id) / "elastic-preparation.json"
        if not snapshot_path.is_file():
            raise CapabilityUnavailable(
                "ELASTIC_PREPARATION_SNAPSHOT_REQUIRED: run the approved MP, static, "
                "and preflight preparation before freezing the reference manifest"
            )
        try:
            raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
            structures = tuple(
                ElasticReferenceStructure.model_validate(item) for item in raw["structures"]
            )
            bindings = ElasticBindingSet.model_validate(raw["bindings"])
            qualification = ElasticReferenceQualification.model_validate(
                raw.get("reference_qualification", {})
            )
            attempts = {
                item.task_id: item
                for item in (
                    ElasticPreparedAttempt.model_validate(value) for value in raw["attempts"]
                )
            }
            receipt_items = tuple(
                ElasticPreflightReceipt.model_validate(value) for value in raw["preflight_receipts"]
            )
            receipts = {item.task_id: item for item in receipt_items}
            if len(receipts) != len(receipt_items) or set(receipts) != set(attempts):
                raise ValueError("preflight receipts do not match prepared tasks")
            for task_id, attempt in attempts.items():
                receipt = receipts[task_id]
                if (
                    receipt.report_id != attempt.preflight_hash
                    or receipt.input_hash != (attempt.execution_input_hash or attempt.input_hash)
                    or receipt.model_hash != bindings.potential_hash
                    or receipt.profile_hash != bindings.profile_hash
                ):
                    raise ValueError("preflight receipt changed after preparation")
        except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError) as exc:
            raise CapabilityUnavailable(
                "ELASTIC_PREPARATION_SNAPSHOT_INVALID_OR_PREFLIGHT_NOT_PASSED"
            ) from exc

        state = self.workflow.status(project_id)
        started = make_event(
            project_id,
            state.revision + 1,
            EventType.PREPARATION_STARTED,
            "elastic-production-adapter",
            {},
            previous_hash=state.last_event_hash,
        )
        self.workflow.event_store.append(started, expected_revision=state.revision)
        coordinator = ElasticCampaignCoordinator(
            self.artifacts,
            project_id=project_id,
            prepare_attempt=lambda task: attempts[task.task_id],
            execution_strategy=(
                ExecutionStrategyRequest.model_validate(raw["execution_strategy"])
                if raw.get("execution_strategy") is not None
                else None
            ),
        )
        try:
            outcome = coordinator.prepare_reference_stage(
                structures, bindings, qualification=qualification
            )
        except KeyError as exc:
            raise CapabilityUnavailable("ELASTIC_PREPARATION_SNAPSHOT_MISSING_ATTEMPT") from exc
        state = self.workflow.status(project_id)
        ready = make_event(
            project_id,
            state.revision + 1,
            EventType.SUBMISSION_PACKAGE_READY,
            "elastic-production-adapter",
            {
                "pending_approval": {
                    "artifact_type": ResearchArtifactType.SUBMISSION.value,
                    "artifact_version": outcome.manifest_version,
                    "artifact_hash": outcome.manifest_hash,
                    "proposed_action": "approve reference-relax submission",
                }
            },
            previous_hash=state.last_event_hash,
        )
        self.workflow.event_store.append(ready, expected_revision=state.revision)
        return {
            "phase": WorkflowPhase.SUBMISSION_REVIEW.value,
            "paused": True,
            "pause_code": "APPROVAL_REQUIRED",
            "campaign_kind": "elastic",
            "stage": outcome.stage.value,
            "manifest_version": outcome.manifest_version,
            "manifest_hash": outcome.manifest_hash,
            "task_ids": list(outcome.task_ids),
            "submitted_count": 0,
        }

    def _execution_status(self, project_id: str) -> dict[str, object] | None:
        path = self.layout.project_dir(project_id) / "execution-status.json"
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("execution status snapshot is unreadable") from exc
        phases = {
            "executing",
            "needs_attention",
            "scheduler_complete_with_failures",
            "scheduler_complete_awaiting_output_validation",
            "output_complete_awaiting_scientific_acceptance",
            "scientifically_accepted",
        }
        if not isinstance(value, dict) or value.get("phase") not in phases:
            raise RuntimeError("execution status snapshot has an invalid phase")
        names = (
            "total_count",
            "active_count",
            "unsubmitted_count",
            "scheduler_success_count",
            "scheduler_failure_count",
            "needs_attention_count",
            "output_complete_count",
            "scientifically_accepted_count",
        )
        if any(
            not isinstance(value.get(name), int) or isinstance(value[name], bool) or value[name] < 0
            for name in names
        ):
            raise RuntimeError("execution status snapshot has invalid counts")
        total = value["total_count"]
        success = value["scheduler_success_count"]
        failures = value["scheduler_failure_count"]
        output = value["output_complete_count"]
        accepted = value["scientifically_accepted_count"]
        active = value["active_count"]
        unsubmitted = value["unsubmitted_count"]
        if (
            total < 1
            or success + failures > total
            or not 0 <= accepted <= output <= total
            or active + unsubmitted + success + failures > total
        ):
            raise RuntimeError("execution status snapshot counts are inconsistent")
        phase = value["phase"]
        if (
            (
                phase == "scientifically_accepted"
                and (success != total or output != total or accepted != total)
            )
            or (
                phase == "output_complete_awaiting_scientific_acceptance"
                and (success != total or output != total or accepted == total)
            )
            or (
                phase == "scheduler_complete_awaiting_output_validation"
                and (success != total or output == total)
            )
        ):
            raise RuntimeError("execution status snapshot phase contradicts counts")
        return {str(key): item for key, item in value.items()}

    def resume(self, intent: UserIntent) -> object:
        state = self.workflow.status(intent.project_id)
        discussion = self.discussions.read(intent.project_id)
        research_artifact = (
            self.research_contexts.read(intent.project_id)
            if self.research_contexts is not None
            else None
        )
        research_content = (
            ResearchContext.model_validate(research_artifact.content)
            if research_artifact is not None
            else None
        )
        mode = resolve_collaboration_mode(
            self.collaboration_default,
            research_content.collaboration_mode if research_content is not None else None,
        )
        return {
            "project_id": state.project_id,
            "revision": state.revision,
            "phase": state.phase.value,
            "unresolved_questions": (
                list(discussion.open_questions) if discussion is not None else []
            ),
            "research_context": (
                {
                    "version": research_artifact.version,
                    "artifact_ref": (
                        f"artifact://{intent.project_id}/research_context/"
                        f"v{research_artifact.version:04d}#{research_artifact.content_hash}"
                    ),
                    "context": research_content.model_dump(mode="json"),
                }
                if research_artifact is not None and research_content is not None
                else None
            ),
            "effective_collaboration_mode": mode.value,
        }

    def update_research_context(self, intent: UserIntent) -> object:
        if self.research_contexts is None:
            raise RuntimeError("RESEARCH_CONTEXT_UNAVAILABLE")
        raw_context = intent.payload.get("context")
        expected_version = intent.payload.get("expected_version")
        if (
            not isinstance(expected_version, int)
            or isinstance(expected_version, bool)
            or expected_version < 0
        ):
            raise ValueError("expected_version must be a nonnegative integer")
        context = ResearchContext.model_validate(raw_context)
        result = self.research_contexts.update(
            intent.project_id, context, expected_version=expected_version
        )
        artifact = result.artifact
        return {
            "version": artifact.version,
            "content_hash": artifact.content_hash,
            "artifact_ref": (
                f"artifact://{intent.project_id}/research_context/"
                f"v{artifact.version:04d}#{artifact.content_hash}"
            ),
            "mirror_status": result.mirror_status,
            "effective_collaboration_mode": resolve_collaboration_mode(
                self.collaboration_default, context.collaboration_mode
            ).value,
        }

    def add_web_evidence(self, intent: UserIntent) -> object:
        self.workflow.status(intent.project_id)
        packet = WebEvidencePacket.model_validate(intent.payload)
        stored = self.web_evidence.add(intent.project_id, packet)
        return {
            "evidence_id": stored.packet.evidence_id,
            "version": stored.version,
            "content_hash": stored.packet.content_hash,
        }

    def _append_draft(self, planned: PlannedArtifact, event_type: EventType) -> None:
        state = self.workflow.status(planned.artifact.project_id)
        event = make_event(
            state.project_id,
            state.revision + 1,
            event_type,
            "model:planning",
            {
                "artifact_type": planned.artifact.artifact_type.value,
                "artifact_version": planned.artifact.version,
                "artifact_hash": planned.artifact.content_hash,
            },
            previous_hash=state.last_event_hash,
        )
        self.workflow.event_store.append(event, expected_revision=state.revision)

    @staticmethod
    def _planned_result(planned: PlannedArtifact, phase: WorkflowPhase) -> dict[str, object]:
        return {
            "phase": phase.value,
            "artifact_version": planned.artifact.version,
            "artifact_hash": planned.artifact.content_hash,
            "model_sources": [item.model_dump(mode="json") for item in planned.model_sources],
            "evidence_refs": list(planned.evidence_refs),
        }


def build_runtime(
    settings: RuntimeSettings,
    *,
    overrides: RuntimeOverrides | None = None,
    environ: Mapping[str, str] | None = None,
) -> WorkflowCodexBackend:
    loaded = _load_runtime_config(settings, environ)
    component_identity: dict[str, JsonValue] | None = None
    component_binding = None
    codex_policy: CodexModelPolicy | None = None
    if loaded is not None:
        try:
            binding = validate_llm_matgen_binding(
                loaded.config,
                project_root=settings.project_root,
            )
        except ComponentBindingError:
            raise
        component_identity = binding.public_identity().model_dump(mode="json")
        component_binding = binding
        if loaded.config.llm.mode is LlmMode.CODEX:
            codex_policy = CodexModelPolicy(loaded.config.llm.codex)
    layout = StorageLayout(settings.data_root)
    artifacts = ResearchArtifactStore(layout)
    research_contexts = ResearchContextService(layout, artifacts)
    workflow = WorkflowService(EventStore(layout), artifacts=artifacts)
    selected = overrides or RuntimeOverrides()
    sessions = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "sessions"
    co_host = CoResearchHostBridge(
        layout.root / "projects", identity_reader=CodexSessionIdentityReader(sessions)
    )
    codex_planning = CodexArtifactPlanningSteps(artifacts, co_host)

    def default_planning(store: ResearchArtifactStore) -> PlanningSteps:
        if loaded is not None and loaded.config.llm.mode is LlmMode.CODEX:
            return codex_planning
        model_settings = (
            _openai_settings(loaded)
            if loaded is not None
            else OpenAICompatibleSettings.from_env(environ)
        )
        router = build_model_router(model_settings, _JsonValidator())
        return RoutedPlanningSteps(router, store)

    operations = _RuntimeOperations(
        workflow,
        artifacts,
        DiscussionStore(layout),
        WebEvidenceStore(layout),
        layout,
        selected.planning_factory or default_planning,
        selected.phase_operations,
        selected.research_execution_context,
        research_contexts,
        (
            loaded.config.research.collaboration_mode
            if loaded is not None
            else ResearchCollaborationMode.COLLABORATIVE
        ),
    )
    research_authorizations = ResearchAuthorizationService(
        workflow, selected.research_execution_context
    )
    execution_runtime = ApprovedExecutionRuntime(workflow, research_authorizations)

    def collect_execution_outputs(intent: UserIntent) -> object:
        result = execution_runtime.run_cycle(intent.project_id, collect_outputs=True)
        if result is None:
            raise CapabilityUnavailable("no configured approved execution batch to collect")
        return {**result, **operations._execution_status_payload(result["execution_status"])}

    def prepare_research_authorization(intent: UserIntent) -> object:
        scope = ResearchAuthorization.model_validate(intent.payload.get("scope"))
        if scope.project_id != intent.project_id:
            raise ValueError("research authorization project mismatch")
        return research_authorizations.prepare(scope)

    def decide_research_authorization(intent: UserIntent) -> object:
        version = intent.payload.get("artifact_version")
        digest = intent.payload.get("artifact_hash")
        if (
            not isinstance(version, int)
            or isinstance(version, bool)
            or not isinstance(digest, str)
            or intent.actor is None
        ):
            raise ValueError("research authorization requires version, hash and explicit actor")
        return research_authorizations.decide(
            intent.project_id,
            version,
            digest,
            intent.actor,
            revoke=intent.kind is IntentKind.REVOKE_RESEARCH_AUTHORIZATION,
        )

    def bind_submission_scope(intent: UserIntent) -> object:
        return research_authorizations.bind_submission(
            intent.project_id, SubmissionScopeEvidence.model_validate(intent.payload)
        )

    def record_stage_completion(intent: UserIntent) -> object:
        manifest_hash = intent.payload.get("manifest_hash")
        check_id = intent.payload.get("check_id")
        outputs = intent.payload.get("outputs")
        if (
            not isinstance(manifest_hash, str)
            or not isinstance(check_id, str)
            or not isinstance(outputs, dict)
            or any(not isinstance(value, str) for value in outputs.values())
        ):
            raise ValueError("completion requires manifest_hash, output hashes and check_id")
        return research_authorizations.record_completion(
            intent.project_id, manifest_hash, outputs, check_id
        )

    structure_service = (
        StructureOperationService(
            layout,
            workflow,
            artifacts,
            component_identity or {},
            external_binding=component_binding,
            mp_api_key=(
                loaded.config.external_services.materials_project.api_key.get_secret_value()
                if loaded is not None
                and loaded.config.external_services.materials_project.api_key is not None
                else None
            ),
        )
        if component_binding is not None
        else None
    )

    def structure_capabilities(intent: UserIntent) -> object:
        if component_binding is None:
            raise CapabilityUnavailable("LLM-MatGen component is not configured")
        generator = intent.payload.get("generator")
        if generator is not None and not isinstance(generator, str):
            raise ValueError("generator must be a string")
        return describe_capabilities(component_binding, generator=generator)

    def prepare_structures(intent: UserIntent) -> object:
        if structure_service is None:
            raise CapabilityUnavailable("LLM-MatGen component is not configured")
        raw = intent.payload.get("structure_operation")
        if not isinstance(raw, dict):
            raise ValueError("prepare_structures requires structure_operation object")
        return structure_service.prepare(intent.project_id, raw)

    def execute_structures(intent: UserIntent) -> object:
        if structure_service is None:
            raise CapabilityUnavailable("LLM-MatGen component is not configured")
        version = intent.payload.get("manifest_version")
        digest = intent.payload.get("manifest_hash")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError("manifest_version must be a positive integer")
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError("manifest_hash must be a SHA-256 digest")
        return structure_service.execute(intent.project_id, version, digest)

    def approve_with_structures(intent: UserIntent) -> object:
        approval = intent.approval
        assert approval is not None
        if approval.stage is ApprovalStage.ACTION:
            if structure_service is None:
                raise CapabilityUnavailable("LLM-MatGen component is not configured")
            return structure_service.approve_action(
                intent.project_id,
                approval.artifact_version,
                approval.artifact_hash,
                approval.actor,
            )
        return WorkflowCodexBackend(workflow).execute(intent)

    def status_with_structures(intent: UserIntent) -> object:
        base = WorkflowCodexBackend(
            workflow,
            capability_assessor=(
                None
                if component_binding is None
                else lambda required: assess_llm_matgen_lammps_export(
                    component_binding, required_features=required
                )
            ),
        ).execute(intent)
        if structure_service is None:
            return base
        project_payload = base if isinstance(base, dict) else {"project": base}
        return {**project_payload, **structure_service.status(intent.project_id)}

    def resume_with_structures(intent: UserIntent) -> object:
        base = operations.resume(intent)
        research = co_host.summaries(intent.project_id)
        if structure_service is None:
            return {"workflow": base, "co_research": research} if research else base
        return {
            "workflow": base,
            "co_research": research,
            **structure_service.status(intent.project_id),
        }

    def advance_with_structures(intent: UserIntent) -> object:
        if workflow.status(intent.project_id).phase is WorkflowPhase.SUBMISSION_REVIEW:
            try:
                derived = research_authorizations.authorize_pending(intent.project_id)
            except (RuntimeError, ValueError) as exc:
                return {
                    "phase": WorkflowPhase.SUBMISSION_REVIEW.value,
                    "paused": True,
                    "pause_code": "RESEARCH_AUTHORIZATION_BLOCKED",
                    "reason": str(exc),
                    "next_safe_actions": ["resolve the reported scope or evidence mismatch"],
                }
            if derived is not None:
                return {
                    "phase": WorkflowPhase.READY_TO_SUBMIT.value,
                    "paused": False,
                    "submission_approval": derived,
                    "next_safe_actions": ["execute the exact approved manifest"],
                }
        if workflow.status(intent.project_id).phase not in (selected.phase_operations or {}):
            execution_result = execution_runtime.run_cycle(intent.project_id)
            if execution_result is not None:
                return {
                    **execution_result,
                    **operations._execution_status_payload(execution_result["execution_status"]),
                }
        if (
            structure_service is not None
            and workflow.status(intent.project_id).phase is WorkflowPhase.READY
        ):
            pending = structure_service.status(intent.project_id)["structure_operations"]
            for item in pending:
                if item["state"] == "prepared":
                    result = structure_service.execute(
                        intent.project_id,
                        int(item["manifest_version"]),
                        str(item["manifest_hash"]),
                    )
                    return {"phase": "ready", "structure_operation": result}
        return operations.advance(intent)

    return WorkflowCodexBackend(
        workflow,
        operations={
            **_co_research_operations(co_host, codex_planning, workflow, research_contexts),
            IntentKind.DISCUSS: operations.discuss,
            IntentKind.RUN_UNTIL_PAUSE: advance_with_structures,
            IntentKind.RESUME: resume_with_structures,
            IntentKind.UPDATE_RESEARCH_CONTEXT: operations.update_research_context,
            IntentKind.ADD_WEB_EVIDENCE: operations.add_web_evidence,
            IntentKind.MATGEN_CAPABILITIES: structure_capabilities,
            IntentKind.PREPARE_STRUCTURES: prepare_structures,
            IntentKind.EXECUTE_STRUCTURES: execute_structures,
            IntentKind.STATUS: status_with_structures,
            IntentKind.APPROVE: approve_with_structures,
            IntentKind.PREPARE_RESEARCH_AUTHORIZATION: prepare_research_authorization,
            IntentKind.APPROVE_RESEARCH_AUTHORIZATION: decide_research_authorization,
            IntentKind.REVOKE_RESEARCH_AUTHORIZATION: decide_research_authorization,
            IntentKind.BIND_SUBMISSION_SCOPE: bind_submission_scope,
            IntentKind.RECORD_STAGE_COMPLETION: record_stage_completion,
            IntentKind.COLLECT_EXECUTION_OUTPUTS: collect_execution_outputs,
        },
        runtime_context={
            "config_hash": loaded.canonical_hash if loaded is not None else "legacy-env",
            "llm_mode": (
                loaded.config.llm.mode.value if loaded is not None else "openai_compatible"
            ),
            "knowledge_roots_configured": (len(settings.knowledge_roots) if loaded is None else 3),
            "llm_matgen": component_identity,
        },
        routing_policy=codex_policy,
        capability_assessor=(
            None
            if component_binding is None
            else lambda required: assess_llm_matgen_lammps_export(
                component_binding, required_features=required
            )
        ),
    )


def _co_research_operations(
    host: CoResearchHostBridge,
    planning: CodexArtifactPlanningSteps,
    workflow: WorkflowService,
    contexts: ResearchContextService,
) -> dict[IntentKind, Callable[[UserIntent], object]]:
    """Thin intent adapters; host actions themselves are performed by Codex, not Python."""

    def dispatch_intent(intent: UserIntent) -> object:
        workflow.status(
            intent.project_id
        )  # Existing project required; no implicit research creation.
        p, project = cast(dict[str, Any], dict(intent.payload)), intent.project_id
        kind = intent.kind
        if kind is IntentKind.BIND_CO_RESEARCH_POLICY:
            return host.bind_policy(
                project,
                CoResearchPolicy.model_validate(p["policy"]),
                actor=intent.actor or "",
                approved_hash=p["approved_hash"],
            )
        if kind is IntentKind.PREPARE_CO_RESEARCH:
            return host.prepare(project, **p)
        if kind is IntentKind.CLAIM_CO_RESEARCH_DISPATCH:
            return host.claim(project, **p)
        if kind is IntentKind.RECORD_HOST_DISPATCH:
            host.attach(project, **p)
            return {"attached": True}
        if kind is IntentKind.RECORD_HOST_RESULT:
            return host.complete(project, **p)
        if kind is IntentKind.RESUME_CO_RESEARCH:
            return host.resume(project, **p)
        if kind is IntentKind.FOLLOWUP_CO_RESEARCH:
            return host.followup(project, **p)
        if kind is IntentKind.REPLACE_CO_RESEARCH:
            return host.replace(project, **p)
        if kind is IntentKind.EXTEND_CO_RESEARCH_BUDGET:
            return host.extend_budget(project, actor=intent.actor or "", **p)
        if kind is IntentKind.SUBMIT_CODEX_PLANNING:
            return planning.publish(project, **p)
        result = host.synthesize(project, **p)
        previous = contexts.read(project)
        if previous is not None:
            context = ResearchContext.model_validate(previous.content)
            marker = f"routing/discussions/{p['discussion']}.json"
            if marker not in context.progress_markdown:
                context = context.model_copy(
                    update={
                        "progress_markdown": context.progress_markdown
                        + f"\n\n共研结论：{result['decision']}。依据：{result['rationale']}。"
                        + f"记录：{marker}"
                    }
                )
                contexts.update(project, context, expected_version=previous.version)
        return {
            **result,
            "main_report_action": "integrate scientific findings into existing main report",
        }

    def execute(intent: UserIntent) -> object:
        try:
            return dispatch_intent(intent)
        except (KeyError, TypeError) as exc:
            raise ValueError(
                "invalid co-research request fields or missing referenced record"
            ) from exc

    return {
        kind: execute
        for kind in (
            IntentKind.BIND_CO_RESEARCH_POLICY,
            IntentKind.PREPARE_CO_RESEARCH,
            IntentKind.CLAIM_CO_RESEARCH_DISPATCH,
            IntentKind.RECORD_HOST_DISPATCH,
            IntentKind.RECORD_HOST_RESULT,
            IntentKind.FOLLOWUP_CO_RESEARCH,
            IntentKind.REPLACE_CO_RESEARCH,
            IntentKind.EXTEND_CO_RESEARCH_BUDGET,
            IntentKind.RESUME_CO_RESEARCH,
            IntentKind.RECORD_CO_RESEARCH_SYNTHESIS,
            IntentKind.SUBMIT_CODEX_PLANNING,
        )
    }


def _load_runtime_config(
    settings: RuntimeSettings,
    environ: Mapping[str, str] | None,
) -> LoadedLocalConfig | None:
    if settings.config_path is None and settings.project_root is None:
        return None
    project_root = settings.project_root or Path.cwd()
    try:
        return load_local_config(
            settings.config_path,
            project_root=project_root,
            environ=environ,
        )
    except ConfigLoadError as exc:
        raise ConfigurationRequired(
            "CONFIGURATION_REQUIRED: initialize the private local configuration"
        ) from exc


def _openai_settings(loaded: LoadedLocalConfig) -> OpenAICompatibleSettings:
    service = loaded.config.llm.openai_compatible
    assert service.base_url is not None
    assert service.api_key is not None
    assert service.low_cost_model is not None
    assert service.strong_model is not None
    assert service.reviewer_model is not None
    return OpenAICompatibleSettings(
        base_url=service.base_url.rstrip("/"),
        api_key=service.api_key,
        low_cost_model=service.low_cost_model,
        strong_model=service.strong_model,
        reviewer_model=service.reviewer_model,
        timeout_seconds=120,
        max_retries=2,
        capabilities=ProviderCapabilities(),
    )


def _strings(
    value: object,
    previous: DiscussionState | None,
    field: str,
) -> tuple[str, ...]:
    if value is None:
        return tuple(getattr(previous, field)) if previous is not None else ()
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise ValueError(f"{field} must be a list of non-empty strings")
    return tuple(item.strip() for item in value)

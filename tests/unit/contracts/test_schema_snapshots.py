import json
from pathlib import Path
from typing import Any

import pytest
from llm_materials.analysis.diffusion_arrhenius import ArrheniusPoint, ArrheniusResult
from llm_materials.analysis.diffusion_models import (
    DiffusionAnalysisParameters,
    DiffusionEstimate,
    DiffusionResult,
    MSDSeries,
    TrajectoryContract,
)
from llm_materials.analysis.diffusion_planning import DiffusionPlanAssessment, DiffusionSamplingPlan
from llm_materials.analysis.diffusion_replicas import DiffusionReplicaPoint, DiffusionReplicaSummary
from llm_materials.analysis.models import (
    AnalysisRecord,
    AnalysisRequest,
    QualityGateResult,
    ScientificClaim,
    UnitSystem,
)
from llm_materials.analysis.transport_models import TransportSeriesContract
from llm_materials.contracts.decision import DecisionRecord
from llm_materials.contracts.execution import ApprovalRecord
from llm_materials.contracts.model import ModelUsageContract
from llm_materials.contracts.research import ResearchContract, ResourceBudget
from llm_materials.execution.collection import (
    CollectionRequest,
    ExecutionArtifactManifest,
    LocalSyncReceipt,
)
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionProfile,
    ExecutionTask,
    ResourceRequest,
)
from llm_materials.matgen.models import (
    ArtifactManifest,
    ArtifactRef,
    CheckReport,
    MatGenCapabilities,
    RevisionArtifact,
    RevisionImportRequest,
    StructureArtifact,
    StructureRequest,
    TrajectoryReviewRequest,
)
from llm_materials.matgen.surface_gate import (
    CaseQuery,
    CaseRecord,
    HistoryDecision,
    SurfaceCandidate,
    SurfaceSelection,
)
from llm_materials.recipes.base import (
    DiffusionRecipeCard,
    ElasticRecipeCard,
    RecipeCard,
    ThermalConductivityRecipeCard,
)
from llm_materials.recipes.diffusion import (
    CellHistorySample,
    DiffusionInputBundle,
    DiffusionParameters,
    DiffusionTaskInput,
    EquilibratedCellReceipt,
    FixedCellEquilibrationReceipt,
    ProductionQualification,
    ProductionQualityMetric,
    ReplicaInitialState,
)
from llm_materials.recipes.elastic import ElasticInputBundle, ElasticParameters
from llm_materials.recipes.transport import TransportStageReceipt
from llm_materials.reporting.models import ReportClaim, ReportManifest
from llm_materials.schema_export import SCHEMAS, export_schemas
from llm_materials.validation.capabilities import LammpsRuntimeProfile
from llm_materials.validation.preflight import (
    PreflightBinding,
    PreflightRequest,
    ValidationReport,
)
from llm_materials.validation.static import StaticValidationReport, StaticValidationRequest
from llm_materials.workflow.diffusion_campaign import (
    DiffusionCampaignBindings,
    DiffusionCampaignState,
    DiffusionPreparationOutcome,
    DiffusionStageManifest,
)
from llm_materials.workflow.diffusion_counts import DiffusionWorkloadCounts
from llm_materials.workflow.events import WorkflowEvent
from llm_materials.workflow.next_action import NextActionProposal, ProposalResult
from llm_materials.workflow.resume import AuthoritativeSessionData, SessionResumeSummary
from llm_materials.workflow.research_context import ResearchContext, ResearchContextUpdate
from pydantic import BaseModel

ROOT = Path(__file__).parents[3]


@pytest.mark.parametrize(
    ("name", "model"),
    [
        ("analysis/analysis-record", AnalysisRecord),
        ("analysis/analysis-request", AnalysisRequest),
        ("analysis/diffusion-analysis-parameters", DiffusionAnalysisParameters),
        ("analysis/diffusion-estimate", DiffusionEstimate),
        ("analysis/diffusion-result", DiffusionResult),
        ("analysis/diffusion-msd-series", MSDSeries),
        ("analysis/diffusion-trajectory-contract", TrajectoryContract),
        ("analysis/diffusion-arrhenius-point", ArrheniusPoint),
        ("analysis/diffusion-arrhenius-result", ArrheniusResult),
        ("analysis/diffusion-replica-point", DiffusionReplicaPoint),
        ("analysis/diffusion-replica-summary", DiffusionReplicaSummary),
        ("analysis/diffusion-sampling-plan", DiffusionSamplingPlan),
        ("analysis/diffusion-plan-assessment", DiffusionPlanAssessment),
        ("analysis/transport-series-contract", TransportSeriesContract),
        ("recipes/transport-stage-receipt", TransportStageReceipt),
        ("analysis/quality-gate-result", QualityGateResult),
        ("analysis/scientific-claim", ScientificClaim),
        ("analysis/unit-system", UnitSystem),
        ("approval-record", ApprovalRecord),
        ("artifact-manifest", ArtifactManifest),
        ("artifact-ref", ArtifactRef),
        ("check-report", CheckReport),
        ("collection-request", CollectionRequest),
        ("case-query", CaseQuery),
        ("case-record", CaseRecord),
        ("decision-record", DecisionRecord),
        ("execution-attempt", ExecutionAttempt),
        ("execution-artifact-manifest", ExecutionArtifactManifest),
        ("execution-profile", ExecutionProfile),
        ("execution-task", ExecutionTask),
        ("research-contract", ResearchContract),
        ("model-usage-contract", ModelUsageContract),
        ("matgen-capabilities", MatGenCapabilities),
        ("local-sync-receipt", LocalSyncReceipt),
        ("resource-budget", ResourceBudget),
        ("resource-request", ResourceRequest),
        ("revision-artifact", RevisionArtifact),
        ("revision-import-request", RevisionImportRequest),
        ("structure-request", StructureRequest),
        ("structure-artifact", StructureArtifact),
        ("trajectory-review-request", TrajectoryReviewRequest),
        ("surface-candidate", SurfaceCandidate),
        ("surface-selection", SurfaceSelection),
        ("history-decision", HistoryDecision),
        ("workflow-event", WorkflowEvent),
        ("workflow/diffusion-campaign-bindings", DiffusionCampaignBindings),
        ("workflow/diffusion-campaign-state", DiffusionCampaignState),
        ("workflow/diffusion-preparation-outcome", DiffusionPreparationOutcome),
        ("workflow/diffusion-stage-manifest", DiffusionStageManifest),
        ("workflow/diffusion-workload-counts", DiffusionWorkloadCounts),
        ("next-action-proposal", NextActionProposal),
        ("next-action-result", ProposalResult),
        ("workflow/authoritative-session-data", AuthoritativeSessionData),
        ("workflow/session-resume-summary", SessionResumeSummary),
        ("workflow/research-context", ResearchContext),
        ("workflow/research-context-update", ResearchContextUpdate),
        ("reporting/report-claim", ReportClaim),
        ("reporting/report-manifest", ReportManifest),
        ("validation/static-validation-request", StaticValidationRequest),
        ("validation/static-validation-report", StaticValidationReport),
        ("validation/lammps-runtime-profile", LammpsRuntimeProfile),
        ("validation/preflight-binding", PreflightBinding),
        ("validation/preflight-request", PreflightRequest),
        ("validation/validation-report", ValidationReport),
        ("recipes/recipe-card", RecipeCard),
        ("recipes/elastic-recipe-card", ElasticRecipeCard),
        ("recipes/elastic-parameters", ElasticParameters),
        ("recipes/elastic-input-bundle", ElasticInputBundle),
        ("recipes/diffusion-recipe-card", DiffusionRecipeCard),
        ("recipes/diffusion-parameters", DiffusionParameters),
        ("recipes/diffusion-task-input", DiffusionTaskInput),
        ("recipes/diffusion-input-bundle", DiffusionInputBundle),
        ("recipes/replica-initial-state", ReplicaInitialState),
        ("recipes/cell-history-sample", CellHistorySample),
        ("recipes/equilibrated-cell-receipt", EquilibratedCellReceipt),
        ("recipes/fixed-cell-equilibration-receipt", FixedCellEquilibrationReceipt),
        ("recipes/production-quality-metric", ProductionQualityMetric),
        ("recipes/production-qualification", ProductionQualification),
        ("recipes/thermal-conductivity-recipe-card", ThermalConductivityRecipeCard),
    ],
)
def test_json_schema_snapshot(name: str, model: type[BaseModel]) -> None:
    snapshot_path = ROOT / "schemas" / f"{name}.schema.json"
    snapshot: dict[str, Any] = json.loads(snapshot_path.read_text(encoding="utf-8"))

    assert snapshot == model.model_json_schema()


def test_schema_export_creates_nested_recipe_directory(tmp_path: Path) -> None:
    written = export_schemas(tmp_path)

    recipe_schema = tmp_path / "recipes" / "recipe-card.schema.json"
    assert recipe_schema in written
    assert recipe_schema.is_file()


@pytest.mark.parametrize(
    "name", [name for name in SCHEMAS if name.startswith("workflow/diffusion-")]
)
def test_diffusion_runtime_schema_registry(name: str) -> None:
    path = ROOT / "schemas" / f"{name}.schema.json"
    assert json.loads(path.read_text(encoding="utf-8")) == SCHEMAS[name].model_json_schema()

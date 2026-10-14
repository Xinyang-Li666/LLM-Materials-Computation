from __future__ import annotations

import json
from collections import deque
from pathlib import Path

import pytest
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore
from llm_materials.workflow.discussion import (
    DiscussionState,
    ResearchDimension,
    RoutedPlanningSteps,
    UserInputRequired,
)
from scientific_reasoning.models import PermissionLevel
from scientific_reasoning.routing import (
    LLMOutput,
    ModelInvocation,
    ModelProfile,
    ModelRouter,
    ModelTier,
    OutputValidation,
    RoleConfig,
)


class RecordingClient:
    def __init__(self, outputs: list[dict[str, object]]) -> None:
        self.outputs = deque(outputs)
        self.invocations: list[ModelInvocation] = []

    def complete(self, invocation: ModelInvocation) -> LLMOutput:
        self.invocations.append(invocation)
        return LLMOutput(
            content=json.dumps(self.outputs.popleft()),
            model_version=invocation.model_id,
            input_tokens=10,
            output_tokens=10,
        )


class JsonValidator:
    def validate(self, task, output):  # type: ignore[no-untyped-def]
        try:
            json.loads(output.content)
        except ValueError:
            return OutputValidation(valid=False, failure_codes=("INVALID_JSON",))
        return OutputValidation(valid=True, failure_codes=())


def complete_discussion() -> DiscussionState:
    return DiscussionState(
        project_id="project-1",
        user_messages=("研究 HfCN 弹性常数",),
        confirmed_facts={
            dimension: f"confirmed {dimension.value}"
            for dimension in ResearchDimension
        },
        assumptions=(),
        open_questions=(),
        evidence_requests=(),
        asked_dimensions=tuple(ResearchDimension),
    )


def design_payload() -> dict[str, object]:
    return {
        "objective": "Compute HfCN elastic constants",
        "system": "HfCN bulk",
        "property": "elastic constants",
        "method": "DP-driven LAMMPS finite strain",
        "boundaries": ["user DP model boundary"],
        "resources": ["Slurm via DPDispatcher"],
        "stop_conditions": ["validated tensor and report"],
        "evidence_refs": ["knowledge://method/elastic"],
    }


def plan_payload() -> dict[str, object]:
    return {
        "steps": ["model", "render", "validate", "prepare", "analyze"],
        "approval_gates": ["start", "submission"],
        "evidence_refs": ["knowledge://method/elastic"],
    }


def test_status_uses_low_cost_while_design_and_plan_use_strong_model(tmp_path: Path) -> None:
    client = RecordingClient(
        [
            {"summary": "waiting for discussion"},
            design_payload(),
            plan_payload(),
        ]
    )
    router = ModelRouter(
        (
            ModelProfile(model_id="economy", tier=ModelTier.LOW_COST, available=True),
            ModelProfile(model_id="strong", tier=ModelTier.STRONG, available=True),
        ),
        RoleConfig(
            role="planning",
            low_cost_model="economy",
            strong_model="strong",
            reviewer_model="strong",
        ),
        client,
        JsonValidator(),
    )
    steps = RoutedPlanningSteps(
        router,
        ResearchArtifactStore(StorageLayout(tmp_path)),
    )

    steps.explain_status("project-1", "What is next?", PermissionLevel.L0)
    design = steps.generate_design(complete_discussion(), PermissionLevel.L1)
    plan = steps.generate_plan(
        design.artifact,
        design_approved=True,
        permission_level=PermissionLevel.L1,
    )

    assert [item.model_id for item in client.invocations] == ["economy", "strong", "strong"]
    assert design.artifact.path.is_file() and plan.artifact.path.is_file()
    assert design.model_sources[0].model_id == "strong"
    assert design.evidence_refs == ("knowledge://method/elastic",)


def test_missing_parameters_ask_one_question_without_generating_design(tmp_path: Path) -> None:
    client = RecordingClient([design_payload()])
    router = ModelRouter(
        (ModelProfile(model_id="strong", tier=ModelTier.STRONG, available=True),),
        RoleConfig(
            role="planning",
            low_cost_model="strong",
            strong_model="strong",
            reviewer_model="strong",
        ),
        client,
        JsonValidator(),
    )
    steps = RoutedPlanningSteps(router, ResearchArtifactStore(StorageLayout(tmp_path)))
    incomplete = complete_discussion().model_copy(
        update={"confirmed_facts": {ResearchDimension.TARGET: "elastic"}, "asked_dimensions": ()}
    )

    with pytest.raises(UserInputRequired) as caught:
        steps.generate_design(incomplete, PermissionLevel.L1)

    assert len(caught.value.questions) == 1
    assert client.invocations == []


def test_plan_cannot_be_generated_before_design_approval(tmp_path: Path) -> None:
    client = RecordingClient([design_payload(), plan_payload()])
    router = ModelRouter(
        (ModelProfile(model_id="strong", tier=ModelTier.STRONG, available=True),),
        RoleConfig(
            role="planning",
            low_cost_model="strong",
            strong_model="strong",
            reviewer_model="strong",
        ),
        client,
        JsonValidator(),
    )
    steps = RoutedPlanningSteps(router, ResearchArtifactStore(StorageLayout(tmp_path)))
    design = steps.generate_design(complete_discussion(), PermissionLevel.L1)

    with pytest.raises(UserInputRequired, match="approval"):
        steps.generate_plan(
            design.artifact,
            design_approved=False,
            permission_level=PermissionLevel.L1,
        )
    assert len(client.invocations) == 1

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.config.bootstrap import initialize_local_workspace
from llm_materials.routing.codex_policy import ScientificRole
from llm_materials.runtime import (
    ConfigurationRequired,
    RuntimeOverrides,
    RuntimeSettings,
    build_runtime,
)
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.discussion import PlannedArtifact
from llm_materials.workflow.views import ModelSourceSummary
from scientific_reasoning.models import PermissionLevel


class FakePlanning:
    def __init__(self, artifacts: ResearchArtifactStore) -> None:
        self.artifacts = artifacts

    def generate_design(self, state, permission_level: PermissionLevel):  # type: ignore[no-untyped-def]
        assert permission_level is PermissionLevel.L1
        artifact = self.artifacts.write(
            state.project_id,
            ResearchArtifactType.DESIGN,
            self.artifacts.next_version(state.project_id, ResearchArtifactType.DESIGN),
            {
                "objective": "elastic constants",
                "system": "HfC",
                "property": "elastic constants",
                "method": "DP-LAMMPS",
                "boundaries": ["declared potential domain"],
                "resources": ["local test"],
                "stop_conditions": ["reviewed report"],
                "evidence_refs": ["knowledge://method/elastic"],
            },
        )
        return planned(artifact)

    def generate_plan(
        self,
        design,
        *,
        design_approved: bool,
        permission_level: PermissionLevel,
    ):  # type: ignore[no-untyped-def]
        assert design_approved and permission_level is PermissionLevel.L1
        artifact = self.artifacts.write(
            design.project_id,
            ResearchArtifactType.PLAN,
            self.artifacts.next_version(design.project_id, ResearchArtifactType.PLAN),
            {
                "steps": ["prepare", "review"],
                "approval_gates": ["start", "submission"],
                "evidence_refs": ["knowledge://method/elastic"],
            },
        )
        return planned(artifact)


def planned(artifact):  # type: ignore[no-untyped-def]
    return PlannedArtifact(
        artifact=artifact,
        model_sources=(
            ModelSourceSummary(
                model_id="fixture-model",
                role="planning",
                route_reason="TEST_OVERRIDE",
            ),
        ),
        evidence_refs=("knowledge://method/elastic",),
    )


def request(index: int, kind: IntentKind, project: str, **values: object) -> CodexRequest:
    return CodexRequest(
        request_id=f"request-{index}",
        intent=UserIntent(kind=kind, project_id=project, **values),
    )


def complete_facts() -> dict[str, str]:
    return {
        "target": "determine elastic constants",
        "system": "HfC bulk",
        "property": "elastic constants",
        "method": "DP-LAMMPS finite strain",
        "boundaries": "declared potential domain",
        "resources": "local fixture",
        "stop_conditions": "reviewed report",
    }


def runtime(tmp_path: Path):  # type: ignore[no-untyped-def]
    factory: Callable[[ResearchArtifactStore], FakePlanning] = FakePlanning
    return build_runtime(
        RuntimeSettings(data_root=tmp_path),
        overrides=RuntimeOverrides(planning_factory=factory),
    )


def configured_project(tmp_path: Path, *, mode: str = "codex") -> Path:
    project = tmp_path / "configured"
    result = initialize_local_workspace(project)
    external = tmp_path / "LLM-MatGen"
    (external / "llm_matgen").mkdir(parents=True)
    (external / "llm_matgen" / "__init__.py").write_text("", encoding="utf-8")
    (external / "pyproject.toml").write_text(
        '[project]\nname="llm-matgen"\nversion="0.2.0"\n', encoding="utf-8"
    )
    payload = json.loads(result.config_path.read_text(encoding="utf-8"))
    payload["components"]["llm_matgen"]["mode"] = "external"
    payload["components"]["llm_matgen"]["root"] = str(external)
    payload["llm"]["mode"] = mode
    if mode == "openai_compatible":
        payload["llm"]["openai_compatible"] = {
            "enabled": True,
            "base_url": "https://models.example/v1",
            "api_key": "test-only-key",
            "low_cost_model": "small",
            "strong_model": "strong",
            "reviewer_model": "reviewer",
        }
    result.config_path.write_text(json.dumps(payload), encoding="utf-8")
    return project


def test_runtime_uses_immutable_local_config_snapshot(tmp_path: Path) -> None:
    project = configured_project(tmp_path)
    first = build_runtime(RuntimeSettings(data_root=tmp_path / "run-1", project_root=project))
    first_hash = first.runtime_context["config_hash"]
    config_path = project / ".local" / "config.json"
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    payload["ssh"]["host"] = "changed.example"
    config_path.write_text(json.dumps(payload), encoding="utf-8")

    second = build_runtime(RuntimeSettings(data_root=tmp_path / "run-2", project_root=project))

    assert first.runtime_context["config_hash"] == first_hash
    assert second.runtime_context["config_hash"] != first_hash
    assert first.runtime_context["llm_mode"] == "codex"
    assert "root" not in first.runtime_context["llm_matgen"]


def test_codex_mode_requires_no_model_api_key(tmp_path: Path) -> None:
    project = configured_project(tmp_path)

    backend = build_runtime(
        RuntimeSettings(data_root=tmp_path / "run", project_root=project),
        environ={},
    )

    assert backend.runtime_context["llm_mode"] == "codex"
    assert backend.routing_policy is not None
    assert (
        backend.routing_policy.resolve(ScientificRole.CRITICAL_ANALYSIS).desired_model
        == "gpt-6-astra"
    )
    assert backend.routing_policy.resolve(ScientificRole.CRITICAL_ANALYSIS).actual_model is None


@pytest.mark.parametrize("mode", ["autonomous", "collaborative", "co_research"])
def test_native_codex_planning_returns_persistent_host_handoff(tmp_path: Path, mode: str) -> None:
    from llm_materials.routing.co_research_policy import CoResearchPolicy

    project_root = configured_project(tmp_path)
    config_path = project_root / ".local/config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["research"]["collaboration_mode"] = mode
    config_path.write_text(json.dumps(config), encoding="utf-8")
    bridge = CodexBridge(
        build_runtime(
            RuntimeSettings(data_root=tmp_path / "run", project_root=project_root), environ={}
        )
    )
    project = "native-codex"
    assert bridge.handle(request(1, IntentKind.CREATE, project, actor="user")).ok
    policy = CoResearchPolicy()
    assert bridge.handle(
        request(
            2,
            IntentKind.BIND_CO_RESEARCH_POLICY,
            project,
            actor="user",
            payload={
                "policy": policy.model_dump(mode="json"),
                "approved_hash": policy.content_hash,
            },
        )
    ).ok
    first = bridge.handle(
        request(
            3,
            IntentKind.DISCUSS,
            project,
            message="align",
            payload={"confirmed_facts": complete_facts()},
        )
    )
    assert first.ok, first
    assert first.result is not None
    handoff = first.result["host_handoff"]
    assert len(handoff["dispatches"]) == 2
    assert all(entry["status"] == "prepared" for entry in handoff["dispatches"])
    resumed = bridge.handle(request(4, IntentKind.RESUME, project))
    assert resumed.ok and resumed.result is not None
    assert resumed.result["co_research"][0]["discussion_id"] == handoff["discussion_id"]
    assert resumed.result["co_research"][0]["synthesis"] is None
    continued = bridge.handle(request(5, IntentKind.RUN_UNTIL_PAUSE, project))
    assert continued.ok and continued.result is not None
    assert continued.result["host_handoff"]["discussion_id"] == handoff["discussion_id"]
    assert len(continued.result["host_handoff"]["dispatches"]) == 2


def test_status_can_request_only_current_task_capabilities(tmp_path: Path) -> None:
    project = configured_project(tmp_path)
    bridge = CodexBridge(
        build_runtime(RuntimeSettings(data_root=tmp_path / "run", project_root=project))
    )
    assert bridge.handle(request(1, IntentKind.CREATE, "capability-case", actor="user")).ok

    response = bridge.handle(
        request(
            2,
            IntentKind.STATUS,
            "capability-case",
            payload={"required_capabilities": ["explicit_full_type_map"]},
        )
    )

    assert response.ok and response.result is not None
    assert len(response.result["capabilities"]) == 1
    assert response.result["capabilities"][0]["capability"] == "explicit_full_type_map"
    assert response.result["capabilities"][0]["status"] == "unavailable"
    assert str(project) not in response.model_dump_json()


def test_openai_compatible_config_is_accepted_without_environment(
    tmp_path: Path,
) -> None:
    project = configured_project(tmp_path, mode="openai_compatible")

    backend = build_runtime(
        RuntimeSettings(data_root=tmp_path / "run", project_root=project),
        environ={},
    )

    assert backend.runtime_context["llm_mode"] == "openai_compatible"


def test_configured_runtime_requires_local_configuration(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationRequired, match="CONFIGURATION_REQUIRED"):
        build_runtime(
            RuntimeSettings(
                data_root=tmp_path / "run",
                project_root=tmp_path / "missing-project",
            )
        )


def test_runtime_connects_discussion_design_approval_and_plan(tmp_path: Path) -> None:
    bridge = CodexBridge(runtime(tmp_path))
    project = "runtime-project"
    assert bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher")).ok

    design = bridge.handle(
        request(
            2,
            IntentKind.DISCUSS,
            project,
            message="Study HfC elastic constants.",
            payload={"confirmed_facts": complete_facts()},
        )
    )
    assert design.ok and design.result is not None
    assert design.result["phase"] == "design_review"
    assert design.result["model_sources"][0]["model_id"] == "fixture-model"

    approved = bridge.handle(
        request(
            3,
            IntentKind.APPROVE,
            project,
            approval={
                "stage": "design",
                "artifact_version": design.result["artifact_version"],
                "artifact_hash": design.result["artifact_hash"],
                "actor": "researcher",
            },
        )
    )
    assert approved.ok
    plan = bridge.handle(request(4, IntentKind.RUN_UNTIL_PAUSE, project))
    assert plan.ok and plan.result is not None
    assert plan.result["phase"] == "plan_review"
    assert plan.result["evidence_refs"] == ["knowledge://method/elastic"]


def test_incomplete_discussion_persists_one_next_question(tmp_path: Path) -> None:
    bridge = CodexBridge(runtime(tmp_path))
    project = "incomplete"
    bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher"))

    first = bridge.handle(
        request(
            2,
            IntentKind.DISCUSS,
            project,
            message="Study HfC.",
            payload={"confirmed_facts": {"target": "study HfC"}},
        )
    )
    resumed = bridge.handle(request(3, IntentKind.RESUME, project))

    assert first.ok and first.result is not None
    assert first.result["ready_for_design"] is False
    assert len(first.result["unresolved_questions"]) == 1
    assert resumed.ok and resumed.result is not None
    assert resumed.result["unresolved_questions"] == first.result["unresolved_questions"]


def test_missing_model_configuration_is_reported_only_when_planning_is_needed(
    tmp_path: Path,
) -> None:
    bridge = CodexBridge(build_runtime(RuntimeSettings(data_root=tmp_path), environ={}))
    project = "no-model"
    assert bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher")).ok
    result = bridge.handle(
        request(
            2,
            IntentKind.DISCUSS,
            project,
            message="Complete research contract.",
            payload={"confirmed_facts": complete_facts()},
        )
    )

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "LLM_CONFIGURATION_ERROR"
    assert "LLM_MC_LLM_BASE_URL" in result.error.message
    assert "api_key" not in result.error.message.casefold()


def test_ready_project_reports_missing_preparation_adapter(tmp_path: Path) -> None:
    bridge = CodexBridge(runtime(tmp_path))
    project = "no-preparation"
    bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher"))
    design = bridge.handle(
        request(
            2,
            IntentKind.DISCUSS,
            project,
            message="Complete research contract.",
            payload={"confirmed_facts": complete_facts()},
        )
    )
    assert design.result is not None
    bridge.handle(
        request(
            3,
            IntentKind.APPROVE,
            project,
            approval={
                "stage": "design",
                "artifact_version": design.result["artifact_version"],
                "artifact_hash": design.result["artifact_hash"],
                "actor": "researcher",
            },
        )
    )
    plan = bridge.handle(request(4, IntentKind.RUN_UNTIL_PAUSE, project))
    assert plan.result is not None
    bridge.handle(
        request(
            5,
            IntentKind.APPROVE,
            project,
            approval={
                "stage": "plan",
                "artifact_version": plan.result["artifact_version"],
                "artifact_hash": plan.result["artifact_hash"],
                "actor": "researcher",
            },
        )
    )
    bridge.handle(
        request(
            6,
            IntentKind.APPROVE,
            project,
            approval={
                "stage": "start",
                "artifact_version": plan.result["artifact_version"],
                "artifact_hash": plan.result["artifact_hash"],
                "actor": "researcher",
            },
        )
    )

    result = bridge.handle(request(7, IntentKind.RUN_UNTIL_PAUSE, project))
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "CAPABILITY_UNAVAILABLE"
    assert "preparation" in result.error.message


def test_runtime_stores_versioned_web_evidence(tmp_path: Path) -> None:
    bridge = CodexBridge(runtime(tmp_path))
    project = "web-evidence"
    bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher"))
    excerpt = "The manual documents the elastic-constant workflow."
    payload = {
        "evidence_id": "lammps-elastic-manual",
        "origin": "web_retrieval",
        "url": "https://docs.lammps.org/Howto_elastic.html",
        "title": "LAMMPS elastic constants",
        "accessed_at": datetime(2026, 9, 18, tzinfo=UTC).isoformat(),
        "summary": "Official workflow overview.",
        "minimal_excerpt": excerpt,
        "content_hash": sha256(excerpt.encode()).hexdigest(),
        "grade": "A",
        "retrieval_purpose": "support method design",
    }

    first = bridge.handle(request(2, IntentKind.ADD_WEB_EVIDENCE, project, payload=payload))
    repeated = bridge.handle(request(3, IntentKind.ADD_WEB_EVIDENCE, project, payload=payload))

    assert first.ok and repeated.ok
    assert first.result == repeated.result
    assert first.result is not None and first.result["version"] == 1

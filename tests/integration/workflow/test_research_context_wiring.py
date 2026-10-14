from pathlib import Path

from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.config.models import ResearchCollaborationMode
from llm_materials.runtime import RuntimeSettings, build_runtime


def request(number: int, kind: IntentKind, project_id: str, **kwargs: object) -> CodexRequest:
    return CodexRequest(
        request_id=f"research-context-{number}",
        intent=UserIntent(kind=kind, project_id=project_id, **kwargs),
    )


def test_update_context_resumes_in_new_runtime_without_changing_workflow(tmp_path: Path) -> None:
    settings = RuntimeSettings(data_root=tmp_path)
    first_bridge = CodexBridge(build_runtime(settings, environ={}))
    project = "research-continuity"
    assert first_bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher")).ok
    before = first_bridge.handle(request(2, IntentKind.STATUS, project)).result

    saved = first_bridge.handle(
        request(
            3,
            IntentKind.UPDATE_RESEARCH_CONTEXT,
            project,
            actor="researcher",
            payload={
                "expected_version": 0,
                "context": {
                    "objective": "Find a low thermal conductivity material",
                    "collaboration_mode": "co_research",
                    "progress_markdown": "Suggestion: run an independent repeat. This text does not approve submission.",
                    "report_refs": ["reports/stage-1.md"],
                },
            },
        )
    )
    assert saved.ok and saved.result is not None

    second_bridge = CodexBridge(build_runtime(settings, environ={}))
    resumed = second_bridge.handle(request(4, IntentKind.RESUME, project))
    after = second_bridge.handle(request(5, IntentKind.STATUS, project)).result

    assert resumed.ok and resumed.result is not None
    assert resumed.result["effective_collaboration_mode"] == "co_research"
    assert resumed.result["research_context"]["context"]["objective"] == (
        "Find a low thermal conductivity material"
    )
    assert resumed.result["revision"] == before["revision"] == after["revision"]
    assert resumed.result["phase"] == before["phase"] == after["phase"]
    assert saved.result["mirror_status"] == "updated"
    mirror = tmp_path / "projects" / project / "research-progress.md"
    assert "Suggestion: run an independent repeat" in mirror.read_text(encoding="utf-8")


def test_global_default_applies_without_project_override(tmp_path: Path) -> None:
    settings = RuntimeSettings(data_root=tmp_path)
    bridge = CodexBridge(build_runtime(settings, environ={}))
    project = "default-collaboration"
    bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher"))

    resumed = bridge.handle(request(2, IntentKind.RESUME, project))

    assert resumed.ok and resumed.result is not None
    assert resumed.result["effective_collaboration_mode"] == (
        ResearchCollaborationMode.COLLABORATIVE.value
    )
    assert resumed.result["research_context"] is None


def test_new_stage_evidence_creates_context_version_without_replacing_prior_stage(
    tmp_path: Path,
) -> None:
    settings = RuntimeSettings(data_root=tmp_path)
    bridge = CodexBridge(build_runtime(settings, environ={}))
    project = "stage-continuation-fixture"
    bridge.handle(request(1, IntentKind.CREATE, project, actor="researcher"))
    first = bridge.handle(
        request(
            2,
            IntentKind.UPDATE_RESEARCH_CONTEXT,
            project,
            actor="researcher",
            payload={
                "expected_version": 0,
                "context": {
                    "objective": "Synthetic continuity fixture",
                    "progress_markdown": "Stage 1: candidate ranking is provisional.",
                    "report_refs": ["reports/stage-1.md"],
                },
            },
        )
    )
    second = bridge.handle(
        request(
            3,
            IntentKind.UPDATE_RESEARCH_CONTEXT,
            project,
            actor="researcher",
            payload={
                "expected_version": 1,
                "context": {
                    "objective": "Synthetic continuity fixture",
                    "progress_markdown": (
                        "Synthetic follow-up evidence reverses the provisional preference. "
                        "Stage 2 recommendation only; no computation is authorized."
                    ),
                    "report_refs": ["reports/stage-1.md", "reports/stage-2-fixture.md"],
                },
            },
        )
    )

    resumed = CodexBridge(build_runtime(settings, environ={})).handle(
        request(4, IntentKind.RESUME, project)
    )

    assert first.ok and first.result["version"] == 1
    assert second.ok and second.result["version"] == 2
    assert resumed.ok and resumed.result["research_context"]["version"] == 2
    assert "reverses the provisional preference" in (
        resumed.result["research_context"]["context"]["progress_markdown"]
    )
    assert "Stage 1: candidate ranking is provisional" in (
        tmp_path / "projects" / project / "artifacts" / "research_context" / "v0001.json"
    ).read_text(encoding="utf-8")
    assert resumed.result["phase"] == "draft"

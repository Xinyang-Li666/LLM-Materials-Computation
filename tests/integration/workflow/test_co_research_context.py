"""Simulated discussion integration, with real existing context/artifact services."""

import pytest
from llm_materials.codex_bridge import IntentKind, UserIntent
from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.host_bridge import CoResearchHostBridge
from llm_materials.routing.planning_artifact import CodexArtifactPlanningSteps
from llm_materials.runtime import _co_research_operations
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore
from llm_materials.workflow.research_context import ResearchContext, ResearchContextService
from llm_materials.workflow.service import WorkflowService


@pytest.mark.parametrize("mode", ["autonomous", "collaborative", "co_research"])
def test_synthesis_updates_context_without_changing_workflow_or_report(tmp_path, mode):
    layout = StorageLayout(tmp_path)
    artifacts = ResearchArtifactStore(layout)
    workflow = WorkflowService(EventStore(layout), artifacts=artifacts)
    workflow.create_project("p", "user")
    contexts = ResearchContextService(layout, artifacts)
    contexts.update(
        "p",
        ResearchContext(
            objective="find useful materials",
            collaboration_mode=mode,
            progress_markdown="original findings",
            report_refs=("reports/main.md",),
        ),
        expected_version=0,
    )
    before = workflow.status("p").model_dump()
    metadata = {}
    host = CoResearchHostBridge(
        tmp_path / "projects", identity_reader=metadata.__getitem__, simulation=True
    )
    policy = CoResearchPolicy()
    host.bind_policy("p", policy, actor="user", approved_hash=policy.content_hash)
    packet = host.prepare(
        "p",
        question="decide next direction",
        trigger="next_direction",
        evidence={"known": "a" * 64},
        choices=[("gpt-6.1-sol", "medium"), ("gpt-6-astra", "low")],
    )
    for i, entry in enumerate(packet["dispatches"]):
        args = ("p", packet["discussion_id"], entry["dispatch_id"])
        host.claim(*args)
        host.attach(*args, agent_id=str(i))
        metadata[str(i)] = dict(
            agent_id=str(i),
            invocation_id=str(i),
            simulated=True,
            actual_model=entry["request"]["model"],
            actual_effort=entry["request"]["reasoning_effort"],
        )
        host.complete(*args, output={"proposal": f"route {i}"}, source_ref=str(i))
    operations = _co_research_operations(
        host, CodexArtifactPlanningSteps(artifacts, host), workflow, contexts
    )
    intent = UserIntent(
        kind=IntentKind.RECORD_CO_RESEARCH_SYNTHESIS,
        project_id="p",
        payload={
            "discussion": packet["discussion_id"],
            "decision": "reuse existing discriminating data",
            "rationale": "distinguishes both routes without new simulation",
            "disagreements": ["rank differs"],
            "unresolved": ["mechanism remains open"],
        },
    )
    operations[intent.kind](intent)
    after = contexts.read("p")
    assert after is not None and after.version == 2
    saved = ResearchContext.model_validate(after.content)
    assert saved.collaboration_mode.value == mode
    assert saved.report_refs == ("reports/main.md",)
    assert packet["discussion_id"] in saved.progress_markdown
    assert workflow.status("p").model_dump() == before
    operations[intent.kind](intent)
    assert contexts.read("p").version == 2

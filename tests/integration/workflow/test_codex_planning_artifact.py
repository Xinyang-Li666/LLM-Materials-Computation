"""Local fixture identities only; no actual Codex model is invoked by these tests."""

import json

import pytest
from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.host_bridge import CoResearchHostBridge
from llm_materials.routing.planning_artifact import CodexArtifactPlanningSteps, HostPlanningRequired
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.discussion import DiscussionState
from scientific_reasoning.models import PermissionLevel


def test_planning_handoff_publication_and_resume(tmp_path):
    metadata = {}
    host = CoResearchHostBridge(tmp_path / "projects", identity_reader=metadata.__getitem__)
    policy = CoResearchPolicy()
    host.bind_policy("p", policy, actor="test-user", approved_hash=policy.content_hash)
    artifacts = ResearchArtifactStore(StorageLayout(tmp_path))
    steps = CodexArtifactPlanningSteps(artifacts, host)
    state = DiscussionState(
        project_id="p",
        user_messages=("test",),
        confirmed_facts={"target": "x"},
        assumptions=(),
        open_questions=(),
        evidence_requests=(),
        asked_dimensions=(),
    )
    with pytest.raises(HostPlanningRequired) as error:
        steps.generate_design(state, PermissionLevel.L1)
    handoff = error.value.handoff
    assert artifacts.read("p", ResearchArtifactType.DESIGN, 1) is None
    draft = dict(
        objective="x",
        system="y",
        property="z",
        method="existing",
        boundaries=["test"],
        resources=["test"],
        stop_conditions=["done"],
        evidence_refs=["e"],
    )
    with pytest.raises(ValueError, match="verified production"):
        steps.publish("p", planning_key=handoff["planning_key"], draft=draft)
    for index, entry in enumerate(handoff["dispatches"]):
        dispatch, discussion = entry["dispatch_id"], handoff["discussion_id"]
        host.claim("p", discussion, dispatch)
        host.attach("p", discussion, dispatch, agent_id=str(index))
        metadata[str(index)] = dict(
            agent_id=str(index),
            invocation_id=f"fixture-turn-{index}",
            actual_model=entry["request"]["model"],
            actual_effort=entry["request"]["reasoning_effort"],
        )
        host.complete(
            "p", discussion, dispatch, output={"proposal": "fixture"}, source_ref=str(index)
        )
    host.synthesize(
        "p",
        handoff["discussion_id"],
        decision="x",
        rationale="fixture decision",
        disagreements=["kept disagreement"],
        unresolved=[],
    )
    first = steps.publish("p", planning_key=handoff["planning_key"], draft=draft)
    assert steps.publish("p", planning_key=handoff["planning_key"], draft=draft) == first
    result = steps.generate_design(state, PermissionLevel.L1)
    assert result.artifact.content_hash == first["hash"]
    assert len(result.model_sources) == 2
    assert {source.actual_model for source in result.model_sources} == {
        "gpt-6.1-sol",
        "gpt-6-astra",
    }
    assert all(source.invocation_id.startswith("fixture-turn-") for source in result.model_sources)
    assert not list((tmp_path / "projects/p/artifacts").glob("**/*approval*"))
    assert (
        json.loads(
            (
                tmp_path / "projects/p/routing/discussions" / (handoff["discussion_id"] + ".json")
            ).read_text()
        )["synthesis"]["compute_authorized"]
        is False
    )


def test_simulated_discussion_cannot_publish_production_plan(tmp_path):
    host = CoResearchHostBridge(tmp_path / "projects", simulation=True)
    policy = CoResearchPolicy()
    host.bind_policy("p", policy, actor="user", approved_hash=policy.content_hash)
    steps = CodexArtifactPlanningSteps(ResearchArtifactStore(StorageLayout(tmp_path)), host)
    state = DiscussionState(
        project_id="p",
        user_messages=("x",),
        confirmed_facts={},
        assumptions=(),
        open_questions=(),
        evidence_requests=(),
        asked_dimensions=(),
    )
    with pytest.raises(HostPlanningRequired) as exc:
        steps.generate_design(state, PermissionLevel.L1)
    assert exc.value.handoff["simulated"] is True

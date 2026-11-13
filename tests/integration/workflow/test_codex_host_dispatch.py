"""Simulated host receipts only: these tests do not call real models."""

import pytest
from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.host_bridge import CoResearchHostBridge


def bridge(tmp_path, reader=None):
    service = CoResearchHostBridge(tmp_path, identity_reader=reader, simulation=True)
    policy = CoResearchPolicy()
    service.bind_policy("project", policy, actor="researcher", approved_hash=policy.content_hash)
    return service


def prepare(service):
    return service.prepare(
        "project",
        question="选择下一步最有价值的研究路线",
        trigger="research_plan",
        evidence={"sample": "a" * 64},
        choices=[("gpt-6.1-sol", "medium"), ("gpt-6-astra", "low")],
    )


def test_unknown_response_cannot_spawn_twice(tmp_path):
    service = bridge(tmp_path)
    packet = prepare(service)
    dispatch = packet["dispatches"][0]["dispatch_id"]
    service.claim("project", packet["discussion_id"], dispatch)
    resumed = prepare(service)
    assert resumed["discussion_id"] == packet["discussion_id"]
    assert resumed["dispatches"][0]["status"] == "response_unknown"
    with pytest.raises(ValueError, match="reconcile"):
        service.claim("project", packet["discussion_id"], dispatch)


def test_two_simulated_resolved_models_and_synthesis(tmp_path):
    metadata = {}
    service = bridge(tmp_path, metadata.__getitem__)
    packet = prepare(service)
    for index, entry in enumerate(packet["dispatches"]):
        dispatch = entry["dispatch_id"]
        request = entry["request"]
        service.claim("project", packet["discussion_id"], dispatch)
        service.attach("project", packet["discussion_id"], dispatch, agent_id=f"agent{index}")
        metadata[str(index)] = dict(
            agent_id=f"agent{index}",
            invocation_id=f"turn{index}",
            actual_model=request["model"],
            actual_effort=request["reasoning_effort"],
            simulated=True,
        )
        result = service.complete(
            "project",
            packet["discussion_id"],
            dispatch,
            output={"proposal": "路线" + str(index), "supporting_evidence": ["sample"]},
            source_ref=str(index),
        )
        assert result["status"] == "verified_simulated"
    synthesis = service.synthesize(
        "project",
        packet["discussion_id"],
        decision="先做区分性分析",
        rationale="两条路线依据不同",
        disagreements=["候选不同"],
        unresolved=["缺少新数据"],
    )
    assert synthesis["different_models"] is True
    assert synthesis["production_verified"] is False


def test_self_report_is_not_identity(tmp_path):
    service = bridge(tmp_path)
    packet = prepare(service)
    entry = packet["dispatches"][0]
    dispatch = entry["dispatch_id"]
    service.claim("project", packet["discussion_id"], dispatch)
    service.attach("project", packet["discussion_id"], dispatch, agent_id="agent")
    with pytest.raises(ValueError):
        service.complete(
            "project",
            packet["discussion_id"],
            dispatch,
            output={"actual_model": "gpt-6.1-sol", "proposal": "x"},
            source_ref="self",
        )
    result = service.complete(
        "project", packet["discussion_id"], dispatch, output={"proposal": "x"}, source_ref="self"
    )
    assert result["status"] == "returned_unverified"
    with pytest.raises(ValueError, match="two verified"):
        service.synthesize(
            "project",
            packet["discussion_id"],
            decision="x",
            rationale="x",
            disagreements=[],
            unresolved=[],
        )

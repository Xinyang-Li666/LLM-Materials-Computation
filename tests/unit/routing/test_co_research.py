import pytest
from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.host_bridge import CoResearchHostBridge
from llm_materials.routing.session_identity import CodexSessionIdentityReader


def test_host_session_metadata_not_assistant_text(tmp_path):
    import json

    path = tmp_path / "host.jsonl"
    events = [
        dict(type="session_meta", payload={"id": "agent"}),
        dict(type="response_item", payload={"actual_model": "fake"}),
        dict(
            type="turn_context",
            payload={"turn_id": "turn", "model": "gpt-6-astra", "effort": "low"},
        ),
    ]
    path.write_text("\n".join(json.dumps(x) for x in events), encoding="utf-8")
    reader = CodexSessionIdentityReader(tmp_path)
    assert reader("host.jsonl")["actual_model"] == "gpt-6-astra"
    with pytest.raises(ValueError):
        reader("../elsewhere.jsonl")


def test_budget_and_returned_identity_mismatch(tmp_path):
    metadata = {}
    service = CoResearchHostBridge(tmp_path, identity_reader=metadata.__getitem__, simulation=True)
    policy = CoResearchPolicy()
    service.bind_policy("p", policy, actor="user", approved_hash=policy.content_hash)
    packet = service.prepare(
        "p",
        question="x",
        trigger="next_direction",
        evidence={"a": "a" * 64},
        choices=[("gpt-6.1-sol", "medium"), ("gpt-6-astra", "low")],
    )
    discussion = packet["discussion_id"]
    for i, item in enumerate(packet["dispatches"]):
        service.claim("p", discussion, item["dispatch_id"])
        service.attach("p", discussion, item["dispatch_id"], agent_id=str(i))
        metadata[str(i)] = dict(
            agent_id=str(i),
            invocation_id=str(i),
            simulated=True,
            actual_model=item["request"]["model"],
            actual_effort=item["request"]["reasoning_effort"],
        )
        service.complete(
            "p", discussion, item["dispatch_id"], output={"proposal": "x"}, source_ref=str(i)
        )
    for i in range(2):
        entry = service.followup("p", discussion, slot="0", prompt="回应具体反证")
        service.claim("p", discussion, entry["dispatch_id"])
        service.attach("p", discussion, entry["dispatch_id"], agent_id="0")
        metadata["follow"] = dict(
            agent_id="0",
            invocation_id=f"follow{i}",
            simulated=True,
            actual_model="gpt-6.1-sol",
            actual_effort="medium",
        )
        service.complete(
            "p", discussion, entry["dispatch_id"], output={"proposal": "y"}, source_ref="follow"
        )
    with pytest.raises(ValueError, match="budget"):
        service.followup("p", discussion, slot="1", prompt="more")
    assert len(service.resume("p", discussion)["dispatches"]) == 4

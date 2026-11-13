import json

import pytest
from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.host_bridge import CoResearchHostBridge
from llm_materials.workflow.approval import content_hash


def test_project_policy_does_not_follow_default_updates(tmp_path):
    host = CoResearchHostBridge(tmp_path)
    first = CoResearchPolicy()
    host.bind_policy("old", first, actor="user", approved_hash=first.content_hash)
    second = first.model_copy(update={"policy_version": 2})
    host.bind_policy("new", second, actor="user", approved_hash=second.content_hash)
    assert host._policy("old").policy_version == 1
    with pytest.raises(ValueError, match="migration"):
        host.bind_policy("old", second, actor="user", approved_hash=second.content_hash)
    before = (tmp_path / "old/routing/policy-binding.json").read_bytes()
    host.bind_policy("old", first, actor="user", approved_hash=first.content_hash)
    assert (tmp_path / "old/routing/policy-binding.json").read_bytes() == before


def test_budget_extension_is_exact_and_not_compute_authorization(tmp_path):
    host = CoResearchHostBridge(tmp_path)
    policy = CoResearchPolicy()
    host.bind_policy("p", policy, actor="user", approved_hash=policy.content_hash)
    packet = host.prepare(
        "p",
        question="x",
        trigger="next_direction",
        evidence={"e": "a" * 64},
        choices=[("gpt-6.1-sol", "medium"), ("gpt-6-astra", "low")],
    )
    proposal = dict(
        project_id="p",
        discussion_id=packet["discussion_id"],
        evidence_hash=packet["evidence_hash"],
        policy_hash=policy.content_hash,
        max_calls=6,
        authorization_ref="user-discussion-budget",
    )
    with pytest.raises(ValueError):
        host.extend_budget(
            "p",
            packet["discussion_id"],
            max_calls=6,
            actor="user",
            approved_hash="bad",
            authorization_ref="user-discussion-budget",
        )
    host.extend_budget(
        "p",
        packet["discussion_id"],
        max_calls=6,
        actor="user",
        approved_hash=content_hash(proposal),
        authorization_ref="user-discussion-budget",
    )
    resumed = host.resume("p", packet["discussion_id"])
    assert resumed["max_calls"] == 6 and resumed["synthesis"] is None
    assert (
        json.loads((tmp_path / "p/routing/policy-binding.json").read_text())["hash"]
        == policy.content_hash
    )

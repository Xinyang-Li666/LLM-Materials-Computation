import pytest
from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.host_bridge import CoResearchHostBridge


def prepared(tmp_path, *, simulation=True):
    metadata = {}
    host = CoResearchHostBridge(
        tmp_path, identity_reader=metadata.__getitem__, simulation=simulation
    )
    policy = CoResearchPolicy()
    host.bind_policy("p", policy, actor="user", approved_hash=policy.content_hash)
    packet = host.prepare(
        "p",
        question="choose",
        trigger="next_direction",
        evidence={"e": "a" * 64},
        choices=[("gpt-6.1-sol", "medium"), ("gpt-6-astra", "low")],
    )
    return host, packet, metadata


def test_verified_return_is_idempotent_and_frozen(tmp_path):
    host, packet, metadata = prepared(tmp_path)
    discussion, entry = packet["discussion_id"], packet["dispatches"][0]
    dispatch = entry["dispatch_id"]
    host.claim("p", discussion, dispatch)
    host.attach("p", discussion, dispatch, agent_id="a")
    metadata["r"] = dict(
        agent_id="a",
        invocation_id="turn",
        actual_model="gpt-6.1-sol",
        actual_effort="medium",
        simulated=True,
    )
    first = host.complete("p", discussion, dispatch, output={"proposal": "x"}, source_ref="r")
    metadata["r"] = {}
    assert (
        host.complete("p", discussion, dispatch, output={"proposal": "x"}, source_ref="r") == first
    )
    with pytest.raises(ValueError, match="conflict"):
        host.complete("p", discussion, dispatch, output={"proposal": "x"}, source_ref="other")
    assert not host.ledger.pending("p") or all(
        x.dispatch_id != dispatch for x in host.ledger.pending("p")
    )


def test_missing_actual_effort_is_unverified_not_wrong_model(tmp_path):
    host, packet, metadata = prepared(tmp_path)
    entry = packet["dispatches"][0]
    args = ("p", packet["discussion_id"], entry["dispatch_id"])
    host.claim(*args)
    host.attach(*args, agent_id="a")
    metadata["r"] = dict(agent_id="a", invocation_id="turn", actual_model="gpt-6.1-sol")
    assert (
        host.complete(*args, output={"proposal": "x"}, source_ref="r")["status"]
        == "returned_unverified"
    )


def test_unknown_response_cannot_be_replaced_without_not_started_proof(tmp_path):
    host, packet, _ = prepared(tmp_path)
    entry = packet["dispatches"][0]
    args = ("p", packet["discussion_id"], entry["dispatch_id"])
    host.claim(*args)
    with pytest.raises(ValueError):
        host.replace(*args, model="gpt-6-sol", effort="medium", source_ref="missing")


def test_not_started_replacement_spends_budget_and_keeps_history(tmp_path):
    host, packet, metadata = prepared(tmp_path)
    entry = packet["dispatches"][0]
    args = ("p", packet["discussion_id"], entry["dispatch_id"])
    host.claim(*args)
    metadata["failure"] = dict(
        dispatch_id=entry["dispatch_id"],
        confirmed_not_started=True,
        availability="unavailable",
        simulated=True,
    )
    replacement = host.replace(*args, model="gpt-6-sol", effort="medium", source_ref="failure")
    assert replacement["request"]["model"] == "gpt-6-sol"
    resumed = host.resume("p", packet["discussion_id"])
    assert len(resumed["dispatches"]) == 3
    assert resumed["dispatches"][0]["status"] == "not_started"
    assert resumed["dispatches"][0]["availability"] == "unavailable"


def test_wrong_parent_binding_rejected(tmp_path):
    host, packet, metadata = prepared(tmp_path)
    entry = packet["dispatches"][0]
    args = ("p", packet["discussion_id"], entry["dispatch_id"])
    host.claim(*args)
    host.attach(*args, agent_id="a")
    metadata["r"] = dict(
        agent_id="a",
        invocation_id="turn",
        actual_model="gpt-6.1-sol",
        actual_effort="medium",
        evidence_hash="wrong",
        simulated=True,
    )
    with pytest.raises(ValueError, match="binding"):
        host.complete(*args, output={"proposal": "x"}, source_ref="r")


@pytest.mark.parametrize("field,value", [("actual_model", "gpt-6-sol"), ("actual_effort", "high")])
def test_host_identity_must_match_frozen_request(tmp_path, field, value):
    host, packet, metadata = prepared(tmp_path)
    entry = packet["dispatches"][0]
    args = ("p", packet["discussion_id"], entry["dispatch_id"])
    host.claim(*args)
    host.attach(*args, agent_id="a")
    metadata["r"] = dict(
        agent_id="a",
        invocation_id="turn",
        actual_model="gpt-6.1-sol",
        actual_effort="medium",
        simulated=True,
    )
    metadata["r"][field] = value
    with pytest.raises(ValueError, match="wrong model or effort"):
        host.complete(*args, output={"proposal": "x"}, source_ref="r")
    assert host.resume("p", packet["discussion_id"])["dispatches"][0]["status"] == "dispatched"


def test_concurrent_claim_has_one_winner_and_resume_never_claims(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    host, packet, _ = prepared(tmp_path)
    dispatch = packet["dispatches"][0]["dispatch_id"]
    args = ("p", packet["discussion_id"], dispatch)

    def claim():
        try:
            host.claim(*args)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: claim(), range(2))) == [False, True]
    for _ in range(3):
        assert (
            host.resume("p", packet["discussion_id"])["dispatches"][0]["status"]
            == "response_unknown"
        )
    assert len(host.resume("p", packet["discussion_id"])["dispatches"]) == 2


def test_parent_tamper_is_detected_on_resume(tmp_path):
    import json

    host, packet, _ = prepared(tmp_path)
    path = host._path("p", packet["discussion_id"])
    packet["evidence"]["e"] = "b" * 64
    path.write_text(json.dumps(packet))
    with pytest.raises(ValueError, match="binding"):
        host.resume("p", packet["discussion_id"])


def test_request_tamper_is_rejected_before_claim_is_persisted(tmp_path):
    import json

    host, packet, _ = prepared(tmp_path)
    path = host._path("p", packet["discussion_id"])
    packet["dispatches"][0]["request"]["model"] = "gpt-6-sol"
    path.write_text(json.dumps(packet), encoding="utf-8")
    with pytest.raises(ValueError):
        host.claim("p", packet["discussion_id"], packet["dispatches"][0]["dispatch_id"])
    assert json.loads(path.read_text(encoding="utf-8"))["dispatches"][0]["status"] == "prepared"


def test_simulation_cannot_be_reopened_as_production(tmp_path):
    _, packet, _ = prepared(tmp_path)
    production = CoResearchHostBridge(tmp_path)
    with pytest.raises(ValueError, match="simulation"):
        production.resume("p", packet["discussion_id"])


def test_same_model_roles_and_unknown_alias_do_not_meet_pairing(tmp_path):
    host, _, _ = prepared(tmp_path)
    for choices in (
        [("gpt-6.1-sol", "medium"), ("gpt-6.1-sol", "high")],
        [("gpt-6.1-sol", "medium"), ("sol-alias", "medium")],
    ):
        with pytest.raises(ValueError):
            host.prepare(
                "p",
                question="another",
                trigger="core_conclusion",
                evidence={"e": "a" * 64},
                choices=choices,
            )

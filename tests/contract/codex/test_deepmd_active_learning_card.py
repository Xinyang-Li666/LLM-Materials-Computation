from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[3]
SKILL = ROOT / ".agents" / "skills" / "llm-materials-research"
ENTRYPOINT = SKILL / "SKILL.md"
CARD = SKILL / "cards" / "deepmd-active-learning.md"
SCENARIOS = ROOT / "tests" / "fixtures" / "codex" / "research-card-scenarios.json"


def read_card() -> str:
    return CARD.read_text(encoding="utf-8")


def test_existing_skill_routes_deepmd_training_requests_to_the_card() -> None:
    entrypoint = ENTRYPOINT.read_text(encoding="utf-8")

    assert CARD.is_file()
    assert "DeepMD" in entrypoint
    assert "active learning" in entrypoint.lower()
    assert "cards/deepmd-active-learning.md" in entrypoint


def test_card_defines_the_four_model_active_learning_round() -> None:
    card = read_card().lower()

    assert "from scratch" in card
    assert "continued training" in card
    assert "fine-tuning" in card
    assert "four models" in card
    assert "different random seeds" in card
    assert "not four fixed" in card
    assert "same sampled structures" in card
    assert "model deviation" in card
    assert "project-specific" in card


def test_card_preserves_approval_failure_and_data_boundaries() -> None:
    card = read_card().lower()

    assert "approved research contract" in card
    assert "user confirmation after every round" in card
    assert "bounded automatic mode" in card
    assert "never retry" in card
    assert "similarity deduplication" in card
    assert "only when the user requests it" in card
    assert "idempotency" in card
    assert "cumulative" in card
    assert "independent test set" in card


def test_card_defines_resume_completion_and_delivery_semantics() -> None:
    card = read_card().lower()

    assert "resume" in card
    assert "does not retrain" in card
    assert "reinitialize" in card
    assert "budget" in card and "pause" in card
    assert "user confirms completion" in card
    assert "all four" in card
    assert "recommended daily-use model" in card
    assert "target-property validation" in card
    assert "out of scope" in card


def test_card_supports_reference_data_without_embedding_case_secrets() -> None:
    combined = ENTRYPOINT.read_text(encoding="utf-8") + "\n" + read_card()
    lowered = combined.lower()

    assert "existing labeled data" in lowered
    assert "new reference calculations" in lowered
    assert "vasp" in lowered
    assert "provenance" in lowered
    assert "tycs.nsccty.com" not in combined
    assert "dfz05" not in combined
    assert "HEMC_R_c.pb" not in combined
    assert not re.search(r"(?i)[A-Z]:[/\\]", combined)
    assert "-----BEGIN" not in combined


def test_behavior_scenarios_cover_discovery_contract_without_claiming_live_execution() -> None:
    payload = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    ids = {item["id"] for item in payload["scenarios"]}

    assert payload["execution_status"] == "not_executed_with_live_model"
    assert ids == {
        "plain-continue",
        "failed-job-user-decision",
        "bounded-auto-expired",
        "duplicate-resume",
        "missing-training-adapter",
        "test-set-feedback",
        "same-manual-new-question",
        "expert-planning-route",
        "critical-analysis-route",
        "effort-change-needs-approval",
        "parallel-routine-cap",
    }
    assert all(item["forbidden_actions"] for item in payload["scenarios"])

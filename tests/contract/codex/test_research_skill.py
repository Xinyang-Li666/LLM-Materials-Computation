from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[3]
SKILL = ROOT / ".agents" / "skills" / "llm-materials-research"


def read_skill() -> str:
    return (SKILL / "SKILL.md").read_text(encoding="utf-8")


def frontmatter(text: str) -> dict[str, object]:
    _, raw, _ = text.split("---", 2)
    value = yaml.safe_load(raw)
    assert isinstance(value, dict)
    return value


def test_skill_has_discoverable_metadata_and_command_reference() -> None:
    text = read_skill()
    metadata = frontmatter(text)
    agent = yaml.safe_load((SKILL / "agents" / "openai.yaml").read_text("utf-8"))

    assert metadata["name"] == "llm-materials-research"
    assert "LAMMPS" in str(metadata["description"])
    assert "Internal Codex command map" in text
    assert agent["policy"]["allow_implicit_invocation"] is True
    assert "$llm-materials-research" in agent["interface"]["default_prompt"]


def test_skill_preserves_research_alignment_and_transparency_contract() -> None:
    text = read_skill()

    assert "Every new project" in text
    assert "Ask one question at a time" in text
    assert "model sources" in text
    assert "evidence grade" in text


def test_skill_separates_continue_from_every_explicit_approval_gate() -> None:
    text = read_skill()

    assert "Plain continue never grants approval" in text
    for gate in (
        "design approval",
        "plan approval",
        "start approval",
        "submission approval",
        "L3 action approval",
    ):
        assert gate in text


def test_skill_contains_no_private_runtime_or_model_details() -> None:
    combined = "\n".join(
        path.read_text(encoding="utf-8")
        for path in SKILL.rglob("*")
        if path.is_file()
    )

    assert "tycs.nsccty.com" not in combined
    assert "dfz05" not in combined
    assert "HEMC_R_c.pb" not in combined
    assert not re.search(r"(?i)[A-Z]:[/\\]", combined)
    assert "-----BEGIN" not in combined


def test_skill_routes_model_decisions_to_bounded_reference() -> None:
    text = read_skill()
    reference = SKILL / "references" / "model-routing.md"

    assert "references/model-routing.md" in text
    assert reference.is_file()
    routing = reference.read_text(encoding="utf-8")
    assert "gpt-5.6-luna" in routing
    assert "gpt-6-astra" in routing
    assert "hash-bound" in routing
    assert "whole knowledge base" in routing

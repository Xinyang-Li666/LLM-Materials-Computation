from __future__ import annotations

import json
from pathlib import Path

from scientific_reasoning.knowledge.method_cards import (
    ComputationalMethodCard,
    EvidenceRole,
    MethodCardMerger,
    render_method_card_markdown,
)

FIXTURE = Path(__file__).parents[2] / "fixtures" / "knowledge" / "lammps-fix-npt-extract.json"


def load_card() -> ComputationalMethodCard:
    return ComputationalMethodCard.model_validate_json(FIXTURE.read_text(encoding="utf-8"))


def test_method_card_covers_reproducibility_and_evidence_fields() -> None:
    card = load_card()

    assert card.method_name == "LAMMPS fix npt"
    assert card.purpose
    assert card.theory_basis
    assert card.key_assumptions
    assert card.applicable_systems
    assert card.prerequisites
    assert card.prohibited_scope
    assert card.input_commands
    assert card.parameters[0].units == "time units"
    assert {step.phase for step in card.steps} == {
        "modeling",
        "equilibration",
        "production",
        "postprocessing",
    }
    assert card.outputs and card.validation_criteria and card.common_errors
    assert card.evidence and card.knowledge_gaps
    assert card.orchestration_stages and card.recipe_refs and card.analyzer_refs


def test_evidence_roles_merge_without_overwriting_each_other() -> None:
    card = load_card()

    assert {item.role for item in card.evidence} == {
        EvidenceRole.COMMAND_SEMANTICS,
        EvidenceRole.RESEARCH_USAGE,
        EvidenceRole.THEORY_BASIS,
    }


def test_same_command_different_versions_produce_views_and_differences() -> None:
    first = load_card()
    second = first.model_copy(
        update={
            "card_id": "lammps-fix-npt-2aug2023",
            "software_version": "2Aug2023",
            "content_hash": "b" * 64,
        }
    )

    merged = MethodCardMerger().merge((first, second))

    assert [view.software_version for view in merged.version_views] == [
        "10Sep2025",
        "2Aug2023",
    ]
    assert merged.version_differences


def test_parameter_conflicts_are_explicit_not_silently_selected() -> None:
    first = load_card()
    changed_parameter = first.parameters[0].model_copy(update={"recommended_range": "10-20 fs"})
    second = first.model_copy(
        update={
            "card_id": "lammps-fix-npt-alternative",
            "parameters": (changed_parameter, *first.parameters[1:]),
            "content_hash": "c" * 64,
        }
    )

    merged = MethodCardMerger().merge((first, second))

    assert any(
        conflict.field_path == "parameters.Tdamp.recommended_range"
        for conflict in merged.conflicts
    )


def test_json_and_markdown_share_identity_version_sources_and_hash() -> None:
    card = load_card()
    markdown = render_method_card_markdown(card)
    payload = json.loads(card.model_dump_json())

    assert payload["card_id"] in markdown
    assert payload["software_version"] in markdown
    assert payload["content_hash"] in markdown
    for evidence in payload["evidence"]:
        assert evidence["source_id"] in markdown
    for heading in (
        "## Prerequisites",
        "## Prohibited scope",
        "## Validation criteria",
        "## Common errors",
        "## Conflicts",
        "## Knowledge gaps",
        "## Outputs",
    ):
        assert heading in markdown


def test_unreported_optional_method_sections_do_not_require_fabricated_content() -> None:
    payload = load_card().model_dump()
    for name in (
        "theory_basis",
        "key_assumptions",
        "applicable_systems",
        "prerequisites",
        "prohibited_scope",
        "input_commands",
        "parameters",
        "common_errors",
        "knowledge_gaps",
        "orchestration_stages",
        "recipe_refs",
        "analyzer_refs",
    ):
        payload.pop(name)

    card = ComputationalMethodCard.model_validate(payload)

    assert card.theory_basis is None
    assert "Not reported." in render_method_card_markdown(card)

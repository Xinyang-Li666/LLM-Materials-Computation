from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from scientific_reasoning.knowledge.extractors import (
    BookExtraction,
    EquationRecord,
    ExtractedField,
    ExtractedFieldStatus,
    ManualCommandExtraction,
    PaperExtraction,
    ParameterDefinition,
    SourceExtractor,
    ThesisExtraction,
    ThesisFinding,
    WebEvidenceExtraction,
    extraction_contract_for,
)
from scientific_reasoning.knowledge.models import KnowledgeSourceKind
from scientific_reasoning.knowledge.prompts import prompt_for_source
from scientific_reasoning.models import PermissionLevel
from scientific_reasoning.routing import (
    ReviewIndependence,
    RoutingResult,
    RoutingStatus,
)


def reported(value, *evidence_ids):  # type: ignore[no-untyped-def]
    return ExtractedField(
        status=ExtractedFieldStatus.REPORTED,
        value=value,
        evidence_ids=evidence_ids,
    )


def test_paper_contract_represents_missing_details_without_invention() -> None:
    paper = PaperExtraction(
        systems=reported(("HfC",), "chunk-methods"),
        model_scale=reported("4x4x4 supercell, 512 atoms", "chunk-methods"),
        software=reported(("LAMMPS",), "chunk-methods"),
        parameters=reported(("timestep=1 fs", "Tdamp=0.1 ps"), "chunk-methods"),
        boundary_conditions=reported(("periodic x/y/z",), "chunk-methods"),
        sampling=reported(("NPT 100 ps",), "chunk-methods"),
        properties=reported(("melting point",), "chunk-results"),
        mechanisms=ExtractedField(
            status="not_reported",
            value=None,
            evidence_ids=(),
            explanation="The selected paper excerpt states no mechanism.",
        ),
    )
    assert paper.model_scale.value.startswith("4x4x4")  # type: ignore[union-attr]
    assert paper.mechanisms.status is ExtractedFieldStatus.NOT_REPORTED

    with pytest.raises(ValidationError):
        PaperExtraction(
            systems=reported(("HfC",), "chunk-1"),
            model_scale=reported("512 atoms", "chunk-1"),
            software=reported(("LAMMPS",), "chunk-1"),
            parameters=ExtractedField(status="reported", value=None, evidence_ids=("chunk-1",)),
            boundary_conditions=reported(("periodic",), "chunk-1"),
            sampling=reported(("100 ps",), "chunk-1"),
            properties=reported(("melting point",), "chunk-1"),
            mechanisms=reported(("mechanism",), "chunk-1"),
        )


def test_thesis_separates_review_and_original_findings() -> None:
    extraction = ThesisExtraction(
        review_findings=(ThesisFinding(claim="Prior work", evidence_location="Chapter 1"),),
        original_findings=(ThesisFinding(claim="New result", evidence_location="Chapter 4"),),
    )
    assert extraction.review_findings[0].claim != extraction.original_findings[0].claim


def test_manual_contract_captures_command_semantics_and_version() -> None:
    extraction = ManualCommandExtraction(
        command="fix npt",
        syntax="fix ID group-ID npt temp Tstart Tstop Tdamp iso Pstart Pstop Pdamp",
        parameters=reported((
            ParameterDefinition(
                name="Tdamp",
                semantics="temperature damping parameter",
                units="time units",
                default="none",
                legal_combinations=("temp",),
            ),
        ), "manual-fix-npt"),
        warnings=ExtractedField(
            status="not_reported", value=None, evidence_ids=(), explanation="No warning in excerpt."
        ),
        software="LAMMPS",
        software_version="10Sep2025",
    )
    assert extraction.parameters.value[0].units == "time units"  # type: ignore[index,union-attr]


def test_book_contract_captures_theory_without_original_discoveries() -> None:
    extraction = BookExtraction(
        equations=(
            EquationRecord(
                expression="D = lim MSD/(6t)",
                symbols=("D: diffusion coefficient", "t: time"),
                assumptions=("three-dimensional isotropic diffusion",),
                applicability=("long-time diffusive regime",),
                evidence_location="Chapter 6, Eq. 6.12",
            ),
        ),
        chapter_summary="Einstein relation for diffusion.",
        evidence_locations=("Chapter 6",),
    )
    assert extraction.chapter_summary.startswith("Einstein")
    assert "original_findings" not in BookExtraction.model_fields


def test_web_evidence_is_a_sourced_lead_not_a_formal_conclusion() -> None:
    extraction = WebEvidenceExtraction(
        title="LAMMPS release note",
        url="https://docs.lammps.org/Errors_details.html",
        accessed_at=datetime(2026, 9, 17, tzinfo=UTC),
        summary="The page documents an error condition.",
        minimal_excerpt="Error condition summary.",
        evidence_locations=("Errors_details.html",),
        formal_conclusion_allowed=False,
    )
    assert extraction.formal_conclusion_allowed is False
    with pytest.raises(ValidationError):
        extraction.model_copy(update={"formal_conclusion_allowed": True}).model_validate(
            {**extraction.model_dump(), "formal_conclusion_allowed": True}
        )


@pytest.mark.parametrize("kind", list(KnowledgeSourceKind)[:5])
def test_every_primary_source_kind_has_strict_contract_and_prompt(
    kind: KnowledgeSourceKind,
) -> None:
    contract = extraction_contract_for(kind)
    prompt = prompt_for_source(kind)

    assert contract.model_config["extra"] == "forbid"
    assert "evidence" in prompt.casefold()


class RecordingRouter:
    def __init__(self) -> None:
        self.request = None

    def run(self, request):  # type: ignore[no-untyped-def]
        self.request = request
        return RoutingResult(
            request_id=request.request_id,
            status=RoutingStatus.COMPLETED,
            permission_level=request.permission_level,
            primary_output=(
                '{"summary":"selected only","evidence_locations":["chunk-1"]}'
            ),
            review_output=None,
            records=(),
            pause_reason=None,
            review_independence=ReviewIndependence.NOT_REVIEWED,
        )


def test_source_extractor_sends_only_selected_evidence_through_router() -> None:
    router = RecordingRouter()
    extractor = SourceExtractor(router)

    result = extractor.extract(
        kind=KnowledgeSourceKind.USER_NOTE,
        request_id="extract-1",
        role="knowledge_ingest",
        evidence_refs=("chunk-1",),
        selected_excerpts=("selected excerpt",),
        permission_level=PermissionLevel.L1,
        evidence_conflict=True,
    )

    assert result.summary == "selected only"
    assert router.request is not None
    assert "selected excerpt" in router.request.prompt
    assert "unselected excerpt" not in router.request.prompt
    assert router.request.output_schema is not None
    assert router.request.escalation_signals == ("EVIDENCE_CONFLICT",)

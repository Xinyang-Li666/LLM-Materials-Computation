import pytest
from llm_materials.analysis.models import ClaimLevel, ScientificClaim
from llm_materials.reporting.claims import analysis_claim_to_report_claim
from llm_materials.reporting.models import ClaimCategory
from pydantic import ValidationError


def scientific_claim(*, uncertainty: float | None = 3.0) -> ScientificClaim:
    return ScientificClaim(
        claim_id="bulk-modulus",
        claim_type="bulk_modulus",
        level=ClaimLevel.VERIFIED,
        statement="The fitted bulk modulus is 240 GPa.",
        value=240.0,
        unit="GPa",
        uncertainty=uncertainty,
        conditions={"temperature_K": 300},
        evidence_refs=("artifact://analysis/elastic.json",),
        limitations=(),
    )


def test_analysis_claim_conversion_preserves_binding_for_formal_result() -> None:
    converted = analysis_claim_to_report_claim(
        scientific_claim(),
        analysis_id="analysis-elastic-001",
        structure_ref="artifact://structures/hfc.cif",
        dp_model_ref="artifact://models/dpa1.contract.json",
        formal_conclusion=True,
    )

    assert converted.category is ClaimCategory.DERIVED
    assert converted.analysis_id == "analysis-elastic-001"
    assert converted.evidence_refs == ("artifact://analysis/elastic.json",)
    assert converted.formal_conclusion is True


def test_missing_uncertainty_cannot_be_promoted_to_formal_conclusion() -> None:
    with pytest.raises(ValidationError, match="formal conclusion"):
        analysis_claim_to_report_claim(
            scientific_claim(uncertainty=None),
            analysis_id="analysis-elastic-001",
            structure_ref="artifact://structures/hfc.cif",
            dp_model_ref="artifact://models/dpa1.contract.json",
            formal_conclusion=True,
        )

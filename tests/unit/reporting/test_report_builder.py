import pytest
from llm_materials.reporting.builder import ReportBuilder, ReportRequest
from llm_materials.reporting.models import (
    ClaimCategory,
    ReportClaim,
    ReproducibilityLevel,
)
from llm_materials.reporting.export import write_markdown
from pydantic import ValidationError


def claim(
    claim_id: str,
    category: ClaimCategory,
    *,
    formal: bool = False,
) -> ReportClaim:
    common = {
        "claim_id": claim_id,
        "category": category,
        "statement": f"Statement for {category.value}",
        "evidence_refs": (f"artifact://evidence/{claim_id}.json",),
        "limitations": (),
        "formal_conclusion": formal,
    }
    if formal:
        common.update(
            value=512.4,
            unit="GPa",
            uncertainty=3.2,
            conditions={"temperature_K": 300, "pressure_GPa": 0},
            structure_ref="artifact://structures/hfc.cif",
            dp_model_ref="artifact://models/dpa1.contract.json",
            analysis_id="analysis-elastic-001",
        )
    return ReportClaim(**common)


def request() -> ReportRequest:
    return ReportRequest(
        report_id="report-hfc-001",
        project_id="project-hfc",
        title="HfC Elastic Analysis",
        research_contract_hash="a" * 64,
        claims=(
            claim("obs", ClaimCategory.OBSERVATION),
            claim("derived", ClaimCategory.DERIVED, formal=True),
            claim("interpret", ClaimCategory.SUPPORTED_INTERPRETATION),
            claim("hypothesis", ClaimCategory.HYPOTHESIS),
            claim("recommend", ClaimCategory.RECOMMENDATION),
            claim("limit", ClaimCategory.LIMITATION),
        ),
        decision_ids=("decision-001",),
        artifact_refs=("artifact://reports/elastic-plot.svg",),
        reproducibility_level=ReproducibilityLevel.PRIVATE_AUDITABLE,
    )


def test_builder_creates_summary_technical_report_and_evidence_appendix() -> None:
    package = ReportBuilder().build(request())

    assert "## 研究摘要" in package.markdown
    assert "## 结果与结论依据" in package.markdown
    assert "## 证据与溯源附录" in package.markdown
    assert "## 科学分析与讨论" not in package.markdown
    for label in ("观察结果", "计算结果", "有证据支持的解释", "待验证假设", "研究建议", "局限性"):
        assert f"[{label}]" in package.markdown
    assert "512.4 ± 3.2 GPa" in package.markdown
    assert "analysis-elastic-001" in package.markdown


def test_builder_preserves_optional_scientific_narrative_and_evidence_appendix(
    tmp_path,
) -> None:
    data = request().model_dump()
    data["narrative_markdown"] = (
        "## Background\nA concise context.\n\n"
        "![Figure 1](figure.png)\n\n"
        "Figure 1 shows the candidate comparison. [1]\n\n"
        "## Next research decision\nTest the leading alternative.\n"
    )

    package = ReportBuilder().build(ReportRequest.model_validate(data))

    assert "## 科学分析与讨论" in package.markdown
    assert "![Figure 1](figure.png)" in package.markdown
    assert "Figure 1 shows the candidate comparison. [1]" in package.markdown
    assert "## 证据与溯源附录" in package.markdown
    assert package.manifest.claim_ids == tuple(c.claim_id for c in request().claims)
    output = tmp_path / "report.md"
    write_markdown(output, package.markdown)
    assert output.read_text(encoding="utf-8") == package.markdown


def test_builder_rejects_blank_scientific_narrative() -> None:
    data = request().model_dump()
    data["narrative_markdown"] = "   "

    with pytest.raises(ValidationError):
        ReportRequest.model_validate(data)


def test_manifest_binds_contract_analyses_decisions_claims_and_artifacts() -> None:
    package = ReportBuilder().build(request())

    manifest = package.manifest
    assert manifest.project_id == "project-hfc"
    assert manifest.research_contract_hash == "a" * 64
    assert manifest.analysis_ids == ("analysis-elastic-001",)
    assert manifest.decision_ids == ("decision-001",)
    assert manifest.claim_ids == tuple(item.claim_id for item in request().claims)
    assert "artifact://structures/hfc.cif" in manifest.artifact_refs
    assert len(manifest.content_hash) == 64


@pytest.mark.parametrize(
    "missing",
    ["value", "unit", "uncertainty", "conditions", "structure_ref", "dp_model_ref", "analysis_id"],
)
def test_formal_conclusion_requires_complete_scientific_binding(missing: str) -> None:
    data = claim("formal", ClaimCategory.DERIVED, formal=True).model_dump()
    data[missing] = {} if missing == "conditions" else None

    with pytest.raises(ValidationError, match="formal conclusion"):
        ReportClaim.model_validate(data)


def test_report_rejects_duplicate_claim_ids() -> None:
    data = request().model_dump()
    data["claims"] = (claim("same", ClaimCategory.OBSERVATION),) * 2

    with pytest.raises(ValidationError, match="claim IDs"):
        ReportRequest.model_validate(data)

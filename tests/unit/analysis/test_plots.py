from datetime import UTC, datetime
from typing import cast

import pytest
from llm_materials.analysis.elastic import (
    ElasticAnalysisParameters,
    ElasticObservation,
    Vector6,
    analyze_elastic_tensor,
)
from llm_materials.analysis.models import (
    AnalysisRecord,
    ClaimLevel,
    GateStatus,
    QualityGateResult,
    ScientificClaim,
    TerminalStatus,
)
from llm_materials.analysis.plots import (
    PlotConfiguration,
    build_elastic_figure,
    elastic_statistics_payload,
    render_elastic_svg,
)

VOIGT_ORDER = ("xx", "yy", "zz", "yz", "xz", "xy")


def observations() -> tuple[ElasticObservation, ...]:
    stiffness = (500.0, 500.0, 500.0, 175.0, 175.0, 175.0)
    result: list[ElasticObservation] = []
    for mode, modulus in enumerate(stiffness):
        for strain in (-0.01, -0.005, 0.005, 0.01):
            strain_vector = cast(
                Vector6, tuple(strain if index == mode else 0.0 for index in range(6))
            )
            stress_vector = cast(
                Vector6,
                tuple(modulus * strain if index == mode else 0.0 for index in range(6)),
            )
            result.append(
                ElasticObservation(
                    task_id=f"run-{VOIGT_ORDER[mode]}-{strain:+.3f}",
                    engineering_strain=strain_vector,
                    stress_GPa=stress_vector,
                )
            )
    return tuple(result)


def record() -> AnalysisRecord:
    samples = observations()
    result = analyze_elastic_tensor(samples, ElasticAnalysisParameters())
    gate = QualityGateResult(
        gate_id="elastic-fit",
        gate_name="Elastic fit quality",
        status=GateStatus.PASSED,
        metrics={"relative_residual": result.relative_fit_residual or 0.0},
        thresholds={"maximum": 0.02},
        evidence_refs=("artifact://elastic/stress",),
        failure_codes=(),
    )
    claim = ScientificClaim(
        claim_id="elastic-result",
        claim_type="elastic_tensor",
        level=ClaimLevel.VERIFIED,
        statement="The finite-strain elastic response passed all quality gates.",
        value=[list(row) for row in result.symmetrized_tensor_GPa],
        unit="GPa",
        uncertainty=None,
        conditions={"temperature_K": 0.0, "pressure_GPa": 0.0},
        evidence_refs=("artifact://elastic/stress",),
        limitations=("Finite-strain range only.",),
    )
    now = datetime(2026, 9, 16, tzinfo=UTC)
    return AnalysisRecord.create(
        analysis_id="analysis-elastic-plot",
        analyzer_version="elastic-analyzer-v1",
        input_hashes={"artifact://elastic/stress": "a" * 64},
        parameters={"strain_levels": [-0.01, -0.005, 0.005, 0.01]},
        statistics=elastic_statistics_payload(samples, result),
        quality_gates=(gate,),
        claims=(claim,),
        terminal_status=TerminalStatus.VERIFIED_RESULT,
        artifact_refs=("artifact://elastic/stress",),
        started_at=now,
        completed_at=now,
    )


def test_elastic_plot_data_comes_from_record_and_preserves_provenance() -> None:
    source = record()

    figure = build_elastic_figure(source)

    assert figure.source_analysis_id == source.analysis_id
    assert figure.source_analyzer_version == source.analyzer_version
    assert figure.source_content_hash == source.content_hash
    assert figure.evidence_refs == source.artifact_refs
    assert tuple(panel.mode for panel in figure.panels) == VOIGT_ORDER
    xx = figure.panels[0]
    assert xx.strain == (-0.01, -0.005, 0.005, 0.01)
    assert xx.strain_range == (-0.01, 0.01)
    assert xx.observed_stress_GPa == pytest.approx((-5.0, -2.5, 2.5, 5.0))
    assert xx.fitted_stress_GPa == pytest.approx(xx.observed_stress_GPa)
    assert xx.task_ids[0] == "run-xx--0.010"
    assert xx.uncertainty_definition == "none_deterministic_fit"
    assert figure.configuration.strain_convention == "engineering"
    assert figure.configuration.stress_unit == "GPa"


def test_svg_is_deterministic_and_does_not_mutate_analysis_record() -> None:
    source = record()
    before = source.model_dump(mode="json")
    configuration = PlotConfiguration(width_px=900, height_px=600, decimal_places=5)

    first = render_elastic_svg(build_elastic_figure(source, configuration))
    second = render_elastic_svg(build_elastic_figure(source, configuration))

    assert first == second
    assert source.model_dump(mode="json") == before
    assert source.content_hash in first
    assert "engineering strain" in first
    assert "stress (GPa)" in first
    assert first.count("data-panel=") == 6


def test_missing_elastic_statistics_cannot_be_plotted() -> None:
    source = record()
    invalid = AnalysisRecord.create(
        **source.model_dump(exclude={"statistics", "content_hash"}),
        statistics={"fit_residual": 0.0},
    )

    with pytest.raises(ValueError, match="elastic statistics"):
        build_elastic_figure(invalid)

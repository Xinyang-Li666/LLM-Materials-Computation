from __future__ import annotations

from datetime import UTC, datetime

from llm_materials.analysis.diffusion_models import DiffusionEstimate
from llm_materials.analysis.diffusion_plots import (
    build_diffusion_msd_data,
    diffusion_results_csv,
    render_diffusion_msd_svg,
)
from llm_materials.analysis.models import (
    AnalysisRecord,
    ClaimLevel,
    GateStatus,
    QualityGateResult,
    ScientificClaim,
    TerminalStatus,
)


def _record() -> AnalysisRecord:
    estimate = DiffusionEstimate(
        species="Al",
        direction="xyz",
        diffusion_A2_per_ps=None,
        diffusion_m2_per_s=None,
        estimate_kind="full_segment",
        window_start_ps=1.0,
        window_end_ps=10.0,
        origin_count=100,
        block_count=0,
        standard_error_A2_per_ps=None,
        confidence_interval_A2_per_ps=None,
        confidence_target=None,
        confidence_level=None,
        calibration_status="insufficient",
        physical_status="missing",
        fit_status="unresolved",
        statistical_status="insufficient",
        failure_codes=("PHYSICAL_QUALIFICATION_MISSING",),
    )
    stats = {
        "diffusion_result": {
            "analysis_status": "INCONCLUSIVE",
            "estimates": [estimate.model_dump(mode="json")],
            "diagnostics": {
                "msd_series": [
                    {
                        "species": "Al",
                        "direction": "xyz",
                        "lag_time_ps": [0.1, 0.2],
                        "msd_A2": [0.3, 0.7],
                        "origin_count": [99, 98],
                    }
                ]
            },
        }
    }
    now = datetime(2026, 10, 7, tzinfo=UTC)
    return AnalysisRecord.create(
        analysis_id="analysis-diffusion-plot",
        analyzer_version="diffusion-analyzer-v1",
        input_hashes={"artifact://replica/trajectory": "a" * 64},
        parameters={"property_kind": "diffusion"},
        statistics=stats,
        quality_gates=(
            QualityGateResult(
                gate_id="diffusion-quality",
                gate_name="Diffusion quality",
                status=GateStatus.INCONCLUSIVE,
                metrics={},
                thresholds={},
                evidence_refs=("artifact://replica/trajectory",),
                failure_codes=("DIFFUSION_NOT_RESOLVED",),
            ),
        ),
        claims=(
            ScientificClaim(
                claim_id="diffusion-al-xyz",
                claim_type="diffusion_coefficient",
                level=ClaimLevel.DIAGNOSTIC,
                statement="The diffusion coefficient was not resolved.",
                value=None,
                unit=None,
                uncertainty=None,
                conditions={},
                evidence_refs=("artifact://replica/trajectory",),
                limitations=("The production has no qualified physics receipt.",),
            ),
        ),
        terminal_status=TerminalStatus.INCONCLUSIVE,
        artifact_refs=("artifact://replica/trajectory",),
        started_at=now,
        completed_at=now,
    )


def test_diffusion_plot_and_csv_preserve_null_result_without_plotting_zero() -> None:
    data = build_diffusion_msd_data(_record())
    csv_text = diffusion_results_csv(data)
    svg = render_diffusion_msd_svg(data)

    assert data.series[0].msd_A2 == (0.3, 0.7)
    assert "INCONCLUSIVE" in svg
    assert "Al xyz" in svg
    assert ",," in csv_text
    assert "PHYSICAL_QUALIFICATION_MISSING" in csv_text
    assert data.estimates[0]["diffusion_A2_per_ps"] is None

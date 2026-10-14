import pytest
from llm_materials.analysis.diffusion_models import (
    DiffusionAnalysisParameters,
    QualificationEvidence,
)
from llm_materials.analysis.diffusion_planning import (
    DiffusionSamplingPlan,
    assess_diffusion_analysis_plan,
)
from pydantic import ValidationError


def params(end=320.0):
    return DiffusionAnalysisParameters(
        selection="all",
        maximum_lag_ps=10,
        block_length_ps=40,
        minimum_blocks=8,
        bootstrap_seed=1,
        maximum_working_memory_bytes=10_000_000,
        window_mode="pre_registered",
        window_start_ps=0,
        window_end_ps=end,
    )


def test_plan_assessment_rejects_100_ps_for_eight_40_ps_blocks():
    plan = DiffusionSamplingPlan(
        timestep_ps=0.001,
        production_steps=100_000,
        production_start_step=0,
        stride_steps=100,
        replica_count=1,
    )
    result = assess_diffusion_analysis_plan(plan, params())
    assert not result.ci_feasible
    assert result.complete_blocks_per_replica < 8


def test_plan_assessment_marks_long_sampling_window_feasible():
    plan = DiffusionSamplingPlan(
        timestep_ps=0.001,
        production_steps=320_000,
        production_start_step=0,
        stride_steps=100,
        replica_count=2,
    )
    result = assess_diffusion_analysis_plan(plan, params(320))
    assert result.ci_feasible
    assert result.complete_blocks_per_replica >= 8


def test_sampling_plan_uses_actual_production_start_and_nondivisible_tail():
    plan = DiffusionSamplingPlan(
        timestep_ps=0.01,
        production_steps=100,
        production_start_step=25,
        stride_steps=10,
        replica_count=1,
    )
    assessment = assess_diffusion_analysis_plan(
        plan,
        DiffusionAnalysisParameters(
            selection="all",
            maximum_lag_ps=0.01,
            block_length_ps=0.04,
            minimum_blocks=8,
            bootstrap_seed=7,
            maximum_working_memory_bytes=100_000,
            window_mode="pre_registered",
            window_start_ps=0.1,
            window_end_ps=1.2,
        ),
    )
    assert assessment.expected_frames == 10
    assert assessment.available_estimation_frames == 10


def test_passed_qualification_requires_source_and_missing_requires_reason():
    with pytest.raises(ValidationError):
        QualificationEvidence(status="passed")
    with pytest.raises(ValidationError):
        QualificationEvidence(status="missing")

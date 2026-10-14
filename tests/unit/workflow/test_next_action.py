import pytest
from llm_materials.contracts.decision import ParameterChange, ResourceCost
from llm_materials.contracts.research import AutonomyLevel, AutonomyPolicy, ResourceBudget
from llm_materials.workflow.approval import ApprovalService
from llm_materials.workflow.authorization import ActionAuthorizer, BudgetLedger
from llm_materials.workflow.next_action import (
    NextActionEvaluator,
    NextActionProposal,
    ProposalStatus,
)
from pydantic import ValidationError


def budget(*, gpu_hours: float = 20) -> ResourceBudget:
    return ResourceBudget(
        gpu_hours=gpu_hours,
        cpu_hours=20,
        storage_gb=100,
        walltime_hours=24,
        max_concurrent_jobs=4,
        max_attempts=3,
        currency_code="CNY",
        money_limit=100,
    )


def policy() -> AutonomyPolicy:
    return AutonomyPolicy(
        default_level=AutonomyLevel.L2,
        permitted_actions=[
            "extend_sampling",
            "add_seed",
            "reduce_timestep",
            "resubmit_missing_task",
            "change_method",
        ],
        parameter_bounds={
            "production_steps": {"minimum": 1000, "maximum": 100000},
            "replica_count": {"minimum": 1, "maximum": 8},
            "timestep_fs": {"minimum": 0.25, "maximum": 2},
            "retry_index": {"minimum": 0, "maximum": 3},
        },
    )


def proposal(
    action: str,
    parameter_diff: dict[str, ParameterChange],
    *,
    level: AutonomyLevel = AutonomyLevel.L2,
    cost: ResourceCost | None = None,
    max_repetitions: int = 2,
) -> NextActionProposal:
    return NextActionProposal(
        proposal_id=f"proposal-{action}",
        project_id="project-1",
        facts=("The current analysis did not pass its convergence gate.",),
        unresolved_question="Will the observable converge with bounded additional work?",
        candidate_explanations=(
            "Sampling is insufficient.",
            "The method assumptions may be invalid.",
        ),
        discriminating_action=action,
        information_gain=0.75,
        parameter_diff=parameter_diff,
        estimated_cost=cost or ResourceCost(gpu_hours=2, walltime_hours=3),
        permission_level=level,
        stop_conditions=("Stop after the approved repetition limit.",),
        evidence_refs=("artifact://analysis/convergence.json",),
        max_repetitions=max_repetitions,
    )


def evaluator(*, gpu_hours: float = 20) -> tuple[NextActionEvaluator, BudgetLedger]:
    ledger = BudgetLedger(budget(gpu_hours=gpu_hours))
    authorizer = ActionAuthorizer(policy(), ledger, ApprovalService())
    return NextActionEvaluator(authorizer), ledger


@pytest.mark.parametrize(
    ("action", "parameter_diff"),
    [
        (
            "extend_sampling",
            {"production_steps": ParameterChange(previous=20000, proposed=40000)},
        ),
        ("add_seed", {"replica_count": ParameterChange(previous=2, proposed=3)}),
        ("reduce_timestep", {"timestep_fs": ParameterChange(previous=1.0, proposed=0.5)}),
        (
            "resubmit_missing_task",
            {"retry_index": ParameterChange(previous=0, proposed=1)},
        ),
    ],
)
def test_bounded_l2_actions_are_authorized(
    action: str, parameter_diff: dict[str, ParameterChange]
) -> None:
    service, ledger = evaluator()

    result = service.evaluate(
        proposal(action, parameter_diff),
        prior_ineffective_attempts=0,
        expected_budget_revision=0,
    )

    assert result.status is ProposalStatus.AUTHORIZED
    assert result.decision.selected_action == action
    assert result.decision.approval_state.value == "not_required"
    assert ledger.reserved.gpu_hours == 2


def test_l3_scientific_change_waits_for_user_without_reserving_budget() -> None:
    service, ledger = evaluator()

    result = service.evaluate(
        proposal("change_method", {}, level=AutonomyLevel.L3),
        prior_ineffective_attempts=0,
        expected_budget_revision=0,
    )

    assert result.status is ProposalStatus.USER_DECISION_REQUIRED
    assert result.decision.approval_state.value == "proposed"
    assert ledger.revision == 0


def test_out_of_contract_parameter_is_blocked_before_execution() -> None:
    service, ledger = evaluator()
    candidate = proposal(
        "extend_sampling",
        {"production_steps": ParameterChange(previous=20000, proposed=200000)},
    )

    result = service.evaluate(
        candidate, prior_ineffective_attempts=0, expected_budget_revision=0
    )

    assert result.status is ProposalStatus.BLOCKED
    assert result.reason_code == "CONTRACT_OR_BUDGET_BLOCKED"
    assert ledger.revision == 0


def test_action_exceeding_remaining_budget_is_blocked() -> None:
    service, ledger = evaluator(gpu_hours=1)

    result = service.evaluate(
        proposal(
            "add_seed",
            {"replica_count": ParameterChange(previous=2, proposed=3)},
        ),
        prior_ineffective_attempts=0,
        expected_budget_revision=0,
    )

    assert result.status is ProposalStatus.BLOCKED
    assert result.reason_code == "CONTRACT_OR_BUDGET_BLOCKED"
    assert ledger.revision == 0


def test_repeated_ineffective_action_stops_at_limit_without_spending() -> None:
    service, ledger = evaluator()

    result = service.evaluate(
        proposal(
            "extend_sampling",
            {"production_steps": ParameterChange(previous=40000, proposed=60000)},
            max_repetitions=2,
        ),
        prior_ineffective_attempts=2,
        expected_budget_revision=0,
    )

    assert result.status is ProposalStatus.STOPPED
    assert result.reason_code == "REPEATED_ACTION_LIMIT"
    assert ledger.revision == 0


def test_permission_level_must_match_deterministic_action_classification() -> None:
    with pytest.raises(ValidationError, match="permission"):
        proposal(
            "change_method",
            {},
            level=AutonomyLevel.L2,
        )

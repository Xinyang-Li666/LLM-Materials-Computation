from copy import deepcopy

import pytest
from llm_materials.contracts.decision import (
    ApprovalState,
    DecisionRecord,
    ParameterChange,
    ResourceCost,
)
from llm_materials.contracts.research import AutonomyLevel, AutonomyPolicy, ResourceBudget
from llm_materials.workflow.approval import ApprovalService
from llm_materials.workflow.authorization import (
    ActionAuthorizer,
    AuthorizationError,
    BudgetLedger,
    classify_action,
)


def budget() -> ResourceBudget:
    return ResourceBudget(
        gpu_hours=10,
        cpu_hours=20,
        storage_gb=100,
        walltime_hours=12,
        max_concurrent_jobs=2,
        max_attempts=3,
        currency_code="CNY",
        money_limit=100,
    )


def policy() -> AutonomyPolicy:
    return AutonomyPolicy(
        default_level=AutonomyLevel.L2,
        permitted_actions=[
            "parse",
            "restart_same_parameters",
            "extend_sampling",
            "change_potential",
        ],
        parameter_bounds={"production_steps": {"minimum": 1000, "maximum": 100000}},
    )


def decision(action: str = "extend_sampling") -> DecisionRecord:
    return DecisionRecord(
        decision_id="decision-1",
        project_id="project-1",
        trigger="MSD has not reached a stable linear window.",
        evidence_refs=["artifacts/msd-summary.json#sha256=abc"],
        candidates=["extend sampling", "mark unresolved"],
        selected_action=action,
        parameter_diff={
            "production_steps": ParameterChange(previous=20000, proposed=40000)
        },
        estimated_cost=ResourceCost(gpu_hours=2, walltime_hours=3),
        permission_level=classify_action(action),
        approval_state=ApprovalState.NOT_REQUIRED,
        stop_conditions=["maximum 100000 production steps"],
    )


@pytest.mark.parametrize(
    ("action", "level"),
    [
        ("parse", AutonomyLevel.L0),
        ("restart_same_parameters", AutonomyLevel.L1),
        ("extend_sampling", AutonomyLevel.L2),
        ("change_potential", AutonomyLevel.L3),
    ],
)
def test_action_classifier_matches_signed_policy(action: str, level: AutonomyLevel) -> None:
    assert classify_action(action) is level


def test_unknown_action_is_rejected() -> None:
    with pytest.raises(AuthorizationError, match="unknown action"):
        classify_action("make_result_look_reasonable")


def test_l2_action_within_contract_and_budget_is_authorized() -> None:
    ledger = BudgetLedger(budget())
    authorizer = ActionAuthorizer(policy(), ledger, ApprovalService())

    assert authorizer.authorize("project-1", decision(), expected_budget_revision=0)
    assert ledger.reserved.gpu_hours == 2


def test_out_of_bound_parameter_change_is_rejected() -> None:
    action = decision()
    action_data = action.model_dump()
    action_data["parameter_diff"] = {
        "production_steps": {"previous": 20000, "proposed": 200000}
    }
    out_of_bounds = DecisionRecord.model_validate(action_data)
    authorizer = ActionAuthorizer(policy(), BudgetLedger(budget()), ApprovalService())

    with pytest.raises(AuthorizationError, match="production_steps"):
        authorizer.authorize("project-1", out_of_bounds, expected_budget_revision=0)


def test_action_above_default_autonomy_requires_user_approval() -> None:
    approvals = ApprovalService()
    authorizer = ActionAuthorizer(policy(), BudgetLedger(budget()), approvals)
    action = decision("change_potential")
    action_data = action.model_dump()
    action_data["parameter_diff"] = {}
    action_data["approval_state"] = ApprovalState.PROPOSED
    proposal = DecisionRecord.model_validate(action_data)

    with pytest.raises(AuthorizationError, match="L3"):
        authorizer.authorize("project-1", proposal, expected_budget_revision=0)

    approvals.approve_action(
        "project-1", proposal.approval_hash(), "researcher", artifact_version=1
    )
    approved_data = deepcopy(proposal.model_dump())
    approved_data["approval_state"] = ApprovalState.APPROVED
    approved = DecisionRecord.model_validate(approved_data)

    assert authorizer.authorize("project-1", approved, expected_budget_revision=0)


def test_permission_label_must_match_deterministic_classifier() -> None:
    action_data = decision().model_dump()
    action_data["permission_level"] = AutonomyLevel.L0
    mislabeled = DecisionRecord.model_validate(action_data)
    authorizer = ActionAuthorizer(policy(), BudgetLedger(budget()), ApprovalService())

    with pytest.raises(AuthorizationError, match="permission"):
        authorizer.authorize("project-1", mislabeled, expected_budget_revision=0)

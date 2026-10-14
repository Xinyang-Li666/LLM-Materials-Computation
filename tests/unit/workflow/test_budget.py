import pytest
from llm_materials.contracts.decision import ResourceCost
from llm_materials.contracts.research import ResourceBudget
from llm_materials.workflow.authorization import (
    BudgetError,
    BudgetLedger,
    RevisionConflict,
)


def budget() -> ResourceBudget:
    return ResourceBudget(
        gpu_hours=4,
        cpu_hours=8,
        storage_gb=20,
        walltime_hours=12,
        max_concurrent_jobs=1,
        max_attempts=2,
        currency_code="CNY",
        money_limit=50,
    )


def test_budget_reservation_and_release_are_versioned() -> None:
    ledger = BudgetLedger(budget())
    cost = ResourceCost(gpu_hours=2, walltime_hours=3)

    assert ledger.reserve("run-1", cost, expected_revision=0) == 1
    assert ledger.release("run-1", expected_revision=1) == 2
    assert ledger.reserved.gpu_hours == 0


def test_concurrent_requests_cannot_spend_same_revision() -> None:
    ledger = BudgetLedger(budget())
    cost = ResourceCost(gpu_hours=3)

    ledger.reserve("run-1", cost, expected_revision=0)
    with pytest.raises(RevisionConflict):
        ledger.reserve("run-2", cost, expected_revision=0)


def test_request_exceeding_remaining_budget_is_rejected() -> None:
    ledger = BudgetLedger(budget())

    with pytest.raises(BudgetError, match="gpu_hours"):
        ledger.reserve("run-1", ResourceCost(gpu_hours=5), expected_revision=0)


def test_cancel_blocks_future_reservations_and_has_priority() -> None:
    ledger = BudgetLedger(budget())
    ledger.reserve("run-active", ResourceCost(gpu_hours=1), expected_revision=0)

    assert ledger.cancel(expected_revision=0) == 2
    with pytest.raises(BudgetError, match="cancelled"):
        ledger.reserve("run-1", ResourceCost(gpu_hours=1), expected_revision=2)

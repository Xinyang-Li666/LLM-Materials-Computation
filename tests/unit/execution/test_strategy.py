from types import SimpleNamespace

import pytest
from llm_materials.execution.models import BatchType
from llm_materials.execution.strategy import (
    ExecutionStrategyRequest,
    ExecutionStrategyUnavailable,
    resolve_execution_strategy,
)
from pydantic import ValidationError


def test_window_keeps_queued_plus_running_limit() -> None:
    request = ExecutionStrategyRequest(max_unfinished=4)
    assert (
        resolve_execution_strategy(SimpleNamespace(batch_type=BatchType.SLURM), request) is request
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"max_unfinished": 0},
        {"max_unfinished": True},
        {"max_unfinished": 2, "max_running": 2},
        {"mode": "scheduler_array", "max_unfinished": 2},
        {"mode": "scheduler_array", "max_running": 2, "max_unfinished": 2},
    ],
)
def test_limits_cannot_be_conflated(kwargs: dict) -> None:
    with pytest.raises(ValidationError):
        ExecutionStrategyRequest(**kwargs)


def test_array_request_keeps_scheduler_semantics() -> None:
    request = ExecutionStrategyRequest(mode="scheduler_array", max_running=4)
    assert (
        resolve_execution_strategy(SimpleNamespace(batch_type=BatchType.SLURM), request) is request
    )


def test_nonvalidated_backend_rejected() -> None:
    with pytest.raises(ExecutionStrategyUnavailable, match="PBS"):
        resolve_execution_strategy(
            SimpleNamespace(batch_type=BatchType.PBS), ExecutionStrategyRequest(max_unfinished=4)
        )

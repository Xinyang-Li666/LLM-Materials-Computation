import pytest
from llm_materials.execution.models import NormalizedExecutionState
from llm_materials.execution.state_map import map_dispatcher_state


@pytest.mark.parametrize(
    ("raw", "expected", "retry_allowed"),
    [
        ("unsubmitted", NormalizedExecutionState.UNSUBMITTED, False),
        ("waiting", NormalizedExecutionState.WAITING, False),
        ("running", NormalizedExecutionState.RUNNING, False),
        ("completing", NormalizedExecutionState.COMPLETING, False),
        ("finished", NormalizedExecutionState.FINISHED, False),
        ("failed", NormalizedExecutionState.FAILED, True),
        ("terminated", NormalizedExecutionState.TERMINATED, True),
        ("unknown", NormalizedExecutionState.NEEDS_ATTENTION, False),
        ("BACKEND_NEW_STATE", NormalizedExecutionState.NEEDS_ATTENTION, False),
    ],
)
def test_dispatcher_state_mapping_preserves_unknown_safety(
    raw: str,
    expected: NormalizedExecutionState,
    retry_allowed: bool,
) -> None:
    mapped = map_dispatcher_state(raw)

    assert mapped.raw_state == raw
    assert mapped.normalized_state is expected
    assert mapped.retry_allowed is retry_allowed

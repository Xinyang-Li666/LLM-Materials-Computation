from __future__ import annotations

import pytest
from llm_materials.analysis.transport import analyze_transport


def test_duplicate_restart_time_ranges_are_rejected():
    from llm_materials.analysis.transport_models import TransportQualification, TransportSeries

    from tests.unit.analysis.test_transport_qualification import setup_data

    s, p, q = setup_data()
    raw = s.model_dump(mode="json")
    raw["contract"].update(segment_id="s2", source_hash="1" * 64)
    second = TransportSeries.model_validate(raw)
    q2 = TransportQualification.model_validate({**q.model_dump(), "source_hash": "1" * 64})
    with pytest.raises(ValueError, match="overlap"):
        analyze_transport((s, second), p, (q, q2))


def test_memory_budget_is_for_all_replicas():
    from llm_materials.analysis.transport_models import TransportAnalysisParameters

    from tests.unit.analysis.test_transport_qualification import setup_data

    s, p, q = setup_data()
    raw = p.model_dump()
    raw["memory_budget_bytes"] = 10
    with pytest.raises(ValueError, match="budget"):
        analyze_transport((s,), TransportAnalysisParameters(**raw), (q,))

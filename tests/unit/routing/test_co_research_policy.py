import pytest
from llm_materials.routing.co_research_policy import CoResearchPolicy


def test_pool_and_strength_boundaries():
    policy = CoResearchPolicy()
    policy.require_selection("research", "gpt-6-astra", "low")
    policy.require_selection("engineer", "gpt-6-luna", "high")
    for role, model, effort in [
        ("research", "gpt-6-luna", "high"),
        ("research", "gpt-6-astra", "max"),
    ]:
        with pytest.raises(ValueError):
            policy.require_selection(role, model, effort)
    assert policy.content_hash == CoResearchPolicy().content_hash

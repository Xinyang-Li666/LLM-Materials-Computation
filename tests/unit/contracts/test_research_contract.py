from copy import deepcopy

import pytest
from llm_materials.contracts.research import ResearchContract
from pydantic import ValidationError


def valid_research_data() -> dict[str, object]:
    return {
        "project_id": "al-diffusion",
        "revision": 1,
        "scientific_goal": "Estimate liquid aluminium self-diffusion at 1000 K.",
        "hypotheses": ["The mean-square displacement reaches a linear regime."],
        "success_criteria": ["Diffusion fit R² is at least 0.98."],
        "material_systems": ["liquid-Al"],
        "structure_plan": {"source": "llm-matgen", "atoms": 256},
        "model_contract_id": "dp-al-v1",
        "studies": [
            {"study_id": "diffusion-1000K", "kind": "diffusion", "protocol": "npt"}
        ],
        "budget": {
            "gpu_hours": 24,
            "cpu_hours": 8,
            "storage_gb": 20,
            "walltime_hours": 36,
            "max_concurrent_jobs": 2,
            "max_attempts": 3,
            "currency_code": "CNY",
            "money_limit": 0,
        },
        "autonomy_policy": {
            "default_level": "L1",
            "permitted_actions": ["render_input", "submit_job", "retry_job"],
            "parameter_bounds": {"temperature_K": {"minimum": 900, "maximum": 1100}},
        },
        "data_policy": {
            "allow_public_metadata": True,
            "allow_public_fulltext": False,
            "allow_user_supplied_documents": True,
        },
        "deliverables": ["diffusion coefficient", "audit report"],
        "unresolved_items": [],
        "content_hash": "a" * 64,
    }


def test_research_contract_accepts_explicit_units_and_unresolved_items() -> None:
    contract = ResearchContract.model_validate(valid_research_data())

    assert contract.budget.gpu_hours == 24
    assert contract.unresolved_items == []
    assert contract.studies[0].kind.value == "diffusion"


def test_research_contract_rejects_missing_required_field() -> None:
    data = valid_research_data()
    del data["scientific_goal"]

    with pytest.raises(ValidationError):
        ResearchContract.model_validate(data)


def test_research_contract_rejects_unknown_fields() -> None:
    data = valid_research_data()
    data["silent_assumption"] = "use any timestep"

    with pytest.raises(ValidationError, match="silent_assumption"):
        ResearchContract.model_validate(data)


def test_resource_budget_rejects_unlabelled_resource_fields() -> None:
    data = deepcopy(valid_research_data())
    data["budget"] = {
        "gpu": 24,
        "cpu": 8,
        "storage": 20,
        "walltime": 36,
        "max_concurrent_jobs": 2,
        "max_attempts": 3,
        "currency_code": "CNY",
        "money_limit": 0,
    }

    with pytest.raises(ValidationError):
        ResearchContract.model_validate(data)


def test_resource_budget_requires_currency_for_monetary_limit() -> None:
    data = deepcopy(valid_research_data())
    budget = data["budget"]
    assert isinstance(budget, dict)
    budget["currency_code"] = None
    budget["money_limit"] = 100

    with pytest.raises(ValidationError, match="currency_code"):
        ResearchContract.model_validate(data)

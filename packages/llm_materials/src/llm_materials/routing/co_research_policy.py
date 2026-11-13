"""Versioned, explicitly bound co-research policy; never evidence of an invocation."""

from typing import Literal

from pydantic import Field, model_validator

from ..contracts.common import StrictContract
from ..workflow.approval import content_hash


class CoResearchPolicy(StrictContract):
    policy_version: int = Field(default=1, ge=1)
    role_models: dict[str, tuple[str, ...]] = Field(
        default_factory=lambda: {
            "gpt-6.1-sol": ("medium", "high"),
            "gpt-6-astra": ("low", "medium", "high"),
            "gpt-6-sol": ("medium", "high"),
            "gpt-6-luna": ("medium", "high"),
        }
    )
    research_pool: tuple[str, ...] = ("gpt-6.1-sol", "gpt-6-astra", "gpt-6-sol")
    default_max_research_calls: int = Field(default=4, ge=2, le=4)
    triggers: tuple[str, ...] = (
        "research_plan",
        "next_direction",
        "scientific_conflict",
        "core_conclusion",
    )
    suggested_pair: tuple[str, str] = ("gpt-6.1-sol", "gpt-6-astra")
    context_budget_chars: int = Field(default=24000, ge=1000, le=200000)

    @model_validator(mode="after")
    def validate_pool(self) -> "CoResearchPolicy":
        if (
            len(set(self.research_pool)) < 2
            or "gpt-6-luna" in self.research_pool
            or not set(self.research_pool).issubset(self.role_models)
        ):
            raise ValueError("research pool needs two supported non-routine models")
        if len(set(self.suggested_pair)) != 2 or not set(self.suggested_pair).issubset(
            self.research_pool
        ):
            raise ValueError("suggested pair must use two different research models")
        if any(
            not efforts or not set(efforts).issubset({"low", "medium", "high"})
            for efforts in self.role_models.values()
        ):
            raise ValueError("invalid pool reasoning efforts")
        return self

    @property
    def content_hash(self) -> str:
        return content_hash(self.model_dump(mode="json"))

    def require_selection(
        self, role: Literal["research", "engineer", "root"], model: str, effort: str
    ) -> None:
        if model not in self.role_models or effort not in self.role_models[model]:
            raise ValueError("MODEL_OR_EFFORT_OUTSIDE_APPROVED_POOL")
        if role == "research" and model not in self.research_pool:
            raise ValueError("MODEL_OUTSIDE_RESEARCH_POOL")

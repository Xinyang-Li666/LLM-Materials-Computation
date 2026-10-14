from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.discussion import (
    DiscussionState,
    DiscussionStore,
    ResearchDimension,
    assess_discussion,
)


def test_discussion_preserves_user_words_and_research_alignment_state() -> None:
    state = DiscussionState(
        project_id="project-1",
        user_messages=("我希望研究 HfCN 的弹性常数。",),
        confirmed_facts={ResearchDimension.TARGET: "研究 HfCN 弹性常数"},
        assumptions=("暂定使用用户提供的 DP 模型",),
        open_questions=("温度范围是什么？",),
        evidence_requests=("请提供 DP 模型使用边界",),
        asked_dimensions=(ResearchDimension.SYSTEM,),
    )

    assert state.user_messages[0].startswith("我希望")
    assert state.assumptions and state.evidence_requests


def test_assessment_asks_only_one_highest_priority_unanswered_question() -> None:
    state = DiscussionState(
        project_id="project-1",
        user_messages=("研究弹性。",),
        confirmed_facts={ResearchDimension.TARGET: "计算弹性常数"},
        assumptions=(),
        open_questions=(),
        evidence_requests=(),
        asked_dimensions=(),
    )

    first = assess_discussion(state)
    answered = state.model_copy(
        update={
            "confirmed_facts": {
                **state.confirmed_facts,
                ResearchDimension.SYSTEM: "HfCN",
            },
            "asked_dimensions": (ResearchDimension.SYSTEM,),
        }
    )
    second = assess_discussion(answered)

    assert len(first.questions) == 1
    assert first.questions[0].dimension is ResearchDimension.SYSTEM
    assert second.questions[0].dimension is ResearchDimension.PROPERTY
    assert second.questions[0].dimension not in answered.confirmed_facts


def test_design_readiness_requires_all_research_dimensions() -> None:
    facts = {dimension: f"confirmed {dimension.value}" for dimension in ResearchDimension}
    complete = DiscussionState(
        project_id="project-1",
        user_messages=("complete brief",),
        confirmed_facts=facts,
        assumptions=(),
        open_questions=(),
        evidence_requests=(),
        asked_dimensions=tuple(ResearchDimension),
    )

    assert assess_discussion(complete).ready_for_design is True
    incomplete = complete.model_copy(
        update={
            "confirmed_facts": {
                key: value
                for key, value in facts.items()
                if key is not ResearchDimension.STOP_CONDITIONS
            }
        }
    )
    assert assess_discussion(incomplete).ready_for_design is False


def test_discussion_state_round_trips_as_authoritative_project_data(tmp_path) -> None:
    state = DiscussionState(
        project_id="project-1",
        user_messages=("用户原话",),
        confirmed_facts={ResearchDimension.TARGET: "弹性常数"},
        assumptions=(),
        open_questions=("材料体系？",),
        evidence_requests=(),
        asked_dimensions=(ResearchDimension.SYSTEM,),
    )
    store = DiscussionStore(StorageLayout(tmp_path))

    path = store.write(state)

    assert path == StorageLayout(tmp_path).discussion_file("project-1")
    assert store.read("project-1") == state

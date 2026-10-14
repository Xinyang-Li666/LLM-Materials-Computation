from __future__ import annotations

import pytest
from llm_materials.codex_bridge import (
    ApprovalIntent,
    CodexBridge,
    CodexRequest,
    IntentKind,
    UserIntent,
)
from llm_materials.contracts.execution import ApprovalStage
from pydantic import ValidationError


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[UserIntent] = []

    def execute(self, intent: UserIntent) -> object:
        self.calls.append(intent)
        return {"handled": intent.kind.value}


@pytest.mark.parametrize("kind", list(IntentKind))
def test_bridge_delegates_every_structured_intent(kind: IntentKind) -> None:
    backend = FakeBackend()
    intent = UserIntent(
        kind=kind,
        project_id="project-1",
        actor=(
            "researcher"
            if kind in {IntentKind.CREATE, IntentKind.UPDATE_RESEARCH_CONTEXT}
            else None
        ),
        message="continue" if kind is IntentKind.RUN_UNTIL_PAUSE else None,
        approval=(
            ApprovalIntent(
                stage=ApprovalStage.DESIGN,
                artifact_version=1,
                artifact_hash="a" * 64,
                actor="researcher",
            )
            if kind is IntentKind.APPROVE
            else None
        ),
    )

    response = CodexBridge(backend).handle(
        CodexRequest(request_id=f"request-{kind.value}", intent=intent)
    )

    assert response.ok is True
    assert response.result == {"handled": kind.value}
    assert backend.calls == [intent]


def test_plain_continue_cannot_construct_an_approval() -> None:
    backend = FakeBackend()
    intent = UserIntent(
        kind=IntentKind.RUN_UNTIL_PAUSE,
        project_id="project-1",
        message="继续",
    )

    CodexBridge(backend).handle(CodexRequest(request_id="request-1", intent=intent))

    assert backend.calls[0].approval is None
    assert backend.calls[0].kind is IntentKind.RUN_UNTIL_PAUSE


def test_approve_requires_stage_version_hash_and_actor() -> None:
    with pytest.raises(ValidationError):
        UserIntent.model_validate(
            {
                "kind": "approve",
                "project_id": "project-1",
                "approval": {"stage": "submission"},
            }
        )


def test_research_context_update_requires_actor() -> None:
    with pytest.raises(ValidationError, match="requires actor"):
        UserIntent(kind=IntentKind.UPDATE_RESEARCH_CONTEXT, project_id="project-1")


def test_bridge_redacts_secrets_credentials_and_private_absolute_paths() -> None:
    class SensitiveBackend:
        def execute(self, intent: UserIntent) -> object:
            return {
                "token": "top-secret",
                "credential": "ssh-secret",
                "model_path": r"D:\private\model.pb",
                "safe": "artifact://reports/final",
            }

    response = CodexBridge(SensitiveBackend()).handle(
        CodexRequest(
            request_id="request-1",
            intent=UserIntent(kind=IntentKind.STATUS, project_id="project-1"),
        )
    )
    rendered = response.model_dump_json()

    assert "top-secret" not in rendered
    assert "ssh-secret" not in rendered
    assert "D:" not in rendered
    assert "artifact://reports/final" in rendered


def test_backend_error_has_stable_code_message_and_next_actions() -> None:
    class BrokenBackend:
        def execute(self, intent: UserIntent) -> object:
            raise RuntimeError("service unavailable")

    response = CodexBridge(BrokenBackend()).handle(
        CodexRequest(
            request_id="request-1",
            intent=UserIntent(kind=IntentKind.STATUS, project_id="project-1"),
        )
    )

    assert response.ok is False
    assert response.error is not None
    assert response.error.code == "BACKEND_ERROR"
    assert response.error.message == "service unavailable"
    assert response.error.next_actions

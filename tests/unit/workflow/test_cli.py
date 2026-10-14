import json
from pathlib import Path

from llm_materials.cli import main
from pytest import CaptureFixture, MonkeyPatch


def invoke(args: list[str], capsys: CaptureFixture[str]) -> tuple[int, dict[str, object]]:
    exit_code = main(args)
    output = capsys.readouterr().out.strip()
    return exit_code, json.loads(output)


def prefix(root: Path) -> list[str]:
    return ["--data-root", str(root)]


def test_project_create_and_status(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    code, created = invoke(
        prefix(tmp_path)
        + ["project", "create", "--project-id", "project-1", "--actor", "researcher"],
        capsys,
    )
    code_status, status = invoke(
        prefix(tmp_path) + ["status", "--project-id", "project-1"], capsys
    )

    assert code == 0
    assert created == {"project_id": "project-1", "revision": 1, "phase": "draft"}
    assert code_status == 0
    assert status == created


def test_illegal_approval_jump_returns_structured_error(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    invoke(
        prefix(tmp_path)
        + ["project", "create", "--project-id", "project-1", "--actor", "researcher"],
        capsys,
    )

    code, result = invoke(
        prefix(tmp_path)
        + [
            "approve",
            "plan",
            "--project-id",
            "project-1",
            "--artifact-hash",
            "b" * 64,
            "--actor",
            "researcher",
        ],
        capsys,
    )

    assert code == 2
    assert result["error"] == "invalid_transition"
    assert "design" in str(result["message"])


def test_three_explicit_gates_reach_ready_state(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    common = prefix(tmp_path)
    invoke(
        common
        + ["project", "create", "--project-id", "project-1", "--actor", "researcher"],
        capsys,
    )
    _, design = invoke(
        common
        + [
            "approve",
            "design",
            "--project-id",
            "project-1",
            "--artifact-hash",
            "a" * 64,
            "--actor",
            "researcher",
        ],
        capsys,
    )
    _, plan = invoke(
        common
        + [
            "approve",
            "plan",
            "--project-id",
            "project-1",
            "--artifact-hash",
            "b" * 64,
            "--actor",
            "researcher",
        ],
        capsys,
    )
    _, started = invoke(
        common + ["start", "--project-id", "project-1", "--actor", "researcher"],
        capsys,
    )

    assert design["revision"] == 2
    assert plan["revision"] == 3
    assert started["project_id"] == "project-1"
    assert started["revision"] == 4
    assert started["phase"] == "ready"
    assert "approval_id" in started


def test_repeat_command_is_idempotent_across_service_instances(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    common = prefix(tmp_path)
    invoke(
        common
        + ["project", "create", "--project-id", "project-1", "--actor", "researcher"],
        capsys,
    )
    command = common + [
        "approve",
        "design",
        "--project-id",
        "project-1",
        "--artifact-hash",
        "a" * 64,
        "--actor",
        "researcher",
    ]

    _, first = invoke(command, capsys)
    _, repeated = invoke(command, capsys)
    _, status = invoke(common + ["status", "--project-id", "project-1"], capsys)

    assert repeated["approval_id"] == first["approval_id"]
    assert status["revision"] == 2


def test_output_does_not_echo_environment_secrets_or_private_content(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_MATERIALS_TOKEN", "top-secret-token")
    monkeypatch.setenv("DP_MODEL_PATH", r"D:\private\model.pb")
    monkeypatch.setenv("USER_PAPER_TEXT", "copyrighted-paper-body")

    _, result = invoke(
        prefix(tmp_path)
        + ["project", "create", "--project-id", "project-1", "--actor", "researcher"],
        capsys,
    )
    rendered = json.dumps(result)

    assert "top-secret-token" not in rendered
    assert "private" not in rendered
    assert "copyrighted-paper-body" not in rendered


def test_agent_subcommand_accepts_one_json_request_and_emits_one_json_response(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    request = json.dumps(
        {
            "request_id": "request-create-1",
            "intent": {
                "kind": "create",
                "project_id": "project-agent",
                "actor": "researcher",
            },
        }
    )

    code, result = invoke(
        prefix(tmp_path) + ["agent", "--request-json", request],
        capsys,
    )

    assert code == 0
    assert result["request_id"] == "request-create-1"
    assert result["ok"] is True
    assert result["result"]["phase"] == "draft"
    assert result["result"]["project_id"] == "project-agent"
    assert result["result"]["revision"] == 1
    assert len(result["result"]["last_event_hash"]) == 64


def test_agent_invalid_request_uses_structured_error_envelope(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    code, result = invoke(
        prefix(tmp_path) + ["agent", "--request-json", '{"request_id":"bad"}'],
        capsys,
    )

    assert code == 2
    assert result["request_id"] == "bad"
    assert result["ok"] is False
    assert result["error"]["code"] == "INVALID_REQUEST"
    assert result["error"]["message"]
    assert result["error"]["next_actions"]


def test_agent_with_explicit_project_root_requires_private_config(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    request = json.dumps(
        {
            "request_id": "needs-config",
            "intent": {
                "kind": "create",
                "project_id": "configured-agent",
                "actor": "researcher",
            },
        }
    )

    code, result = invoke(
        [
            "--data-root",
            str(tmp_path / "data"),
            "--project-root",
            str(tmp_path / "project"),
            "agent",
            "--request-json",
            request,
        ],
        capsys,
    )

    assert code == 2
    assert result["request_id"] == "needs-config"
    assert result["error"]["code"] == "CONFIGURATION_REQUIRED"
    assert ".local/config.json" in result["error"]["next_actions"][0]


def test_agent_discussion_uses_production_runtime_without_model_for_open_question(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    common = prefix(tmp_path)
    invoke(
        common
        + ["project", "create", "--project-id", "project-1", "--actor", "researcher"],
        capsys,
    )
    request = json.dumps(
        {
            "request_id": "request-discuss-1",
            "intent": {
                "kind": "discuss",
                "project_id": "project-1",
                "message": "Study HfC elastic constants.",
                "payload": {"confirmed_facts": {"target": "elastic constants"}},
            },
        }
    )

    code, result = invoke(
        common + ["agent", "--request-json", request],
        capsys,
    )

    assert code == 0
    assert result["ok"] is True
    assert result["result"]["ready_for_design"] is False
    assert len(result["result"]["unresolved_questions"]) == 1

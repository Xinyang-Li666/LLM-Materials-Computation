"""External source is read-only; all adaptations are applied to temporary copies."""

import importlib
import json
import sys
from pathlib import Path

import pytest
from llm_materials.routing.migration import (
    MigrationChange,
    MigrationPreview,
    apply_preview,
    bytes_hash,
)
from llm_materials.routing.planning_client import (
    CodexPlanningArtifactClient,
    FrozenPlanningArtifact,
)
from llm_materials.workflow.approval import content_hash

SOURCE = Path("D:/科研/projects/超高温陶瓷-硼化物/structure_generation/src")


@pytest.fixture
def original_planner(monkeypatch):
    if not (SOURCE / "llm_matgen_tmb2/llm_planner.py").is_file():
        pytest.skip("original boride parser unavailable; external acceptance not verified")
    monkeypatch.syspath_prepend(str(SOURCE))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.delenv("LLM_API_BASE", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    module = importlib.import_module("llm_matgen_tmb2.llm_planner")
    assert Path(module.__file__).resolve().is_relative_to(SOURCE.resolve())
    yield module
    for name in tuple(sys.modules):
        if name.startswith("llm_matgen_tmb2"):
            del sys.modules[name]


def task():
    return dict(
        task_id="fixture-1",
        family="low_mid_o",
        parent_group="hf_crystal",
        parent_path="parent.xyz",
        rng_seed=1,
        metal_substitution_count=0,
        metal_species=[],
        anion_mode="o_only",
        oxygen_count=2,
        carbon_count=0,
        oxidation_template="b_site_substitution",
    )


def artifact(path, module, output):
    inventory, quotas = {"parents": ["parent.xyz"]}, {"low_mid_o": 1}
    prompt = dict(
        instruction="Return only a JSON array of generation tasks.",
        inventory=inventory,
        quotas=quotas,
    )
    schema = dict(type="array", items=module.Task.model_json_schema())
    value = FrozenPlanningArtifact(
        project_id="p",
        evidence_hash="a" * 64,
        input_hash=content_hash(prompt),
        task_schema_ref=content_hash(schema),
        output=output,
        output_hash=content_hash(output),
        discussion_ref="routing/discussions/fixture.json",
    )
    path.write_text(value.model_dump_json(), encoding="utf-8")
    return inventory, quotas


@pytest.mark.parametrize(
    "kind", ["valid", "json", "fields", "quota", "source", "schema", "input", "tamper"]
)
def test_original_parser_without_model_service(tmp_path, original_planner, kind):
    output = json.dumps([task()])
    if kind == "json":
        output = "not JSON"
    if kind == "fields":
        output = json.dumps([{**task(), "metal_species": ["O"]}])
    if kind == "quota":
        output = "[]"
    path = tmp_path / "tasks.json"
    inventory, quotas = artifact(path, original_planner, output)
    if kind in {"schema", "input", "tamper"}:
        data = json.loads(path.read_text(encoding="utf-8"))
        field = {"schema": "task_schema_ref", "input": "input_hash", "tamper": "output_hash"}[kind]
        data[field] = "b" * 64
        path.write_text(json.dumps(data), encoding="utf-8")
    client = CodexPlanningArtifactClient(
        path, project_id="p", evidence_hash=("b" if kind == "source" else "a") * 64
    )
    planner = original_planner.LLMPlanner(client)
    if kind == "valid":
        result = planner.plan(inventory, quotas)
        assert result[0].task_id == "fixture-1"
    else:
        with pytest.raises(original_planner.PlannerError):
            planner.plan(inventory, quotas)


def test_migration_is_idempotent_and_does_not_resume_or_change_research(tmp_path):
    source = tmp_path / "config.txt"
    source.write_text("old", encoding="utf-8")
    preview = MigrationPreview(
        project_id="p",
        policy_hash="a" * 64,
        approval_ref="user-v1",
        prior_state="paused",
        changes=(
            MigrationChange(
                relative_path="config.txt", before_hash=bytes_hash(b"old"), after_text="new"
            ),
        ),
    )
    assert (
        apply_preview(tmp_path, preview, approved_hash=preview.content_hash)["status"] == "applied"
    )
    assert (
        apply_preview(tmp_path, preview, approved_hash=preview.content_hash)["status"]
        == "already_applied"
    )
    assert preview.resume_research is False and preview.scientific_parameters_changed is False
    source.write_text("user edit", encoding="utf-8")
    with pytest.raises(ValueError, match="source changed"):
        apply_preview(tmp_path, preview, approved_hash=preview.content_hash)
    assert source.read_text() == "user edit"


def test_migration_prechecks_all_sources_before_any_write(tmp_path):
    (tmp_path / "a").write_bytes(b"a")
    (tmp_path / "b").write_bytes(b"changed")
    preview = MigrationPreview(
        project_id="p",
        policy_hash="a" * 64,
        approval_ref="user-v1",
        changes=tuple(
            MigrationChange(
                relative_path=name, before_hash=bytes_hash(name.encode()), after_text="new"
            )
            for name in ("a", "b")
        ),
    )
    with pytest.raises(ValueError):
        apply_preview(tmp_path, preview, approved_hash=preview.content_hash)
    assert (tmp_path / "a").read_bytes() == b"a"


def test_shared_policy_inheritance_preserves_old_and_paused_projects(tmp_path):
    from llm_materials.routing.co_research_policy import CoResearchPolicy
    from llm_materials.routing.policy_binding import initialize_policy_sidecar

    defaults = tmp_path / "default.json"
    policy = CoResearchPolicy()
    value = dict(
        policy=policy.model_dump(mode="json"),
        hash=policy.content_hash,
        actor="user",
        approval_ref="fixture",
    )
    defaults.write_text(json.dumps(value))
    sidecar = tmp_path / "old.json"
    assert initialize_policy_sidecar(defaults, sidecar, new_project=False) is None
    first = initialize_policy_sidecar(defaults, sidecar, new_project=True)
    value["policy"]["policy_version"] = 2
    changed = CoResearchPolicy.model_validate(value["policy"])
    value["hash"] = changed.content_hash
    defaults.write_text(json.dumps(value))
    assert initialize_policy_sidecar(defaults, sidecar, new_project=True) == first


def test_actual_generated_boride_patch_in_temporary_copy(tmp_path, monkeypatch):
    import yaml

    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    project_root = Path(__file__).resolve().parents[3]
    preview_path = (
        project_root / "docs/acceptance/2026-11-12-codex-co-research/migration/boride.preview.json"
    )
    preview = MigrationPreview.model_validate_json(preview_path.read_text(encoding="utf-8"))
    preview = preview.model_copy(
        update={"prior_state": "paused"}
    )  # Temporary fixture, not the real project.
    original_root = SOURCE.parents[1]
    for change in preview.changes:
        if change.before_hash is not None:
            source = original_root / change.relative_path
            if not source.is_file():
                pytest.skip("original source is unavailable")
            destination = tmp_path / change.relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
    package = tmp_path / "structure_generation/src/llm_matgen_tmb2"
    (package / "__init__.py").write_text("")
    (package / "task_schema.py").write_bytes(
        (SOURCE / "llm_matgen_tmb2/task_schema.py").read_bytes()
    )
    before_yaml = yaml.safe_load(
        (tmp_path / "structure_generation/configs/generation.yaml").read_text()
    )
    apply_preview(tmp_path, preview, approved_hash=preview.content_hash)
    after_yaml = yaml.safe_load(
        (tmp_path / "structure_generation/configs/generation.yaml").read_text()
    )
    assert {k: v for k, v in before_yaml.items() if k != "llm"} == {
        k: v for k, v in after_yaml.items() if k != "llm"
    }
    monkeypatch.syspath_prepend(str(package.parent))
    module = importlib.import_module("llm_matgen_tmb2.llm_planner")
    try:
        path = tmp_path / "tasks.json"
        inventory, quotas = artifact(path, module, json.dumps([task()]))
        after_yaml["llm"].update(artifact_path=str(path), project_id="p", evidence_hash="a" * 64)
        client = module.planner_client_from_settings(after_yaml)
        assert module.LLMPlanner(client).plan(inventory, quotas)[0].task_id == "fixture-1"
        monkeypatch.delenv("LLM_API_BASE", raising=False)
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        with pytest.raises(module.PlannerError, match="LLM_API_BASE"):
            module.planner_client_from_settings({"llm": {"provider": "openai_compatible"}})
    finally:
        for name in tuple(sys.modules):
            if name.startswith("llm_matgen_tmb2"):
                del sys.modules[name]


def test_actual_shared_patch_codex_credentials_and_new_project_inheritance(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    root = tmp_path / "manager/shared"
    root.mkdir(parents=True)
    repository = Path(__file__).resolve().parents[3]
    preview = MigrationPreview.model_validate_json(
        (
            repository
            / "docs/acceptance/2026-11-12-codex-co-research/migration/shared-config.preview.json"
        ).read_text(encoding="utf-8")
    )
    preview = preview.model_copy(update={"prior_state": "other"})
    shared = Path("D:/科研/projects/自主研究Agent/管理与规范/共享配置")
    for change in preview.changes:
        if change.before_hash is not None:
            source = shared / change.relative_path
            if not source.is_file():
                pytest.skip("shared original source unavailable")
            destination = root / change.relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
    apply_preview(root, preview, approved_hash=preview.content_hash)
    monkeypatch.syspath_prepend(str(root / "scripts"))
    adapter = importlib.import_module("boride_adapter")
    initializer = importlib.import_module("project_init")
    try:
        boride = tmp_path / "boride"
        config = boride / "structure_generation/configs/generation.yaml"
        config.parent.mkdir(parents=True)
        config.write_text(
            "llm:\n  provider: codex_artifact\n  api_base_env: LLM_API_BASE\n"
            "  api_key_env: LLM_API_KEY\nmaterials_project:\n  api_key_env: MP_API_KEY\n"
        )
        monkeypatch.setattr(
            adapter,
            "load_registry",
            lambda _: {"projects": [{"project_id": "boride-potential", "local_root": str(boride)}]},
        )
        resolved_sources = []

        def source_value(_root, source_id, _env):
            resolved_sources.append(source_id)
            return "fixture-mp"

        monkeypatch.setattr(adapter, "_source_value", source_value)
        env, status = adapter.resolve_boride_environment(root, environ={})
        assert resolved_sources == ["materials_project_key"]
        assert set(env) == {"MP_API_KEY"} and status["planning_provider"] == "codex_artifact"
        assert status["api_called"] is False
        profiles = root / "profiles"
        profiles.mkdir()
        (profiles / "profile-v1.json").write_text("{}")
        monkeypatch.setattr(
            initializer,
            "load_registry",
            lambda _: {"projects": [], "active_profile_version": "profile-v1"},
        )
        new_root = tmp_path / "new-study"
        result = initializer.prepare_project(root, "new-study", "new study", new_root)
        assert result["status"] == "local_registered"
        sidecar = new_root / ".local/自主研究Agent/co-research-binding.json"
        assert sidecar.is_file()
        snapshot = json.loads(sidecar.read_text(encoding="utf-8"))
        assert snapshot["policy"]["policy_version"] == 1
        assert initializer._recoverable_directory(root, new_root, "new-study", "new study")
    finally:
        for name in ("boride_adapter", "project_init", "config_resolver"):
            sys.modules.pop(name, None)

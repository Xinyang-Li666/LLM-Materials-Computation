"""Generate unapplied source-bound previews. Never write outside the output directory."""

from __future__ import annotations

import argparse
import difflib
import json
from pathlib import Path

from llm_materials.routing.co_research_policy import CoResearchPolicy
from llm_materials.routing.migration import MigrationChange, MigrationPreview, bytes_hash

PLANNER_ADDITION = '''

def planner_client_from_settings(settings):
    """Codex frozen output by default; API requires an explicit provider choice."""
    from pathlib import Path
    llm = settings.get("llm", {})
    provider = llm.get("provider", "codex_artifact")
    if provider == "codex_artifact":
        from llm_materials.routing.planning_client import CodexPlanningArtifactClient
        return CodexPlanningArtifactClient(Path(llm["artifact_path"]),
            project_id=llm["project_id"], evidence_hash=llm["evidence_hash"])
    if provider == "openai_compatible":
        return openai_compatible_client_from_env(model=llm.get("model", "luna"))
    raise PlannerError("unsupported planning provider; no automatic API fallback")
'''


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError("source revision differs; inspect before generating new migration")
    return text.replace(old, new, 1)


def emit(
    root: Path, output: Path, name: str, replacements: dict[str, str], policy: CoResearchPolicy
) -> None:
    changes, patches = [], []
    for relative, after in replacements.items():
        source = root / relative
        raw = source.read_bytes() if source.exists() else None
        before = raw.decode("utf-8") if raw is not None else ""
        if raw is not None and raw.count(b"\n") == raw.count(b"\r\n"):
            after = after.replace("\r\n", "\n").replace("\n", "\r\n")
        changes.append(
            MigrationChange(
                relative_path=relative,
                before_hash=bytes_hash(raw) if raw is not None else None,
                after_text=after,
            )
        )
        patches.append(
            "".join(
                difflib.unified_diff(
                    before.splitlines(True),
                    after.splitlines(True),
                    fromfile="a/" + relative,
                    tofile="b/" + relative,
                )
            )
        )
    preview = MigrationPreview(
        project_id="boride-potential" if name == "boride" else name,
        policy_hash=policy.content_hash,
        approval_ref="2026-11-12-software-preview-not-external-application-approval",
        changes=tuple(changes),
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / f"{name}.preview.json").write_text(
        preview.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    (output / f"{name}.patch").write_text("".join(patches), encoding="utf-8", newline="")


def generate(boride: Path, shared: Path, output: Path) -> None:
    policy = CoResearchPolicy()
    snapshot = (
        json.dumps(
            dict(
                policy=policy.model_dump(mode="json"),
                hash=policy.content_hash,
                actor="user",
                approval_ref="2026-11-12-approved-co-research-design",
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    planner = "structure_generation/src/llm_matgen_tmb2/llm_planner.py"
    yaml_path = "structure_generation/configs/generation.yaml"
    yaml = (boride / yaml_path).read_text(encoding="utf-8")
    yaml = replace_once(
        yaml,
        "  provider: openai_compatible",
        """  provider: codex_artifact
  artifact_path: structure_generation/planning/codex-tasks.json
  project_id: boride-potential
  evidence_hash: REPLACE_WITH_CURRENT_EVIDENCE_HASH""",
    )
    emit(
        boride,
        output,
        "boride",
        {
            planner: (boride / planner).read_text(encoding="utf-8") + PLANNER_ADDITION,
            yaml_path: yaml,
            ".local/自主研究Agent/co-research-binding.json": snapshot,
        },
        policy,
    )
    adapter_path = "scripts/boride_adapter.py"
    adapter = (shared / adapter_path).read_text(encoding="utf-8")
    adapter = replace_once(
        adapter,
        "    source_env = dict(os.environ if environ is None else environ)",
        """    provider = settings.get("llm", {}).get("provider", "openai_compatible")
    if provider not in {"codex_artifact", "openai_compatible"}:
        raise ConfigurationError("unsupported_boride_provider")
    needed_sources = (SOURCE_IDS if provider == "openai_compatible"
                      else {"MP_API_KEY": SOURCE_IDS["MP_API_KEY"]})
    source_env = dict(os.environ if environ is None else environ)""",
    )
    adapter = replace_once(
        adapter,
        "for name, source_id in SOURCE_IDS.items()",
        "for name, source_id in needed_sources.items()",
    )
    adapter = replace_once(
        adapter,
        '"source_ids": SOURCE_IDS.copy()',
        '"source_ids": needed_sources.copy(), "planning_provider": provider',
    )
    resolver_path = "scripts/config_resolver.py"
    resolver = (shared / resolver_path).read_text(encoding="utf-8")
    resolver = replace_once(
        resolver,
        '    return {"project_id": project_id, "profile_version": version, "native_config": base',
        """    from llm_materials.routing.policy_binding import read_policy_snapshot
    sidecar = binding_path.parent / "co-research-binding.json"
    co_policy = read_policy_snapshot(sidecar) if sidecar.is_file() else None
    return {"co_research_policy": co_policy, "project_id": project_id,
            "profile_version": version, "native_config": base""",
    )
    init_path = "scripts/project_init.py"
    initializer = (shared / init_path).read_text(encoding="utf-8")
    initializer = replace_once(
        initializer,
        'Path(".local/自主研究Agent/binding.json"),',
        'Path(".local/自主研究Agent/binding.json"), '
        'Path(".local/自主研究Agent/co-research-binding.json"), '
        'Path(".local/自主研究Agent/co-research-binding.lock"),',
    )
    initializer = replace_once(
        initializer,
        '        template_values = {"display_name": display_name,',
        """        from llm_materials.routing.policy_binding import initialize_policy_sidecar
        initialize_policy_sidecar(root / "co-research-default.json",
            binding.parent / "co-research-binding.json", new_project=not recovering)
        template_values = {"display_name": display_name,""",
    )
    emit(
        shared,
        output,
        "shared-config",
        {
            adapter_path: adapter,
            resolver_path: resolver,
            init_path: initializer,
            "co-research-default.json": snapshot,
        },
        policy,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boride", type=Path, required=True)
    parser.add_argument("--shared", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    generate(args.boride, args.shared, args.output)

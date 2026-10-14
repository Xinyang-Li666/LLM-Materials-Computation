import hashlib
import json
import tomllib
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).parents[3]
SNAPSHOT = ROOT / "packages" / "llm_matgen"
INTEGRATION_ADDITIONS = {"INTEGRATION.md", "INTEGRATION.sha256.json", "llm_matgen/_integration_source.json",
    "tests/test_generators/test_host_retaining_solution.py"}
SYNCHRONIZED_FILES = {
    "docs/superpowers/specs/2026-09-07-near-orthogonal-surface-cell-design.md",
    "llm_matgen/io/exporters.py",
    "llm_matgen/io/readers.py",
    "pyproject.toml",
    "README.md",
    "tests/test_exporters.py",
    "llm_matgen/generators/solid_solution.py",
    "tests/test_services/test_generation.py",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_entries(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, relative = line.split("  ", maxsplit=1)
        entries[relative] = digest
    return entries


def test_upstream_package_version_is_pinned() -> None:
    package = import_module("llm_matgen")

    assert package.__version__ == "0.2.0"


def test_upstream_source_record_matches_release() -> None:
    metadata = tomllib.loads((SNAPSHOT / "UPSTREAM.toml").read_text(encoding="utf-8"))
    upstream = metadata["upstream"]

    assert upstream["repository"] == "https://github.com/Xinyang-Li666/LLM-MatGen"
    assert upstream["tag"] == "v0.2.0"
    assert upstream["commit"] == "cfb86d49537f5f9aaebe1856c527a901cf780f25"
    assert upstream["license"] == "MIT"
    assert upstream["imported_at"] == "2026-09-09"
    assert upstream["file_manifest"] == "UPSTREAM.sha256"
    assert upstream["file_manifest_sha256"] == _sha256(SNAPSHOT / "UPSTREAM.sha256")


def test_file_hash_manifest_covers_the_immutable_snapshot() -> None:
    manifest = _manifest_entries(SNAPSHOT / "UPSTREAM.sha256")
    actual_paths = {
        path.relative_to(SNAPSHOT).as_posix()
        for path in SNAPSHOT.rglob("*")
        if path.is_file()
        and not any(part in {"__pycache__", ".pytest_cache", "build", "dist"}
                    or part.endswith(".egg-info") for part in path.relative_to(SNAPSHOT).parts)
        and path.name not in {"UPSTREAM.toml", "UPSTREAM.sha256"}
    }

    assert actual_paths - set(manifest) == INTEGRATION_ADDITIONS
    assert set(manifest) - actual_paths == set()
    for relative, digest in manifest.items():
        if relative not in SYNCHRONIZED_FILES:
            assert _sha256(SNAPSHOT / relative) == digest
    assert {
        relative
        for relative in SYNCHRONIZED_FILES
        if _sha256(SNAPSHOT / relative) != manifest[relative]
    } == SYNCHRONIZED_FILES
    assert _sha256(SNAPSHOT / "llm_matgen/io/exporters.py") == (
        "9ec53ae95ae60c8f6d304e63d676f310fe29c30ce8b009b76d70b763286dcb46"
    )


def test_upstream_license_is_preserved() -> None:
    license_text = (SNAPSHOT / "LICENSE").read_text(encoding="utf-8")

    assert "MIT License" in license_text
    assert "LLM-MatGen contributors" in license_text


def test_integration_changes_have_separate_hashes():
    record = json.loads((SNAPSHOT / "INTEGRATION.sha256.json").read_text(encoding="utf-8"))
    expected = SYNCHRONIZED_FILES | (INTEGRATION_ADDITIONS - {"INTEGRATION.sha256.json"})
    assert set(record) == expected
    assert all(_sha256(SNAPSHOT / name) == digest for name, digest in record.items())

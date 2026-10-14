from pathlib import Path

import pytest
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import (
    ArtifactConflictError,
    CheckOutcome,
    ResearchArtifactStore,
    ResearchArtifactType,
)


def test_artifacts_are_versioned_hashed_and_immutable(tmp_path: Path) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))

    first = store.write(
        "project-1",
        ResearchArtifactType.DESIGN,
        1,
        {"objective": "elastic constants", "system": "HfCN"},
    )
    repeated = store.write(
        "project-1",
        ResearchArtifactType.DESIGN,
        1,
        {"system": "HfCN", "objective": "elastic constants"},
    )
    second = store.write(
        "project-1",
        ResearchArtifactType.DESIGN,
        2,
        {"objective": "elastic constants", "system": "HfCN", "temperature": "300 K"},
    )

    assert repeated == first
    assert first.content_hash != second.content_hash
    assert first.path.is_file() and second.path.is_file()
    assert first.path.read_bytes() != second.path.read_bytes()


def test_same_version_different_content_conflicts(tmp_path: Path) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    store.write("project-1", ResearchArtifactType.PLAN, 1, {"steps": ["prepare"]})

    with pytest.raises(ArtifactConflictError):
        store.write("project-1", ResearchArtifactType.PLAN, 1, {"steps": ["submit"]})


def test_cross_project_paths_and_interrupted_replaces_are_safe(tmp_path: Path) -> None:
    layout = StorageLayout(tmp_path)
    with pytest.raises(ValueError):
        ResearchArtifactStore(layout).write(
            "../other",
            ResearchArtifactType.DESIGN,
            1,
            {"objective": "escape"},
        )

    def fail_replace(source: Path, target: Path) -> None:
        del source, target
        raise OSError("interrupted")

    store = ResearchArtifactStore(layout, replacer=fail_replace)
    with pytest.raises(OSError, match="interrupted"):
        store.write(
            "project-1",
            ResearchArtifactType.DESIGN,
            1,
            {"objective": "elastic"},
        )
    assert not layout.artifact_file(
        "project-1", ResearchArtifactType.DESIGN.value, 1
    ).exists()
    assert not list(tmp_path.rglob("*.tmp"))


def test_check_receipt_reuses_unchanged_evidence_and_rechecks_only_dependencies(
    tmp_path: Path,
) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    calls = 0

    def check() -> CheckOutcome:
        nonlocal calls
        calls += 1
        return CheckOutcome(
            status="passed",
            evidence_refs=("artifact://input/static-report",),
        )

    first = store.run_check_once(
        "project-1",
        "elastic-input",
        dependency_hashes={"input": "a" * 64},
        checker_version="v1",
        checker=check,
    )
    repeated = store.run_check_once(
        "project-1",
        "elastic-input",
        dependency_hashes={"input": "a" * 64},
        checker_version="v1",
        checker=check,
    )
    changed = store.run_check_once(
        "project-1",
        "elastic-input",
        dependency_hashes={"input": "b" * 64},
        checker_version="v1",
        checker=check,
    )
    upgraded = store.run_check_once(
        "project-1",
        "elastic-input",
        dependency_hashes={"input": "b" * 64},
        checker_version="v2",
        checker=check,
    )

    assert calls == 3
    assert first == repeated
    assert first.check_id != changed.check_id != upgraded.check_id
    assert first.checked_at == repeated.checked_at


def test_missing_check_evidence_only_rechecks_affected_receipt(tmp_path: Path) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    calls = 0
    available = {"artifact://input/static-report": True}

    def check() -> CheckOutcome:
        nonlocal calls
        calls += 1
        return CheckOutcome(status="passed", evidence_refs=("artifact://input/static-report",))

    options = {
        "dependency_hashes": {"input": "a" * 64},
        "checker_version": "v1",
        "checker": check,
        "evidence_available": lambda ref: available[ref],
    }
    first = store.run_check_once("project-1", "elastic-input", **options)
    store.run_check_once("project-1", "elastic-input", **options)
    available["artifact://input/static-report"] = False
    second = store.run_check_once("project-1", "elastic-input", **options)
    assert calls == 2
    assert second.check_id == first.check_id
    assert second.checked_at >= first.checked_at
    assert second.invalidation_reason == "evidence_missing"
    assert len(list((tmp_path / "projects" / "project-1").rglob("v*.json"))) == 2


def test_latest_check_uses_storage_version_and_latest_failure_dominates(tmp_path: Path) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    dependency_hashes = {"environment_identity": "a" * 64}
    passed = store.run_check_once(
        "project-1",
        "md-environment-node",
        dependency_hashes=dependency_hashes,
        checker_version="v1",
        checker=lambda: CheckOutcome(
            status="passed", evidence_refs=("artifact://attempt-1/log#sha256=" + "b" * 64,)
        ),
    )
    failed = store.run_check_once(
        "project-1",
        "md-environment-node",
        dependency_hashes=dependency_hashes,
        checker_version="v1",
        checker=lambda: CheckOutcome(status="failed", failure_codes=("NODE_CHECK_FAILED",)),
        evidence_available=lambda _ref: False,
    )

    assert failed.check_id == passed.check_id
    assert store.read_latest_check("project-1", passed.check_id) == failed


def test_environment_index_reuses_receipt_across_projects_without_approval_data(
    tmp_path: Path,
) -> None:
    store = ResearchArtifactStore(StorageLayout(tmp_path))
    identity_hash = "a" * 64
    receipt = store.run_check_once(
        "source-project",
        "md-environment-node",
        dependency_hashes={"environment_identity": identity_hash},
        checker_version="v1",
        checker=lambda: CheckOutcome(
            status="passed", evidence_refs=("artifact://attempt-1/log#sha256=" + "b" * 64,)
        ),
    )
    store.register_environment_check("source-project", receipt)

    assert store.read_environment_check(identity_hash) == receipt
    assert not (tmp_path / "projects" / "consumer-project").exists()


def test_corrupt_environment_index_fails_closed(tmp_path: Path) -> None:
    import pytest

    store = ResearchArtifactStore(StorageLayout(tmp_path))
    index = tmp_path / ".llm-materials" / "environment-checks" / "index.json"
    index.parent.mkdir(parents=True)
    index.write_text("{broken", encoding="utf-8")

    with pytest.raises(ArtifactConflictError, match="index is corrupt"):
        store.read_environment_check("a" * 64)

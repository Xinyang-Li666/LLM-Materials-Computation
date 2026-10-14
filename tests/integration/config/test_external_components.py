from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from llm_materials.config.components import (
    ComponentBindingError,
    assess_llm_matgen_lammps_export,
    llm_matgen_exporter_digest,
    validate_llm_matgen_binding,
)
from llm_materials.config.models import LocalConfig


def _config(root: Path) -> LocalConfig:
    base = LocalConfig()
    component = base.components.llm_matgen.model_copy(
        update={"mode": "external", "root": root}
    )
    return base.model_copy(
        update={
            "components": base.components.model_copy(
                update={"llm_matgen": component}
            )
        }
    )


def _external_package(root: Path, *, version: str = "0.2.0") -> None:
    package = root / "llm_matgen"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        "[project]\nname = \"llm-matgen\"\n" f"version = \"{version}\"\n",
        encoding="utf-8",
    )


def test_valid_external_llm_matgen_binding(tmp_path: Path) -> None:
    root = tmp_path / "LLM-MatGen"
    _external_package(root)

    binding = validate_llm_matgen_binding(_config(root))

    assert binding.name == "llm-matgen"
    assert binding.version == "0.2.0"
    assert binding.capability_status == "available"
    assert binding.root == root.resolve()
    assert str(root.resolve()) not in binding.public_identity().model_dump_json()


def test_integrated_binding_rejects_same_name_distribution_from_other_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    from llm_materials.config import components

    real_entry = (
        Path(__file__).parents[3] / "packages" / "llm_matgen" / "llm_matgen" / "__init__.py"
    )
    wrong_entry = tmp_path / "llm_matgen" / "__init__.py"

    class OtherDistribution:
        version = "0.2.0"
        files = [Path("llm_matgen/__init__.py")]

        def locate_file(self, _item: object) -> Path:
            return wrong_entry

        def read_text(self, _name: str) -> None:
            return None

    monkeypatch.setattr(
        components.importlib.util,
        "find_spec",
        lambda _name: SimpleNamespace(origin=str(real_entry)),
    )
    monkeypatch.setattr(
        components.importlib.metadata, "distribution", lambda _name: OtherDistribution()
    )
    with pytest.raises(ComponentBindingError, match="LLM_MATGEN_SOURCE_MISMATCH"):
        validate_llm_matgen_binding(LocalConfig())


@pytest.mark.parametrize("missing", ["root", "pyproject", "package"])
def test_invalid_external_layout_pauses(tmp_path: Path, missing: str) -> None:
    root = tmp_path / "LLM-MatGen"
    if missing != "root":
        _external_package(root)
    if missing == "pyproject":
        (root / "pyproject.toml").unlink()
    if missing == "package":
        (root / "llm_matgen" / "__init__.py").unlink()

    with pytest.raises(ComponentBindingError, match="LLM_MATGEN_UNAVAILABLE"):
        validate_llm_matgen_binding(_config(root))


def test_incompatible_external_version_pauses(tmp_path: Path) -> None:
    root = tmp_path / "LLM-MatGen"
    _external_package(root, version="0.1.9")

    with pytest.raises(ComponentBindingError, match="LLM_MATGEN_INCOMPATIBLE"):
        validate_llm_matgen_binding(_config(root))


def test_vendored_legacy_copy_is_never_an_implicit_fallback() -> None:
    project_root = Path(__file__).parents[3]
    vendored = project_root / "packages" / "llm_matgen"

    with pytest.raises(ComponentBindingError, match="LLM_MATGEN_VENDORED_FORBIDDEN"):
        validate_llm_matgen_binding(_config(vendored), project_root=project_root)


def test_task_capabilities_report_old_exporter_gap_despite_supported_version(
    tmp_path: Path,
) -> None:
    root = tmp_path / "old-external"
    _external_package(root)
    io = root / "llm_matgen" / "io"
    io.mkdir()
    (io / "exporters.py").write_text(
        "class ExportOptions:\n"
        "    lammps_atom_style: str = 'charge'\n"
        "class StructureExporter:\n"
        "    pass\n",
        encoding="utf-8",
    )
    binding = validate_llm_matgen_binding(_config(root))

    findings = assess_llm_matgen_lammps_export(
        binding,
        required_features=("triclinic_cell", "explicit_full_type_map"),
    )

    assert {item.capability: item.status for item in findings} == {
        "triclinic_cell": "unavailable",
        "explicit_full_type_map": "unavailable",
    }
    assert all(item.implemented and not item.bound for item in findings)
    assert all(str(root) not in item.model_dump_json() for item in findings)


def test_api_surface_is_not_mistaken_for_task_validation(tmp_path: Path) -> None:
    root = tmp_path / "new-external"
    _external_package(root)
    io = root / "llm_matgen" / "io"
    io.mkdir()
    (io / "exporters.py").write_text(
        "class ExportOptions:\n"
        "    lammps_type_map: dict[int, str] | None = None\n"
        "class StructureExporter:\n"
        "    def _write_lammps_data(self, structure, path, requested_type_map=None):\n"
        "        generated = LammpsData.from_structure(structure)\n"
        "        return {'cell_kind': 'triclinic' if generated.box.tilt else 'orthogonal'}\n",
        encoding="utf-8",
    )
    binding = validate_llm_matgen_binding(_config(root))

    findings = assess_llm_matgen_lammps_export(
        binding,
        required_features=("triclinic_cell", "explicit_full_type_map"),
    )

    assert {item.capability: item.status for item in findings} == {
        "triclinic_cell": "needs_validation",
        "explicit_full_type_map": "needs_validation",
    }
    assert all(item.bound and item.validation_level == "api" for item in findings)


def test_component_reader_change_invalidates_round_trip_receipt(tmp_path: Path) -> None:
    from llm_materials.matgen.models import ArtifactRef

    root = tmp_path / "actual-component"
    _external_package(root)
    io = root / "llm_matgen" / "io"
    io.mkdir()
    (io / "exporters.py").write_text(
        "class ExportOptions:\n    lammps_type_map: dict | None = None\n"
        "class StructureExporter:\n"
        "    def write(self, requested_type_map):\n"
        "        return LammpsData.from_structure(None).box.tilt\n", encoding="utf-8"
    )
    reader = io / "readers.py"
    reader.write_text("# reader v1\n", encoding="utf-8")
    binding = validate_llm_matgen_binding(_config(root))
    artifact = ArtifactRef(artifact_id="test", ref="test.data", format="lammps-data",
        sha256="a" * 64, metadata={
            "capability_component_digest": llm_matgen_exporter_digest(binding),
            "validated_capabilities": ["triclinic_cell"],
            "round_trip_reader": "pymatgen.io.lammps.data.LammpsData",
            "round_trip_checks": ["lattice_metric", "periodic_coordinates",
                                  "atom_types", "full_mass_table"],
        })
    assert assess_llm_matgen_lammps_export(binding, required_features=("triclinic_cell",),
        validated_export=artifact)[0].status == "ready"
    reader.write_text("# reader v2\n", encoding="utf-8")
    assert assess_llm_matgen_lammps_export(binding, required_features=("triclinic_cell",),
        validated_export=artifact)[0].status == "needs_validation"

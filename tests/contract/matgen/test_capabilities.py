from importlib import import_module
from pathlib import Path

from llm_materials.config.components import ExternalComponentBinding
from llm_materials.matgen.capabilities import describe_capabilities, detect_capabilities


def probe_with(available: set[str]):
    return lambda module: module in available


def test_all_declared_capabilities_can_be_reported_available() -> None:
    available = {
        "pymatgen",
        "mp_api",
        "numpy",
        "scipy",
        "ase",
        "pydantic",
        "platformdirs",
        "sqsgenerator",
        "sklearn",
        "dscribe",
        "mcp",
    }

    capabilities = detect_capabilities(probe=probe_with(available))

    assert capabilities.version == "0.2.0"
    assert capabilities.commit == "cfb86d49537f5f9aaebe1856c527a901cf780f25"
    assert len(capabilities.generators) == 10
    assert all(feature.available for feature in capabilities.optional_features.values())
    assert capabilities.unavailable_reasons == []


def test_missing_optional_dependencies_have_specific_non_fallback_reasons() -> None:
    core = {"pymatgen", "mp_api", "numpy", "scipy", "ase", "pydantic", "platformdirs"}

    capabilities = detect_capabilities(probe=probe_with(core))

    assert capabilities.optional_features["core"].available
    assert not capabilities.optional_features["sqs"].available
    assert "sqsgenerator" in capabilities.optional_features["sqs"].reason
    assert not capabilities.optional_features["soap-fps"].available
    assert "dscribe" in capabilities.optional_features["soap-fps"].reason
    assert not capabilities.optional_features["mcp"].available
    assert "pip install" in capabilities.optional_features["mcp"].install_hint
    assert "soap-fps" in capabilities.unavailable_reasons


def test_rdf_fps_does_not_depend_on_soap() -> None:
    available = {
        "pymatgen",
        "mp_api",
        "numpy",
        "scipy",
        "ase",
        "pydantic",
        "platformdirs",
        "sklearn",
    }

    capabilities = detect_capabilities(probe=probe_with(available))

    assert capabilities.optional_features["rdf-fps"].available
    assert not capabilities.optional_features["soap-fps"].available


def test_catalog_uses_actual_registry_and_loads_only_selected_schema() -> None:
    package = import_module("llm_matgen")
    root = Path(package.__file__ or "").resolve().parent.parent
    binding = ExternalComponentBinding(
        name="llm-matgen", root=root, version="0.2.0",
        capabilities=("structure_generation",),
    )

    catalog = describe_capabilities(binding)
    names = {entry["name"] for entry in catalog["generators"]}
    assert {"vacancy", "interface", "adsorption"} <= names
    assert all("parameters_schema" not in entry for entry in catalog["generators"])
    assert catalog["component_identity"]["version"] == binding.version

    interface = describe_capabilities(binding, generator="interface")
    assert [item["role"] for item in interface["inputs"]] == ["film", "substrate"]
    assert "properties" in interface["parameters_schema"]

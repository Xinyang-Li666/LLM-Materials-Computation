from importlib import import_module


def test_internal_packages_are_importable() -> None:
    llm_materials = import_module("llm_materials")
    scientific_reasoning = import_module("scientific_reasoning")

    assert llm_materials.__version__ == "0.1.0"
    assert scientific_reasoning.__version__ == "0.1.0"

from __future__ import annotations

from types import SimpleNamespace

import pytest
from llm_materials.matgen.elastic_mp import (
    ElasticMPRecord,
    ElasticMPSource,
    ElasticMPTarget,
    MPElasticReference,
    compare_mp_elastic_reference,
)


class FakeCollector:
    def __init__(self, documents):  # type: ignore[no-untyped-def]
        self.documents = documents
        self.queries: list[str] = []

    def execute(self, operation):  # type: ignore[no-untyped-def]
        source = self

        class Summary:
            def search(self, *, formula, **kwargs):  # type: ignore[no-untyped-def]
                del kwargs
                source.queries.append(formula)
                return source.documents.get(formula, [])

        client = SimpleNamespace(materials=SimpleNamespace(summary=Summary()))
        return operation(client)


def doc(material_id, composition, hull, structure):  # type: ignore[no-untyped-def]
    return SimpleNamespace(
        material_id=material_id,
        composition_reduced=composition,
        energy_above_hull=hull,
        structure=structure,
    )


def _targets():  # type: ignore[no-untyped-def]
    return (
        ElasticMPTarget(material_key="al", formula="Al", composition={"Al": 1.0}),
        ElasticMPTarget(material_key="al2cu", formula="Al2Cu", composition={"Al": 2, "Cu": 1}),
        ElasticMPTarget(material_key="mg", formula="Mg", composition={"Mg": 1.0}),
    )


def test_collects_exact_compositions_and_selects_unique_hull_minimum() -> None:
    collector = FakeCollector(
        {
            "Al": [
                doc("mp-al-high", {"Al": 1}, 0.02, "al-high"),
                doc("mp-al", {"Al": 1}, 0.0, "al"),
            ],
            "Al2Cu": [
                doc("mp-wrong", {"Al": 1, "Cu": 2}, 0.0, "wrong"),
                doc("mp-al2cu", {"Al": 2, "Cu": 1}, 0.001, "al2cu"),
            ],
            "Mg": [doc("mp-mg", {"Mg": 2}, 0.0, "mg")],
        }
    )
    hashes = {"al": "a" * 64, "al2cu": "b" * 64, "mg": "c" * 64}
    source = ElasticMPSource(collector, structure_hasher=lambda value: hashes[value])

    records = source.collect(_targets())

    assert collector.queries == ["Al", "Al2Cu", "Mg"]
    assert [item.material_key for item in records] == ["al", "al2cu", "mg"]
    assert [item.material_id for item in records] == ["mp-al", "mp-al2cu", "mp-mg"]
    assert records[1].formula == "Al2Cu"


def test_equal_ground_state_candidates_are_rejected_as_ambiguous() -> None:
    collector = FakeCollector(
        {
            "Al": [doc("mp-al-1", {"Al": 1}, 0.0, "a1"), doc("mp-al-2", {"Al": 2}, 0.0, "a2")],
            "Al2Cu": [doc("mp-al2cu", {"Al": 2, "Cu": 1}, 0.0, "c")],
            "Mg": [doc("mp-mg", {"Mg": 1}, 0.0, "m")],
        }
    )
    source = ElasticMPSource(collector, structure_hasher=lambda value: "a" * 64)

    with pytest.raises(ValueError, match="ambiguous.*Al"):
        source.collect(_targets())


def test_missing_exact_composition_is_rejected_without_query_relaxation() -> None:
    collector = FakeCollector(
        {
            "Al": [doc("mp-al", {"Al": 1}, 0.0, "a")],
            "Al2Cu": [doc("mp-alcu", {"Al": 1, "Cu": 1}, 0.0, "c")],
            "Mg": [doc("mp-mg", {"Mg": 1}, 0.0, "m")],
        }
    )
    source = ElasticMPSource(collector, structure_hasher=lambda value: "a" * 64)

    with pytest.raises(ValueError, match="no exact.*Al2Cu"):
        source.collect(_targets())
    assert collector.queries == ["Al", "Al2Cu"]


def test_explicit_targets_support_other_materials_and_phase_selection() -> None:
    cubic = doc("mp-fe", {"Fe": 1}, 0, "fe")
    cubic.symmetry = {"crystal_system": "cubic"}
    collector = FakeCollector({"Fe": [cubic], "Si": [doc("mp-si", {"Si": 2}, 0, "si")]})
    source = ElasticMPSource(collector, structure_hasher=lambda value: "a" * 64)
    targets = (
        ElasticMPTarget(material_key="silicon", formula="Si", composition={"Si": 1}),
        ElasticMPTarget(
            material_key="iron",
            formula="Fe",
            composition={"Fe": 1},
            material_id="mp-fe",
            crystal_system="cubic",
        ),
    )
    assert [item.material_key for item in source.collect(targets)] == ["iron", "silicon"]
    assert collector.queries == ["Fe", "Si"]
    with pytest.raises(ValueError, match="unique"):
        source.collect((targets[0], targets[0]))
    with pytest.raises(ValueError, match="unique"):
        source.collect(())
    with pytest.raises(ValueError, match="no exact"):
        source.collect((targets[1].model_copy(update={"crystal_system": "hexagonal"}),))


def test_mp_numeric_reference_requires_matching_identity_and_quality() -> None:
    structure = ElasticMPRecord(
        material_key="al",
        material_id="mp-al",
        formula="Al",
        composition={"Al": 1.0},
        crystal_system="cubic",
        theoretical=True,
        energy_above_hull_eV_per_atom=0.0,
        structure_hash="a" * 64,
        structure="structure",
    )
    reference = MPElasticReference(
        material_id="mp-al",
        composition={"Al": 1.0},
        crystal_system="cubic",
        method="DFT-PBE",
        temperature_K=0.0,
        pressure_GPa=0.0,
        value_GPa=80.0,
        quality="reviewed",
        source_ref="mp://elastic/mp-al",
    )

    comparable = compare_mp_elastic_reference(
        structure,
        reference,
        approved_reference_method="DFT-PBE",
        crystal_system="cubic",
        temperature_K=0.0,
        pressure_GPa=0.0,
        computed_value_GPa=88.0,
    )
    assert comparable.status == "comparable"
    assert comparable.relative_error_percent == pytest.approx(10.0)

    for update in (
        {"material_id": "mp-other"},
        {"composition": {"Al": 1.0, "Cu": 1.0}},
        {"crystal_system": "hexagonal"},
        {"method": "DFT-PBE+U"},
        {"quality": "warning"},
        {"temperature_K": 300.0},
        {"pressure_GPa": 1.0},
    ):
        downgraded = compare_mp_elastic_reference(
            structure,
            reference.model_copy(update=update),
            approved_reference_method="DFT-PBE",
            crystal_system="cubic",
            temperature_K=0.0,
            pressure_GPa=0.0,
            computed_value_GPa=88.0,
        )
        assert downgraded.status == "context_only"
        assert downgraded.relative_error_percent is None

    unavailable = compare_mp_elastic_reference(
        structure,
        None,
        approved_reference_method="DFT-PBE",
        crystal_system="cubic",
        temperature_K=0.0,
        pressure_GPa=0.0,
        computed_value_GPa=88.0,
    )
    assert unavailable.status == "unavailable"
    assert unavailable.relative_error_percent is None

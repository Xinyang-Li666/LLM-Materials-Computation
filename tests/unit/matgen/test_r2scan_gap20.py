from __future__ import annotations

import io
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from llm_materials.matgen import r2scan_gap20

MEMBER = "DS_sz9me9r61581_0/co/co_0.extxyz"


def _frame(symbols: list[str], *, energy: float) -> str:
    atoms = "\n".join(
        f"{symbol} {index:.1f} 0 0 {index + 0.1:.1f} 0 0"
        for index, symbol in enumerate(symbols)
    )
    return (
        f"{len(symbols)}\n"
        f'Lattice="8 0 0 0 8 0 0 0 8" '
        'Properties=species:S:1:pos:R:3:forces:R:3 '
        f"energy={energy} pbc=\"T T T\"\n{atoms}\n"
    )


def _archive(path: Path) -> Path:
    payload = (
        _frame(["C", "C"], energy=-1.0)
        + _frame(["C"] * 65, energy=-2.0)
        + _frame(["C", "O"], energy=-3.0)
    ).encode()
    with tarfile.open(path, "w:gz") as handle:
        info = tarfile.TarInfo(MEMBER)
        info.size = len(payload)
        handle.addfile(info, io.BytesIO(payload))
    return path


def test_inventory_filters_pure_carbon_and_atom_limit(tmp_path: Path) -> None:
    inventory = r2scan_gap20.inventory_gap20_archive(
        _archive(tmp_path / "gap20.tar.gz"), MEMBER
    )

    assert inventory.total_frames == 3
    assert inventory.eligible_frames == 1
    assert inventory.non_carbon_frames == 1
    assert inventory.over_atom_limit_frames == 1
    assert inventory.label_fields == {"energy", "forces"}


def test_collect_refuses_overwrite_and_records_sampler_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path / "gap20.tar.gz")
    output = tmp_path / "output"

    def fake_sampling(
        source: Path, destination: Path, count: int, eligible_count: int
    ):
        assert source.read_text(encoding="utf-8").startswith("2\n")
        assert count == 1
        assert eligible_count == 1
        run = destination / "soap-fps" / "run-test"
        run.mkdir(parents=True)
        selected = run / "selected.extxyz"
        selected.write_text(_frame(["C", "C"], energy=0.0), encoding="utf-8")
        selection = run / "selection.jsonl"
        selection.write_text('{"source_index": 0}\n', encoding="utf-8")
        return SimpleNamespace(
            selected_count=1,
            selected_path=selected,
            selection_path=selection,
            manifest_path=run / "manifest.json",
        )

    monkeypatch.setattr(r2scan_gap20, "_run_sampling", fake_sampling)
    monkeypatch.setattr(r2scan_gap20, "_audit_selected", lambda path, count: None)

    result = r2scan_gap20.collect_gap20(
        archive_path=archive,
        member_name=MEMBER,
        output_root=output,
        sample_count=1,
    )

    assert result["selected_count"] == 1
    assert result["eligible_count"] == 1
    assert (output / "stage-status.json").is_file()
    with pytest.raises(FileExistsError):
        r2scan_gap20.collect_gap20(
            archive_path=archive,
            member_name=MEMBER,
            output_root=output,
            sample_count=1,
        )

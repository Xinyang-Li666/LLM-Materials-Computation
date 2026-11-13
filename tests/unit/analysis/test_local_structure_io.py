import pytest
from llm_materials.analysis.local_structure_io import (
    inspect_local_structure_source,
    load_selected_local_frames,
)
from llm_materials.analysis.local_structure_models import FrameSelection


def write_dump(path):
    text = ""
    for step in [0, 10, 35]:
        text += (
            f"ITEM: TIMESTEP\n{step}\nITEM: NUMBER OF ATOMS\n2\n"
            "ITEM: BOX BOUNDS pp pp pp\n0 10\n0 10\n0 10\n"
            "ITEM: ATOMS id type x y z\n13 1 1 2 3\n5 1 4 5 6\n"
        )
    path.write_text(text, encoding="utf-8")


def test_select_only_requested_frames_and_actual_times(tmp_path):
    path = tmp_path / "misleading.xyz"
    write_dump(path)
    assert inspect_local_structure_source(path)["frame_count"] == 3
    choice = FrameSelection(indices=[0, 2], plan_ref="discussion:1", reason="代表帧")
    frames = list(load_selected_local_frames(path, choice, {1: "Al"}, timestep_ps=0.001))
    assert [f.index for f in frames] == [0, 2]
    assert [f.time_ps for f in frames] == [0.0, 0.035]
    assert set(frames[0].ids) == {5, 13}


def test_out_of_bounds_and_duplicate_ids(tmp_path):
    path = tmp_path / "a.dump"
    write_dump(path)
    choice = FrameSelection(indices=[3], plan_ref="x", reason="x")
    with pytest.raises(ValueError, match="frame"):
        list(load_selected_local_frames(path, choice, {1: "Al"}))
    path.write_text(path.read_text().replace("13 1", "5 1"), encoding="utf-8")
    choice = FrameSelection(indices=[0], plan_ref="x", reason="x")
    with pytest.raises(ValueError, match="unique"):
        list(load_selected_local_frames(path, choice, {1: "Al"}))


def test_missing_optional_runtime_has_actionable_error(monkeypatch):
    import builtins

    from llm_materials.analysis.local_structure_io import require_ovito

    original = builtins.__import__

    def unavailable(name, *args, **kwargs):
        if name == "ovito":
            raise ImportError("not installed")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", unavailable)
    with pytest.raises(RuntimeError, match="local-structure"):
        require_ovito()

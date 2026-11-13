import json

from llm_materials.analysis.io import sha256_file
from llm_materials.analysis.models import AnalysisRequest
from llm_materials.analysis.runner import run_analysis


def prepare_request(tmp_path, indices=(0,)):
    import numpy as np
    from ase.build import bulk
    from ovito.io import export_file
    from ovito.io.ase import ase_to_ovito

    data = ase_to_ovito(bulk("Al", "fcc", a=4, cubic=True).repeat((3, 3, 3)))
    data.particles_.create_property("Particle Identifier", data=np.arange(108) + 10)
    reference = tmp_path / "reference.data"
    export_file(data, str(reference), "lammps/data", atom_style="atomic")
    frames = []
    for i in range(3):
        frame = data.clone()
        frame.particles_["Position_"][:] *= 1 + 0.01 * i
        frame.cell_[...] *= 1 + 0.01 * i
        frame.attributes["Timestep"] = i * 15
        for name in ("sxx", "syy", "szz", "sxy", "sxz", "syz"):
            frame.particles_.create_property(name, data=np.ones(108) * 10000)
        frames.append(frame)
    # Export each static frame using the mature writer, then concatenate dump records.
    texts = []
    for i, data in enumerate(frames):
        path = tmp_path / f"frame{i}.dump"
        export_file(
            data,
            str(path),
            "lammps/dump",
            columns=[
                "Particle Identifier",
                "Particle Type",
                "Position.X",
                "Position.Y",
                "Position.Z",
                "sxx", "syy", "szz", "sxy", "sxz", "syz",
            ],
        )
        texts.append(path.read_text())
    current = tmp_path / "current.dump"
    current.write_text("".join(texts), encoding="utf-8")
    parameters = dict(
        current_ref="current",
        analyses=["strain", "stress"],
        reference_ref="reference",
        reference_frame=0,
        reference_kind="static_parent",
        strain_views=["total", "internal"],
        neighbors={"cutoff": 3.1},
        type_map={1: "Al"},
        timestep_ps=0.001,
        frames={"indices": list(indices), "plan_ref": "discussion:confirmed", "reason": "代表帧"},
    )
    request = dict(
        analysis_id="local-test",
        study_id="study",
        property_kind="local_stress_distortion",
        run_refs=["imported-results"],
        artifact_refs=["current", "reference"],
        artifact_hashes={"current": sha256_file(current), "reference": sha256_file(reference)},
        recipe_ref="card://local-stress-lattice-distortion",
        parameters=parameters,
        unit_system=dict(
            time="ps", length="angstrom", energy="eV", pressure="GPa", volume="angstrom^3"
        ),
        volume_definition=dict(method="cell_determinant", source_ref="artifact://current"),
        output_root="analysis",
    )
    (tmp_path / "request.json").write_text(json.dumps(request), encoding="utf-8")
    (tmp_path / "map.json").write_text(
        json.dumps({"files": {"current": current.name, "reference": reference.name}}),
        encoding="utf-8",
    )
    return request


def test_formal_runner_partial_result_and_incremental_reuse(tmp_path, monkeypatch):
    from llm_materials.analysis import local_structure_runner as module

    request = prepare_request(tmp_path)
    AnalysisRequest.model_validate_json(json.dumps(request))
    calls = []
    original = module.analyze_local_structure_frame

    def counted(*args, **kwargs):
        calls.append(args[0].index)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "analyze_local_structure_frame", counted)
    out = tmp_path / "out"
    first = run_analysis(tmp_path / "request.json", tmp_path / "map.json", out)
    assert first.terminal_status.value == "PROVISIONAL_RESULT"
    assert calls == [0]
    assert any("stress" in issue for issue in first.statistics["local_structure"]["issues"])
    run_analysis(tmp_path / "request.json", tmp_path / "map.json", out)
    assert calls == [0]
    request["parameters"]["frames"]["indices"] = [0, 2]
    (tmp_path / "request.json").write_text(json.dumps(request), encoding="utf-8")
    run_analysis(tmp_path / "request.json", tmp_path / "map.json", out)
    assert calls == [0, 2]
    request["parameters"]["neighbors"]["cutoff"] = 3.2
    (tmp_path / "request.json").write_text(json.dumps(request), encoding="utf-8")
    run_analysis(tmp_path / "request.json", tmp_path / "map.json", out)
    assert calls == [0, 2, 0, 2]
    assert (out / "local-structure-distributions.svg").exists()
    assert "维里" in (out / "local-structure-method.md").read_text(encoding="utf-8")


def test_execution_package_collects_frames_and_methods(tmp_path):
    from llm_materials.analysis.runner import AnalysisArtifactMap, build_analysis_execution_package
    from llm_materials.execution.models import ResourceRequest

    request = AnalysisRequest.model_validate_json(json.dumps(prepare_request(tmp_path)))
    package = build_analysis_execution_package(
        request=request,
        artifact_map=AnalysisArtifactMap(
            files={"current": "current.dump", "reference": "reference.data"}
        ),
        dependency_task_ids=("real-parent",),
        resources=ResourceRequest(
            nodes=1,
            cpu_per_node=1,
            gpu_per_node=0,
            memory_gb=1,
            walltime_minutes=5,
            queue="test",
            group_size=1,
            parallel_degree=1,
            environment_modules=[],
            source_files=[],
            environment_values={},
        ),
        approval_hash="a" * 64,
    )
    assert "frames" in package.task.backward_files
    assert "local-structure-method.md" in package.task.backward_files


def test_schema_export_matches_local_parameters():
    from llm_materials.analysis.local_structure_models import LocalStructureAnalysisParameters
    from llm_materials.schema_export import SCHEMAS

    assert (
        SCHEMAS["analysis/local-structure-analysis-parameters"] is LocalStructureAnalysisParameters
    )


def test_report_builder_accepts_local_evidence_without_new_report_engine(tmp_path):
    from llm_materials.reporting.builder import ReportBuilder, ReportRequest
    from llm_materials.reporting.models import ReportClaim

    prepare_request(tmp_path)
    record = run_analysis(tmp_path / "request.json", tmp_path / "map.json", tmp_path / "out")
    claim = ReportClaim(
        claim_id="local-observation",
        category="OBSERVATION",
        statement="受控参考构型的局域应变接近零；这不验证真实材料物性。",
        analysis_id=record.analysis_id,
        evidence_refs=("local-structure-result.json",),
        limitations=("仅本地受控小样本",),
        formal_conclusion=False,
    )
    package = ReportBuilder().build(
        ReportRequest(
            report_id="living-main",
            project_id="local-test",
            title="局域畸变本地方法验证",
            research_contract_hash="a" * 64,
            claims=(claim,),
            narrative_markdown="图1展示参考样本的应变分布，不能据此推导宏观强度。",
            decision_ids=(),
            artifact_refs=("local-structure-distributions.svg",),
            reproducibility_level="private_auditable",
        )
    )
    assert record.analysis_id in package.manifest.analysis_ids
    assert "local-structure-result.json" in package.manifest.artifact_refs


def test_missing_frame_artifact_is_recomputed_not_reused(tmp_path, monkeypatch):
    from llm_materials.analysis import local_structure_runner as module

    prepare_request(tmp_path)
    out = tmp_path / "out"
    record = run_analysis(tmp_path / "request.json", tmp_path / "map.json", out)
    (out / record.statistics["frames"][0]["path"]).unlink()
    calls = []
    original = module.analyze_local_structure_frame

    def counted(*args, **kwargs):
        calls.append(args[0].index)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "analyze_local_structure_frame", counted)
    run_analysis(tmp_path / "request.json", tmp_path / "map.json", out)
    assert calls == [0]


def test_formal_runner_stress_only_preserves_total_definition(tmp_path):
    request = prepare_request(tmp_path)
    request["parameters"].update(analyses=["stress"], reference_ref=None, reference_frame=None,
        reference_kind=None, strain_views=[], neighbors=None, stress_contribution="total",
        stress_source=dict(kind="normalized_stress", unit="bar", contribution="total",
                           columns=["sxx", "syy", "szz", "sxy", "sxz", "syz"]))
    (tmp_path / "request.json").write_text(json.dumps(request), encoding="utf-8")
    record = run_analysis(tmp_path / "request.json", tmp_path / "map.json", tmp_path / "out")
    assert not record.statistics["local_structure"]["issues"]
    row = next(row for row in record.statistics["local_structure"]["spatial"]
               if row["metric"] == "stress.mean_normal_GPa" and row["element"] == "All")
    assert row["mean"] == 1
    assert record.parameters["local_structure_parameters"]["stress_contribution"] == "total"

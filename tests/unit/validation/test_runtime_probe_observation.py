import json
import shlex
import subprocess
import sys
from types import SimpleNamespace

import pytest
from llm_materials.validation.capabilities import LammpsRuntimeProfile
from llm_materials.validation.preflight import _runtime_probe_script, _write_new_or_identical


def test_probe_does_not_start_mpi_lammps_before_the_actual_run(tmp_path, monkeypatch, capsys):
    executable = tmp_path / "lmp_mpi"
    executable.write_bytes(b"executable")
    monkeypatch.setenv("LLM_MC_PROBE_EXE", "lmp_mpi")
    monkeypatch.setenv("LLM_MC_CONTAINER_IMAGE_SHA256", "a" * 64)
    monkeypatch.setenv("LLM_MC_LAUNCHER_ENVIRONMENT_SHA256", "b" * 64)
    monkeypatch.setitem(sys.modules, "deepmd", SimpleNamespace(__version__="3.0.0"))
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: str(executable))

    def run(argv, **kwargs):
        assert argv[0] != str(executable), "MPI LAMMPS must only start once per Slurm step"
        return SimpleNamespace(stdout="Hygon DCU", stderr="", returncode=0)

    monkeypatch.setattr(subprocess, "run", run)
    script = _runtime_probe_script(
        command_argv=("lmp_mpi",),
        execution_profile_id="test",
        execution_profile_hash="c" * 64,
        required_capabilities=("lammps:pair_style/deepmd", "lammps:compute/centroid-stress-atom"),
        container_expected=True,
        gpu_required=True,
    )
    tokens = shlex.split(script)
    index = tokens.index("python3")
    monkeypatch.setattr(sys, "argv", ["probe", tokens[index + 3]])
    exec(compile(tokens[index + 2], "runtime-probe", "exec"), {})
    observed = LammpsRuntimeProfile.create(**json.loads(capsys.readouterr().out))
    assert observed.lammps_version == "unknown"
    assert observed.capabilities == ()


@pytest.mark.parametrize(
    "exit_code,log,expected",
    [
        (
            0,
            "LAMMPS (29 Aug 2024)\npair_style deepmd alloy.pb\n"
            "compute preflight_virial all centroid/stress/atom NULL virial\n"
            "Loop time of 1 on 1 procs for 10 steps with 100 atoms\n",
            True,
        ),
        (1, "pair_style deepmd alloy.pb\n", False),
        (0, "", False),
    ],
)
def test_plugin_capability_requires_successful_actual_run(
    tmp_path, monkeypatch, exit_code, log, expected
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "runtime-observation.json").write_text('{"capabilities": []}')
    (tmp_path / "log.lammps").write_text(log)
    script = _runtime_probe_script(
        command_argv=("lmp_mpi",),
        execution_profile_id="test",
        execution_profile_hash="c" * 64,
        required_capabilities=(),
        container_expected=False,
        gpu_required=False,
    )
    tokens = shlex.split(script)
    indices = [i for i, token in enumerate(tokens) if token == "python3"]
    assert len(indices) == 2
    monkeypatch.setattr(sys, "argv", ["completion", str(exit_code)])
    exec(compile(tokens[indices[1] + 2], "completion-probe", "exec"), {})
    result = json.loads((tmp_path / "runtime-observation.json").read_text())
    assert ("lammps:pair_style/deepmd" in result["capabilities"]) == expected
    if expected:
        assert result["lammps_version"] == "LAMMPS (29 Aug 2024)"
        assert "lammps:compute/centroid-stress-atom" in result["capabilities"]


def test_new_preflight_scripts_are_lf(tmp_path):
    target = tmp_path / "probe.sh"
    _write_new_or_identical(target, "#!/bin/bash\necho ready\n")
    assert target.read_bytes() == b"#!/bin/bash\necho ready\n"

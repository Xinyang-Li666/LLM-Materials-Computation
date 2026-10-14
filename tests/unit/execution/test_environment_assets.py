import hashlib
import json
import os
import subprocess
import sys
from types import SimpleNamespace

from llm_materials.execution.environment_assets import ASSET_PROBE, check_container_assets


def probe(path, expected, cache=None):
    payload = {"image_variable": "TEST_IMAGE", "expected": expected, "cached": cache or {}}
    env = {**os.environ, "TEST_IMAGE": str(path)}
    output = subprocess.check_output(
        [sys.executable, "-c", ASSET_PROBE, json.dumps(payload)], env=env
    )
    return json.loads(output)


def test_first_hash_then_metadata_reuse_and_same_path_replacement(tmp_path):
    path = tmp_path / "image.sif"
    path.write_bytes(b"original")
    expected = hashlib.sha256(b"original").hexdigest()
    first = probe(path, expected)
    assert first["status"] == "unchanged"
    assert first["hashed"] is True
    second = probe(path, expected, first["cache"])
    assert second["status"] == "unchanged"
    assert second["hashed"] is False
    path.write_bytes(b"replaced")
    changed = probe(path, expected, first["cache"])
    assert changed["status"] == "changed"


def test_missing_image_is_unavailable_and_old_digest_is_not_trusted(tmp_path):
    path = tmp_path / "image.sif"
    assert probe(path, "a" * 64)["status"] == "unavailable"
    path.write_bytes(b"current")
    current = probe(path, hashlib.sha256(b"current").hexdigest())
    assert probe(path, "a" * 64, current["cache"])["status"] == "changed"


def test_metadata_change_with_identical_content_does_not_require_md(tmp_path):
    path = tmp_path / "image.sif"
    path.write_bytes(b"original")
    expected = hashlib.sha256(b"original").hexdigest()
    first = probe(path, expected)
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1000000000))
    result = probe(path, expected, first["cache"])
    assert result["status"] == "unchanged"
    assert result["hashed"] is True


def test_launcher_guard_and_failed_observation_preserve_cache(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text('{"old":true}', encoding="utf-8")
    launcher = SimpleNamespace(environment_script="/site/env.sh", image_env_var="IMAGE")
    observed = SimpleNamespace(container_image_digest="a" * 64, launcher_environment_hash="b" * 64)

    def runner(command):
        import shlex

        script = shlex.split(command)[2]
        assert script.index("sha256sum /site/env.sh") < script.index("source /site/env.sh")
        assert "exit 0; fi;" in script
        assert "sbatch" not in script and "srun" not in script
        return 0, '{"status":"changed","reason":"launcher_changed"}'

    result = check_container_assets(
        launcher=launcher, observed=observed, cache_path=cache, run_command=runner
    )
    assert result["status"] == "changed"
    assert json.loads(cache.read_text()) == {"old": True}

    def failing_runner(command):
        raise RuntimeError("do not expose credentials")

    result = check_container_assets(
        launcher=launcher, observed=observed, cache_path=cache, run_command=failing_runner
    )
    assert result == {"status": "unavailable", "reason": "asset_observation_failed"}

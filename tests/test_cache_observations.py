import json
import subprocess
import sys

from macos.observations import cache


def test_completed_cache_versions(tmp_path, monkeypatch):
    root = tmp_path / "cache"
    monkeypatch.setenv("RUNNER_TOOL_CACHE", str(root))
    assert cache.observe() == {}
    for version in ["3.14.1", "3.13.0"]:
        entry = root / "Python" / version
        (entry / "arm64").mkdir(parents=True)
        (entry / "arm64.complete").touch()
        (entry / "x64.complete").touch()  # orphan marker
        (entry / "beta").mkdir()  # incomplete download
    baked = tmp_path / "compiler"
    (baked / "arm64").mkdir(parents=True)
    (baked / "arm64.complete").touch()
    (root / "go").mkdir()
    (root / "go/1.27.1").symlink_to(baked)
    result = json.loads(subprocess.check_output([sys.executable, cache.__file__]))
    assert result == {
        "cache Python arm64": "3.13.0,3.14.1",
        "cache go arm64": "1.27.1",
    }
    (baked / "arm64.complete").unlink()
    assert "cache go arm64" not in cache.observe()

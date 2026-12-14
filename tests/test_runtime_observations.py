import json
import subprocess
import sys

import pytest

from macos.observations import runtimes


def test_runtime_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    expected = {}
    for name, (line, version) in {
        "go": ("go version go1.27.1 darwin/arm64", "1.27.1"),
        "java": ('openjdk version "21.0.4" 2024-07-16', "21.0.4"),
        "node": ("v24.0.1", "24.0.1"),
        "python3": ("Python 3.14.0rc1", "3.14.0rc1"),
        "ruby": ("ruby 3.4.0 (build)", "3.4.0"),
        "rustc": ("rustc 1.90.0 (build)", "1.90.0"),
        "swift": ("Apple Swift version 6.2 (build)", "6.2"),
    }.items():
        path = tmp_path / name
        path.write_text(f"#!/bin/sh\necho '{line}' >&2\n")
        path.chmod(0o755)
        expected[f"cmd {name}"] = version
    assert json.loads(subprocess.check_output([sys.executable, runtimes.__file__])) == (
        expected
    )
    (tmp_path / "node").unlink()
    assert "cmd node" not in runtimes.observe()
    (tmp_path / "go").write_text("#!/bin/sh\necho 'go version go/private/path'\n")
    with pytest.raises(ValueError, match="go version"):
        runtimes.observe()


def test_java_launcher_without_a_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    java = tmp_path / "java"
    java.write_text("#!/bin/sh\necho 'Unable to locate a Java Runtime.' >&2\nexit 1\n")
    java.chmod(0o755)
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\necho v24.0.1\n")
    node.chmod(0o755)
    assert runtimes.observe() == {"cmd java": "unavailable", "cmd node": "24.0.1"}
    java.write_text("#!/bin/sh\necho 'permission denied' >&2\nexit 1\n")
    with pytest.raises(subprocess.CalledProcessError):
        runtimes.observe()

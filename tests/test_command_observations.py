import json
import os
import subprocess
import sys
from pathlib import Path

from macos.observations import commands


def test_versions_selected_by_path(tmp_path, monkeypatch):
    for name, output in {
        "git": "git version 2.51.0 (Apple Git-155)",
        "jq": "jq-1.8.1",
        "xcodebuild": "Xcode 26.1\\nBuild version 17B55",
        "unexpected": "secret",
    }.items():
        binary = tmp_path / name
        binary.write_text(f"#!/bin/sh\nprintf '{output}\\n'\n")
        binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    run = [sys.executable, commands.__file__]
    result = json.loads(subprocess.check_output(run))
    assert result == {
        "cmd git": "2.51.0",
        "cmd jq": "1.8.1",
        "cmd xcodebuild": "26.1+17B55",
    }
    (tmp_path / "git").write_text("#!/bin/sh\necho unparseable\n")
    assert subprocess.run(run, capture_output=True).returncode != 0


def test_only_linked_executable_package(tmp_path, monkeypatch):
    executable = tmp_path / "binary"
    executable.touch(mode=0o755)
    (tmp_path / "tool").symlink_to(executable)
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path)] * 2))
    monkeypatch.setattr(
        Path, "resolve", lambda _: Path("/opt/homebrew/Cellar/tool@2/2.0_1/bin/tool")
    )
    assert commands.observe() == {"brew tool@2": "2.0_1"}

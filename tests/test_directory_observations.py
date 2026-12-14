import json
import os
import subprocess
import sys

from macos.observations import directories


def test_job_directories(tmp_path, monkeypatch):
    for name in directories.DIRECTORIES:
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.delenv("AGENT_TOOLSDIRECTORY")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path / "missing"))
    result = json.loads(subprocess.check_output([sys.executable, directories.__file__]))
    assert result == {
        "HOME": "self:writable",
        "GITHUB_WORKSPACE": "self:writable",
        "RUNNER_TOOL_CACHE": "self:writable",
        "RUNNER_TEMP": "missing",
        "AGENT_TOOLSDIRECTORY": "unset",
    }
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(os, "geteuid", lambda: tmp_path.stat().st_uid + 1)
    assert directories.access(tmp_path) == "other:writable"


def test_failed_write(tmp_path, monkeypatch):
    def deny(**kwargs):
        raise PermissionError

    monkeypatch.setattr(directories.tempfile, "mkdtemp", deny)
    assert directories.access(tmp_path) == "inaccessible"

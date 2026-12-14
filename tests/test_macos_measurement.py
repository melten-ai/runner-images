import json
import subprocess
import sys

import pytest

from runner_images.compare import compare, load
from runner_images.inventory import checked_observations, measure


def test_measure_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    monkeypatch.setattr("platform.machine", lambda: "arm64")
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "go").touch(mode=0o755)
    data = measure({"runtimes": """print('{"cmd go":"1.26.1"}')"""})
    path = tmp_path / "snapshot"
    path.write_text(json.dumps(data))
    assert load(path) == data
    candidate = measure({"runtimes": """print('{"cmd go":"1.26.2"}')"""})
    assert compare(data, candidate)["changed"] == {
        "runtimes": {"cmd go": ["1.26.1", "1.26.2"]}
    }
    with pytest.raises(ValueError, match="Missing candidate"):
        compare(data, measure({}))
    with pytest.raises(subprocess.CalledProcessError):
        measure({"commands": "raise SystemExit(1)"})
    monkeypatch.setattr("platform.system", lambda: "Linux")
    assert "observations" not in measure({"commands": "raise SystemExit(1)"})


def test_guest_source_runs_without_checkout(tmp_path):
    source = subprocess.check_output(
        [sys.executable, "scripts/inventory.py", "--guest-source"]
    )
    result = subprocess.check_output(
        [sys.executable, "-I", "-"], input=source, cwd=tmp_path
    )
    assert json.loads(result)["schema_version"] == 1


def test_account_exception_and_unexpected_access(example):
    _, bundle, *_ = example
    reference = load(bundle / "reference.json")
    guest = load(bundle / "inventory.json")
    allow = bundle / "accepted-missing.txt"
    reference["observations"] = {
        "account": {"user": "runner", "home": "/Users/runner", "sudo": "yes"},
        "directories": {"HOME": "self:writable"},
        "runtimes": {"cmd rustc": "1.94.0"},
    }
    guest["observations"] = {
        "account": {"user": "admin", "home": "/Users/admin", "sudo": "yes"},
        "directories": {"HOME": "self:writable"},
        "runtimes": {},
    }
    result = compare(reference, guest, allow)
    assert result["compatible"] and set(result["changed"]) == {"account"}
    guest["observations"]["account"]["sudo"] = "no"
    assert not compare(reference, guest, allow)["compatible"]
    guest["observations"]["account"]["sudo"] = "yes"
    guest["observations"]["directories"]["HOME"] = "missing"
    assert not compare(reference, guest, allow)["compatible"]


@pytest.mark.parametrize(
    "value", [None, {"bad": {}}, {"commands": 2}, {"cache": {"x": "\n"}}]
)
def test_reject_bad_measurements(value):
    with pytest.raises(ValueError):
        checked_observations(value)

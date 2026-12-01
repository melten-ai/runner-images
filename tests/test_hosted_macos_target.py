import hashlib
import json
import runpy
from pathlib import Path

import pytest

resolve = runpy.run_path(str(Path("scripts/hosted-macos-target.py")))["resolve"]


@pytest.mark.parametrize("matches", [0, 1, 2])
def test_hosted_major_selects_exactly_one_immutable_base(monkeypatch, matches):
    def request(url, headers=None):
        if url.endswith("commits/main"):
            return b'{"sha":"revision"}', {}
        if "contents/templates" in url:
            return json.dumps(
                [
                    {"name": f"vanilla-os{i}.pkr.hcl", "path": f"templates/os{i}"}
                    for i in range(3)
                ]
            ).encode(), {}
        if "templates/os" in url:
            major = 27 if int(url[-1]) < matches else 26
            return (
                f'from_ipsw = "https://example.org/UniversalMac_{major}.1_restore.ipsw"'.encode(),
                {},
            )
        if "/token?" in url:
            return b'{"token":"token"}', {}
        assert "/macos-os0-base/manifests/latest" in url
        return b"oci", {
            "Docker-Content-Digest": "sha256:" + hashlib.sha256(b"oci").hexdigest()
        }

    monkeypatch.setitem(resolve.__globals__, "get", request)
    if matches == 1:
        result = resolve("27.1")
        assert result["major"] == 27
        assert result["base"].endswith(hashlib.sha256(b"oci").hexdigest())
    else:
        with pytest.raises(ValueError, match="Expected one Cirrus base"):
            resolve("27.1")

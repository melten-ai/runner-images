import hashlib
import json
import runpy
from pathlib import Path

import pytest

resolve = runpy.run_path(str(Path("scripts/hosted-macos-target.py")))["resolve"]


@pytest.mark.parametrize(
    ("matches", "digest_matches", "tart", "error"),
    [
        (0, True, True, "Expected one Cirrus base"),
        (2, True, True, "Expected one Cirrus base"),
        (1, False, True, "Unexpected OCI digest"),
        (1, True, False, "Expected a Tart VM manifest"),
        (1, True, True, None),
    ],
)
def test_hosted_major_selects_exactly_one_immutable_base(
    monkeypatch, matches, digest_matches, tart, error
):
    layer = "application/vnd.cirruslabs.tart.config.v1" if tart else "other"
    manifest = json.dumps({"layers": [{"mediaType": layer}]}).encode()
    digest = hashlib.sha256(manifest).hexdigest()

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
        return manifest, {
            "Docker-Content-Digest": "sha256:"
            + (digest if digest_matches else "0" * 64)
        }

    monkeypatch.setitem(resolve.__globals__, "get", request)
    if error is None:
        result = resolve("27.1")
        assert result["major"] == 27
        assert result["base"].endswith(digest)
    else:
        with pytest.raises(ValueError, match=error):
            resolve("27.1")

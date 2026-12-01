"""Resolve the hosted major to an immutable Cirrus base for local image consumers."""

import hashlib
import json
import os
import platform
import re
import subprocess
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def get(url, headers=None):
    with urlopen(Request(url, headers=headers or {}), timeout=45) as response:
        return response.read(), response.headers


def resolve(version):
    if not re.fullmatch(r"[1-9]\d*(?:\.\d+){1,2}", version):
        raise ValueError(f"Unexpected macOS version {version!r}")
    major = int(version.split(".")[0])
    repo = "cirruslabs/macos-image-templates"
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    origin = f"https://api.github.com/repos/{repo}"
    revision = json.loads(get(f"{origin}/commits/main", headers)[0])["sha"]
    files = json.loads(get(f"{origin}/contents/templates?ref={revision}", headers)[0])
    candidates = []
    for item in files:
        match = re.fullmatch(r"vanilla-([a-z0-9-]+)\.pkr\.hcl", item["name"])
        if not match:
            continue
        url = f"https://raw.githubusercontent.com/{repo}/{revision}/{item['path']}"
        template = get(url)[0].decode()
        ipsw = re.search(
            r'^\s*from_ipsw\s*=\s*"https://[^"]*/UniversalMac_(\d+)\.[^"]+\.ipsw"',
            template,
            re.MULTILINE,
        )
        if ipsw and int(ipsw[1]) == major:
            candidates.append(match[1])
    if len(candidates) != 1:
        raise ValueError(
            f"Expected one Cirrus base for macOS {major}, got {candidates}"
        )
    image = f"cirruslabs/macos-{candidates[0]}-base"
    query = urlencode({"service": "ghcr.io", "scope": f"repository:{image}:pull"})
    token = json.loads(get(f"https://ghcr.io/token?{query}")[0])["token"]
    manifest, headers = get(
        f"https://ghcr.io/v2/{image}/manifests/latest",
        {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.oci.image.manifest.v1+json",
        },
    )
    digest = "sha256:" + hashlib.sha256(manifest).hexdigest()
    if headers.get("Docker-Content-Digest") != digest:
        raise ValueError("Unexpected OCI digest")
    if not any(
        layer["mediaType"] == "application/vnd.cirruslabs.tart.config.v1"
        for layer in json.loads(manifest)["layers"]
    ):
        raise ValueError("Expected a Tart VM manifest")
    return {"major": major, "base": f"ghcr.io/{image}@{digest}"}


if __name__ == "__main__":
    if platform.machine() != "arm64":
        raise SystemExit("Expected the standard hosted ARM64 macOS runner")
    version = subprocess.check_output(["sw_vers", "-productVersion"], text=True).strip()
    target = resolve(version)
    Path("hosted-target.json").write_text(json.dumps(target, indent=2) + "\n")
    print(f"Hosted macOS {version} resolves to {target['base']}")

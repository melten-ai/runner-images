"""Prove runner Node findings stay blocking under the actual scanner, fail closed.

The official runner no longer ships Node 20, so its accepted-risk rules were
retired. Neither policy may ignore any runner Node runtime, retired or current.
"""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
scanner = sys.argv[1] if len(sys.argv) == 2 else "grype"
# A Node release with published High/Critical advisories exercises the gate.
VULNERABLE_NODE = "20.20.2"
runners = {
    "macos": "Users/admin/actions-runner/externals",
    "cloud": "opt/actions-runner/externals",
}
runtimes = ("node20", "node20_alpine", "node24", "node24_alpine")


def identity(match):
    return match["artifact"]["id"], match["vulnerability"]["id"]


def node_rule(rule):
    package = rule.get("package", {})
    return re.search(
        r"node", package.get("name", ""), re.IGNORECASE
    ) or "actions-runner/externals/" in package.get("location", "")


with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    empty = work / "empty.json"
    empty.write_text("{}")
    for profile, externals in runners.items():
        policy = root / profile / "grype.json"
        rules = [
            rule for rule in json.loads(policy.read_text())["ignore"] if node_rule(rule)
        ]
        assert not rules, (
            f"{profile} policy must not ignore runner Node findings: {rules}"
        )
        artifacts = [
            {
                "id": str(index),
                "name": "node",
                "version": VULNERABLE_NODE,
                "type": "binary",
                "foundBy": "binary-classifier-cataloger",
                "locations": [{"path": f"{externals}/{runtime}/bin/node"}],
                "cpes": [
                    {"cpe": f"cpe:2.3:a:nodejs:node.js:{VULNERABLE_NODE}:*:*:*:*:*:*:*"}
                ],
            }
            for index, runtime in enumerate(runtimes)
        ]
        sbom = work / "sbom.json"
        sbom.write_text(
            json.dumps(
                {
                    "artifacts": artifacts,
                    "source": {
                        "id": "example-root",
                        "name": "example-root",
                        "type": "directory",
                        "metadata": {"path": "/example"},
                    },
                    "descriptor": {"name": "syft", "version": "1.57.1"},
                    "schema": {
                        "version": "16.1.13",
                        "url": "https://raw.githubusercontent.com/anchore/syft/main/"
                        "schema/json/schema-16.1.13.json",
                    },
                }
            )
        )
        reports = []
        for config in (empty, policy):
            output = work / f"report-{len(reports)}.json"
            result = subprocess.run(
                [
                    scanner,
                    f"sbom:{sbom}",
                    "--config",
                    str(config),
                    "--fail-on",
                    "high",
                    "-o",
                    "json",
                    "--file",
                    str(output),
                ],
                text=True,
                capture_output=True,
                timeout=180,
            )
            assert result.returncode == 2, result.stdout + result.stderr
            reports.append(json.loads(output.read_text()))
        before, after = reports
        baseline = {identity(m) for m in before["matches"]}
        assert {key for key, _ in baseline} == {a["id"] for a in artifacts}, (
            "Every runner Node location must have a baseline finding"
        )
        assert not after.get("ignoredMatches"), (
            "Runner Node findings must not be ignored"
        )
        assert {identity(m) for m in after["matches"]} == baseline
        print(f"{profile}: {len(baseline)} runner Node matches all block publication")

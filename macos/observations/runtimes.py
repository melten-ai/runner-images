"""Report the language versions a macOS job selects before setup actions."""

import json
import os
import re
import shutil
import subprocess

RUNTIMES = {
    "go": ("version", r"^go version go(\S+)"),
    "java": ("-version", r'^(?:openjdk|java) version "([^"]+)"'),
    "node": ("--version", r"^v(\S+)"),
    "python3": ("--version", r"^Python (\S+)"),
    "ruby": ("--version", r"^ruby (\S+)"),
    "rustc": ("--version", r"^rustc (\S+)"),
    "swift": ("--version", r"(?:^| )Swift version (\S+)"),
}


def observe():
    versions = {}
    for name, (flag, pattern) in RUNTIMES.items():
        binary = shutil.which(name)
        if not binary:
            continue
        result = subprocess.run(
            [binary, flag],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env={**os.environ, "GOTOOLCHAIN": "local", "LC_ALL": "C"},
            check=False,
            timeout=30,
        )
        # macOS ships a java launcher even when no JVM has been installed.
        # Keep the missing runtime visible without losing the other versions.
        if (
            name == "java"
            and result.returncode
            and (
                "Unable to locate a Java Runtime" in result.stdout
                or "No Java runtime present" in result.stdout
            )
        ):
            versions["cmd java"] = "unavailable"
            continue
        result.check_returncode()
        match = re.search(pattern, result.stdout, re.M)
        if not match or not re.fullmatch(r"\d[\w.+-]*", match[1]):
            raise ValueError(f"Cannot identify {name} version")
        versions[f"cmd {name}"] = match[1]
    return versions


if __name__ == "__main__":
    print(json.dumps(observe(), sort_keys=True))

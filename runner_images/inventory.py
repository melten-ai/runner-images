"""Observe capabilities without exporting environment values or machine paths."""

import json
import os
import platform
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NotRequired, TypedDict, cast


class Inventory(TypedDict):
    schema_version: int
    os: str
    arch: str
    image_os: str
    image_version: str
    records: list[str]
    observations: NotRequired[dict[str, dict[str, str]]]


def checked_observations(value: object) -> dict[str, dict[str, str]]:
    if not isinstance(value, dict):
        raise ValueError("Invalid observations")
    checked: dict[str, dict[str, str]] = {}
    for group, items in cast(dict[object, object], value).items():
        if group not in ("commands", "runtimes", "cache", "directories", "account"):
            raise ValueError("Unknown observation group")
        if not isinstance(items, dict):
            raise ValueError("Invalid observations")
        result: dict[str, str] = {}
        for key, item in cast(dict[object, object], items).items():
            if not isinstance(key, str) or not re.fullmatch(r"[\w .@+-]{1,128}", key):
                raise ValueError("Invalid observation name")
            if not isinstance(item, str) or not re.fullmatch(
                r"[\w.,:@+/-]{1,4096}", item
            ):
                raise ValueError("Invalid observation value")
            result[key] = item
        checked[str(group)] = result
    return checked


def measure(probes: dict[str, str]) -> Inventory:
    inventory = collect()
    if inventory["os"] == "darwin" and probes:
        observations: dict[str, object] = {}
        for name, source in probes.items():
            # Only recipe sources enter the guest. Snapshots are data, never code.
            output = subprocess.run(
                [sys.executable, "-I", "-"],
                input=source,
                text=True,
                stdout=subprocess.PIPE,
                check=True,
                timeout=180,
            )
            observations[name] = json.loads(output.stdout)
        inventory["observations"] = checked_observations(observations)
    return inventory


def collect(environ: Mapping[str, str] | None = None) -> Inventory:
    env = os.environ if environ is None else environ
    records: set[str] = set()
    for directory in dict.fromkeys(env.get("PATH", "").split(os.pathsep)):
        if not directory:
            continue
        path = Path(directory)
        if not path.is_dir():
            continue
        for entry in path.iterdir():
            if os.access(entry, os.X_OK) and entry.is_file():
                records.add(f"cmd {entry.name}")

    cache = Path(env.get("RUNNER_TOOL_CACHE", "/opt/hostedtoolcache"))
    for marker in cache.glob("*/*/*.complete"):
        if marker.is_file():
            records.add(f"cache {marker.parent.parent.name}")

    for name in env:
        if not re.search(
            r"^(GITHUB_|RUNNER_|ACTIONS_|INPUT_|STATS_|SUDO_|XDG_|LC_|TERM|LANG|"
            r"CI$|HOME$|PATH$|PWD$|OLDPWD$|SHELL$|SHLVL$|USER$|LOGNAME$|HOSTNAME$|"
            r"MAIL$|__CF_USER_TEXT_ENCODING$|DEBIAN_FRONTEND$|INVENTORY_OUTPUT$|_$)",
            name,
        ):
            records.add(f"env {name}")

    machine = platform.machine().lower()
    return {
        "schema_version": 1,
        "os": platform.system().lower(),
        "arch": {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine),
        "image_os": env.get("ImageOS", ""),
        "image_version": env.get("ImageVersion", ""),
        "records": sorted(records),
    }

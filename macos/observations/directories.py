"""Probe job directory ownership and actual create/remove access without paths."""

import json
import os
import tempfile
from pathlib import Path

DIRECTORIES = (
    "RUNNER_TOOL_CACHE",
    "AGENT_TOOLSDIRECTORY",
    "HOME",
    "RUNNER_TEMP",
    "GITHUB_WORKSPACE",
)


def access(path):
    try:
        owner = "self" if path.stat().st_uid == os.geteuid() else "other"
        probe = tempfile.mkdtemp(prefix=".inventory-", dir=path)
    except FileNotFoundError:
        return "missing"
    except (PermissionError, NotADirectoryError):
        return "inaccessible"
    # Failure to remove a probe is a collection error, never a successful write.
    os.rmdir(probe)
    return f"{owner}:writable"


def observe():
    result = {}
    for name in DIRECTORIES:
        value = os.environ.get(name)
        result[name] = access(Path(value)) if value else "unset"
    return result


if __name__ == "__main__":
    print(json.dumps(observe(), sort_keys=True))

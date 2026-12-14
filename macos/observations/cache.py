"""Record completed cache versions with their architectures, including links."""

import json
import os
import re
from pathlib import Path


def observe():
    cache = Path(os.environ.get("RUNNER_TOOL_CACHE") or "/opt/hostedtoolcache")
    versions = {}
    for marker in cache.glob("*/*/*.complete"):
        if not marker.is_file() or not marker.with_suffix("").is_dir():
            continue
        tool = marker.parent.parent.name
        version = marker.parent.name
        arch = marker.stem
        if not all(re.fullmatch(r"[\w.+@-]+", part) for part in (tool, version, arch)):
            raise ValueError("Invalid cache entry")
        versions.setdefault(f"cache {tool} {arch}", set()).add(version)
    return {name: ",".join(sorted(items)) for name, items in versions.items()}


if __name__ == "__main__":
    print(json.dumps(observe(), sort_keys=True))

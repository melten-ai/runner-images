"""Measure selected developer tools and linked Homebrew packages on PATH."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

# Never execute arbitrary entries discovered while walking PATH.
TOOLS = {
    "clang": "--version",
    "cmake": "--version",
    "curl": "--version",
    "gh": "--version",
    "git": "--version",
    "git-lfs": "version",
    "jq": "--version",
    "ninja": "--version",
    "npm": "--version",
    "pip3": "--version",
    "xcodebuild": "-version",
}


def observe():
    result = {}
    for tool, flag in TOOLS.items():
        binary = shutil.which(tool)
        if not binary:
            continue
        output = subprocess.run(
            [binary, flag],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        ).stdout
        version = re.search(r"\d+(?:\.\d+)+(?:[-+][\w.-]+)?", output.partition("\n")[0])
        if not version:
            raise ValueError(f"Cannot identify {tool} version")
        result[f"cmd {tool}"] = version.group()
        if tool == "xcodebuild":
            build = re.search(r"^Build version ([A-Za-z0-9]+)$", output, re.M)
            if not build:
                raise ValueError("Cannot identify Xcode build")
            result["cmd xcodebuild"] += "+" + build[1]

    # A Cellar may contain old kegs. Only count the executable selected by PATH.
    for directory in dict.fromkeys(os.get_exec_path()):
        if not directory or not Path(directory).is_dir():
            continue
        for entry in Path(directory).iterdir():
            if not entry.is_symlink() or shutil.which(entry.name) != str(entry):
                continue
            match = re.match(
                r"^/(?:opt/homebrew|usr/local)/Cellar/([\w@+.-]+)/([\w+.-]+)/",
                str(entry.resolve()),
            )
            if match and entry.is_file():
                result[f"brew {match[1]}"] = match[2]
    return result


if __name__ == "__main__":
    print(json.dumps(observe(), sort_keys=True))

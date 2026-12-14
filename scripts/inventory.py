"""Collect the current runner. Invoke from the repository root."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runner_images.inventory import measure  # noqa: E402

root = Path(__file__).resolve().parents[1]
probes = {
    path.stem: path.read_text()
    for path in sorted((root / "macos/observations").glob("*.py"))
}
if sys.argv[1:] == ["--guest-source"]:
    # Tart streams Python over stdin and has no checkout of its own.
    print((root / "runner_images/inventory.py").read_text())
    print(f"print(json.dumps(measure({probes!r}), indent=2))")
    sys.exit(0)

try:
    print(json.dumps(measure(probes), indent=2))
except OSError:
    print("Inventory collection failed; check filesystem permissions.", file=sys.stderr)
    sys.exit(2)

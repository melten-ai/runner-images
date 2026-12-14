"""Observe the effective macOS job account and noninteractive root access."""

import json
import os
import pwd
import subprocess


def observe():
    account = pwd.getpwuid(os.geteuid())
    home = os.environ.get("HOME")
    if not home or home != account.pw_dir:
        raise ValueError("Job HOME differs from the effective account home")
    # Ignore cached credentials. A previous interactive sudo must not pass this test.
    result = subprocess.run(
        ["/usr/bin/sudo", "-n", "-k", "/usr/bin/id", "-u"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=10,
        check=False,
    )
    if result.returncode not in (0, 1) or (
        result.returncode == 0 and result.stdout.strip() != b"0"
    ):
        raise ValueError("Cannot determine passwordless sudo status")
    return {
        "user": account.pw_name,
        "home": home,
        "sudo": "yes" if result.returncode == 0 else "no",
    }


if __name__ == "__main__":
    print(json.dumps(observe(), sort_keys=True))

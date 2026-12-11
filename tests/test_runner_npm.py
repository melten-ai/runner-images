"""Full install-runner.sh checks with synthetic runner and npm archives."""

import base64
import hashlib
import io
import json
import os
import subprocess
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL_RUNNER = ROOT / "macos/image/install-runner.sh"
RUNNER_VERSION = "2.339.0"
# v2.339.0 osx-arm64 ships node24 only; linux-x64 adds node24_alpine.
CURRENT_RUNTIMES = ("node24", "node24_alpine")
LEGACY_RUNTIMES = ("node20", "node24")
RUNNER_TARBALL_URL = (
    f"https://github.com/actions/runner/releases/download/v{RUNNER_VERSION}/"
    f"actions-runner-osx-arm64-{RUNNER_VERSION}.tar.gz"
)
NODE_MARK = b"""#!/usr/bin/env python3
import json, os, stat, sys
from pathlib import Path
assert stat.S_ISCHR(os.fstat(0).st_mode)
with Path(os.environ["TEST_NODE_CHECK_LOG"]).open("a") as stream:
    stream.write("checked\\n")
package = Path(sys.argv[1]).parents[1] / "package.json"
print(json.loads(package.read_text())["version"])
"""


def npm_archive(version: str, *, stale: bool = False) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:

        def add(name: str, body: bytes) -> None:
            info = tarfile.TarInfo(name=f"package/{name}")
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))

        add("package.json", json.dumps({"version": version}).encode())
        add("bin/npm-cli.js", b"#!/usr/bin/env node\n")
        add("bin/npx-cli.js", b"#!/usr/bin/env node\n")
        if stale:
            add("node_modules/stale-runner-bundle/index.js", b"obsolete\n")
    return buffer.getvalue()


def npm_metadata(version: str, tarball: str, archive: bytes) -> dict:
    digest = hashlib.sha512(archive).digest()
    return {
        "version": version,
        "dist": {
            "integrity": "sha512-" + base64.b64encode(digest).decode(),
            "tarball": tarball,
        },
    }


def runner_archive(
    *, node_mark: bytes = NODE_MARK, runtimes: tuple[str, ...] = CURRENT_RUNTIMES
) -> tuple[bytes, str]:
    buffer = io.BytesIO()
    run_sh = b"#!/bin/bash\necho official-run.sh\n"

    def add_file(name: str, body: bytes, mode: int = 0o644) -> None:
        info = tarfile.TarInfo(name=name)
        info.size = len(body)
        info.mode = mode
        archive.addfile(info, io.BytesIO(body))

    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        add_file("run.sh", run_sh, 0o755)
        for runtime in runtimes:
            add_file(f"externals/{runtime}/bin/node", node_mark, 0o755)
            stale_root = f"externals/{runtime}/lib/node_modules/npm"
            add_file(
                f"{stale_root}/package.json",
                json.dumps({"version": "6.14.0"}).encode(),
            )
            add_file(f"{stale_root}/bin/npm-cli.js", b"stale\n")
            add_file(
                f"{stale_root}/node_modules/stale-runner-bundle/index.js",
                b"obsolete bundled dependency\n",
            )
        add_file("config.sh", b"# pre-existing runner file\n")
    payload = buffer.getvalue()
    return payload, hashlib.sha256(payload).hexdigest()


def patched_install_script(tmp_path: Path, archive_path: Path) -> Path:
    text = (
        (ROOT / "macos/image/refresh-npm.sh").read_text()
        + "\n"
        + INSTALL_RUNNER.read_text()
    ).replace("/tmp/actions-runner.tar.gz", str(archive_path))
    script = tmp_path / "install-runner-test.sh"
    script.write_text(text)
    script.chmod(0o755)
    return script


def write_curl_stub(
    tools: Path,
    *,
    runner_archive: bytes,
    metadata: dict[str, dict],
    tarballs: dict[str, bytes],
) -> None:
    catalog = {
        "runner_url": RUNNER_TARBALL_URL,
        "runner_archive": base64.b64encode(runner_archive).decode(),
        "metadata": metadata,
        "tarballs": {
            url: base64.b64encode(payload).decode() for url, payload in tarballs.items()
        },
    }
    (tools / "catalog.json").write_text(json.dumps(catalog))
    (tools / "curl").write_text(
        """#!/usr/bin/env python3
import base64
import json
import sys
from pathlib import Path

root = Path(sys.argv[0]).parent
catalog = json.loads((root / "catalog.json").read_text())
args = sys.argv[1:]
out = None
for index, token in enumerate(args):
    if token in ("-o", "--output") and index + 1 < len(args):
        out = args[index + 1]
url = next((token for token in reversed(args) if not token.startswith("-")), None)

if url is None:
    sys.stderr.write("stub curl requires a URL\\n")
    raise SystemExit(22)

def emit(body: bytes) -> None:
    if out:
        Path(out).write_bytes(body)
    else:
        sys.stdout.buffer.write(body)

if url == catalog["runner_url"]:
    emit(base64.b64decode(catalog["runner_archive"]))
    raise SystemExit(0)

if url.startswith("https://registry.npmjs.org/npm/") and "/-/" not in url:
    tag = url.rsplit("/", 1)[-1]
    body = json.dumps(catalog["metadata"][tag]).encode()
    emit(body)
    raise SystemExit(0)

payload = catalog["tarballs"].get(url)
if payload is None:
    sys.stderr.write(f"unknown download URL: {url}\\n")
    raise SystemExit(22)
emit(base64.b64decode(payload))
"""
    )
    (tools / "curl").chmod(0o755)


def default_npm_catalog() -> tuple[dict[str, dict], dict[str, bytes]]:
    npm11 = npm_archive("11.55.1")
    npm12 = npm_archive("12.55.1")
    url11 = "https://registry.npmjs.org/npm/-/npm-11.55.1.tgz"
    url12 = "https://registry.npmjs.org/npm/-/npm-12.55.1.tgz"
    metadata = {
        "next-11": npm_metadata("11.55.1", url11, npm11),
        "latest": npm_metadata("12.55.1", url12, npm12),
    }
    return metadata, {url11: npm11, url12: npm12}


@pytest.fixture
def guest_layout(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    home = tmp_path / "home"
    runner = home / "actions-runner"
    (runner / "_work").mkdir(parents=True)
    (runner / "_work/job-output.txt").write_text("preserved")
    (runner / "old-top-level").write_text("remove-me")
    tools = tmp_path / "bin"
    tools.mkdir()
    archive = tmp_path / "actions-runner.tar.gz"
    return home, runner, tools, archive


def run_install(
    home: Path,
    runner: Path,
    tools: Path,
    script: Path,
    runner_sha: str,
    *,
    metadata: dict[str, dict],
    tarballs: dict[str, bytes],
    runner_bytes: bytes,
) -> subprocess.CompletedProcess[bytes]:
    write_curl_stub(
        tools, runner_archive=runner_bytes, metadata=metadata, tarballs=tarballs
    )
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PATH"] = f"{tools}:{env['PATH']}"
    env["TEST_NODE_CHECK_LOG"] = str(tools / "node-check.log")
    return subprocess.run(
        ["/bin/bash", "-s", "--", RUNNER_VERSION, str(runner), runner_sha],
        input=script.read_bytes(),
        capture_output=True,
        env=env,
    )


def bundled_npm(runner: Path, runtime: str) -> str:
    path = runner / "externals" / runtime / "lib/node_modules/npm/package.json"
    return json.loads(path.read_text())["version"]


@pytest.mark.parametrize(
    "runtimes,expected",
    [
        (CURRENT_RUNTIMES, {"node24": "12.55.1"}),
        # The shared helper still refreshes a release that ships Node 20.
        (LEGACY_RUNTIMES, {"node20": "11.55.1", "node24": "12.55.1"}),
    ],
)
def test_full_install_refreshes_npm_preserves_work_and_wraps_signals(
    guest_layout: tuple[Path, Path, Path, Path],
    runtimes: tuple[str, ...],
    expected: dict[str, str],
):
    home, runner, tools, archive_path = guest_layout
    runner_bytes, runner_sha = runner_archive(runtimes=runtimes)
    metadata, tarballs = default_npm_catalog()
    script = patched_install_script(home.parent, archive_path)

    result = run_install(
        home,
        runner,
        tools,
        script,
        runner_sha,
        metadata=metadata,
        tarballs=tarballs,
        runner_bytes=runner_bytes,
    )
    assert result.returncode == 0, result.stdout.decode() + result.stderr.decode()
    assert (runner / "_work/job-output.txt").read_text() == "preserved"
    assert (tools / "node-check.log").read_text().splitlines() == ["checked"] * len(
        expected
    )
    assert not (runner / "old-top-level").exists()
    assert (runner / "run-runner.sh").read_bytes().startswith(b"#!/bin/bash")
    assert "/usr/bin/perl" in (runner / "run.sh").read_text()
    assert os.access(runner / "run.sh", os.X_OK)
    assert os.access(runner / "run-runner.sh", os.X_OK)

    for runtime in runtimes:
        prefix = runner / "externals" / runtime
        assert (prefix / "bin/node").read_bytes() == NODE_MARK
        if runtime not in expected:
            # Alpine runtimes serve containers and keep the official bundled npm.
            assert bundled_npm(runner, runtime) == "6.14.0"
            assert not (prefix / "bin/npm").exists()
            continue
        assert bundled_npm(runner, runtime) == expected[runtime]
        assert not (
            prefix / "lib/node_modules/npm/node_modules/stale-runner-bundle"
        ).exists()
        assert (prefix / "bin/npm").resolve() == (
            prefix / "lib/node_modules/npm/bin/npm-cli.js"
        ).resolve()
        assert (prefix / "bin/npx").resolve() == (
            prefix / "lib/node_modules/npm/bin/npx-cli.js"
        ).resolve()


@pytest.mark.parametrize(
    "scenario,expect_stderr,check_runtime",
    [
        (
            "checksum",
            b"checksum mismatch",
            lambda runner: (
                json.loads(
                    (
                        runner / "externals/node20/lib/node_modules/npm/package.json"
                    ).read_text()
                )["version"]
                == "6.14.0"
            ),
        ),
        ("metadata_major", b"compatible npm 11", None),
        ("metadata_major_latest", b"compatible npm 12", None),
        ("archive_version", b"differs from registry metadata", None),
    ],
)
def test_install_failures_leave_affected_npm_intact(
    guest_layout: tuple[Path, Path, Path, Path],
    scenario: str,
    expect_stderr: bytes,
    check_runtime: Callable[[Path], bool] | None,
):
    home, runner, tools, archive_path = guest_layout
    runner_bytes, runner_sha = runner_archive(runtimes=LEGACY_RUNTIMES)
    metadata, tarballs = default_npm_catalog()
    script = patched_install_script(home.parent, archive_path)

    if scenario == "checksum":
        url = "https://registry.npmjs.org/npm/-/npm-11.55.1.tgz"
        tarballs[url] = npm_archive("11.55.1", stale=True)
    elif scenario == "metadata_major":
        bad = npm_archive("10.0.0")
        url = "https://registry.npmjs.org/npm/-/npm-bad.tgz"
        metadata["next-11"] = npm_metadata("10.0.0", url, bad)
        tarballs[url] = bad
    elif scenario == "metadata_major_latest":
        bad = npm_archive("13.0.0")
        url = "https://registry.npmjs.org/npm/-/npm-bad.tgz"
        metadata["latest"] = npm_metadata("13.0.0", url, bad)
        tarballs[url] = bad
    elif scenario == "archive_version":
        archive = npm_archive("11.55.1")
        url = "https://registry.npmjs.org/npm/-/npm-11.55.1.tgz"
        tarballs[url] = archive
        metadata["next-11"] = npm_metadata("11.55.9", url, archive)

    result = run_install(
        home,
        runner,
        tools,
        script,
        runner_sha,
        metadata=metadata,
        tarballs=tarballs,
        runner_bytes=runner_bytes,
    )
    assert result.returncode != 0
    assert expect_stderr in result.stderr
    if check_runtime is not None:
        assert check_runtime(runner)
    if scenario == "metadata_major_latest":
        assert (
            json.loads(
                (
                    runner / "externals/node24/lib/node_modules/npm/package.json"
                ).read_text()
            )["version"]
            == "6.14.0"
        )
        assert (
            json.loads(
                (
                    runner / "externals/node20/lib/node_modules/npm/package.json"
                ).read_text()
            )["version"]
            == "11.55.1"
        )


@pytest.mark.parametrize(
    "node_mark,error",
    [
        (b"#!/bin/sh\necho wrong-version\n", b"npm reports wrong-version"),
        (b"#!/bin/sh\nexit 17\n", b"npm runtime failed"),
    ],
)
def test_runtime_npm_failure_stops_before_runner_wrapper(
    guest_layout, node_mark, error
):
    home, runner, tools, archive_path = guest_layout
    runner_bytes, runner_sha = runner_archive(node_mark=node_mark)
    metadata, tarballs = default_npm_catalog()
    script = patched_install_script(home.parent, archive_path)
    result = run_install(
        home,
        runner,
        tools,
        script,
        runner_sha,
        metadata=metadata,
        tarballs=tarballs,
        runner_bytes=runner_bytes,
    )
    assert result.returncode != 0
    assert error in result.stderr
    assert not (runner / "run-runner.sh").exists()
    assert (runner / "externals/node24/bin/node").read_bytes() == node_mark


@pytest.mark.parametrize(
    "runtimes,error",
    [
        (("node24", "node26"), b"Unsupported Node runtime: node26"),
        (("node24_alpine",), b"contains no Node runtime"),
        ((), b"contains no Node runtime"),
    ],
)
def test_install_rejects_unknown_or_missing_runtimes_before_runner_wrapper(
    guest_layout, runtimes, error
):
    home, runner, tools, archive_path = guest_layout
    runner_bytes, runner_sha = runner_archive(runtimes=runtimes)
    metadata, tarballs = default_npm_catalog()
    script = patched_install_script(home.parent, archive_path)
    result = run_install(
        home,
        runner,
        tools,
        script,
        runner_sha,
        metadata=metadata,
        tarballs=tarballs,
        runner_bytes=runner_bytes,
    )
    assert result.returncode != 0
    assert error in result.stderr
    assert not (runner / "run-runner.sh").exists()


@pytest.mark.parametrize("runtime", ["node22", "node24"])
def test_shared_refresh_updates_non_runner_prefix_without_changing_node(
    guest_layout, runtime
):
    home, _, tools, _ = guest_layout
    prefix = home / "hostedtoolcache/node/example/arm64"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "bin/node").write_bytes(NODE_MARK)
    (prefix / "bin/node").chmod(0o755)
    old = prefix / "lib/node_modules/npm/node_modules/obsolete"
    old.mkdir(parents=True)
    (old / "keep-until-verified").touch()
    metadata, tarballs = default_npm_catalog()
    write_curl_stub(tools, runner_archive=b"", metadata=metadata, tarballs=tarballs)
    script = (ROOT / "macos/image/refresh-npm.sh").read_bytes()
    result = subprocess.run(
        ["/bin/bash", "-s", "--", str(prefix), runtime],
        input=script + b'\nrefresh_image_npm "$1" "$2"\n',
        capture_output=True,
        env={
            **os.environ,
            "PATH": str(tools) + os.pathsep + os.environ["PATH"],
            "TEST_NODE_CHECK_LOG": str(tools / "node-check.log"),
        },
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (prefix / "bin/node").read_bytes() == NODE_MARK
    assert not old.exists()
    assert (
        json.loads((prefix / "lib/node_modules/npm/package.json").read_text())[
            "version"
        ]
        == "12.55.1"
    )


@pytest.mark.parametrize("result", ["correct", "wrong", "failed"])
def test_global_pnpm_refresh_checks_actual_runtime(tmp_path, result):
    tools = tmp_path / "tools"
    tools.mkdir()
    prefix = tmp_path / "prefix"
    (prefix / "bin").mkdir(parents=True)
    (tools / "curl").write_text("""#!/bin/sh
echo '{"version":"12.18.0"}'
""")
    marker = tmp_path / "npm-args.json"
    (tools / "npm").write_text(
        "#!/usr/bin/env python3\nimport json,sys\nfrom pathlib import Path\n"
        + f"Path({str(marker)!r}).write_text(json.dumps(sys.argv[1:]))\n"
    )
    (prefix / "bin/pnpm").write_text(
        "#!/bin/sh\n"
        + (
            "exit 17"
            if result == "failed"
            else "echo " + ("12.18.0" if result == "correct" else "wrong-version")
        )
        + "\n"
    )
    for p in [tools / "curl", tools / "npm", prefix / "bin/pnpm"]:
        p.chmod(0o755)
    source = (ROOT / "macos/image/refresh-npm.sh").read_bytes()
    r = subprocess.run(
        ["/bin/bash", "-s", "--", str(prefix)],
        input=source + b'\nrefresh_global_pnpm "$1"\n',
        capture_output=True,
        env={**os.environ, "PATH": str(tools) + os.pathsep + os.environ["PATH"]},
        timeout=10,
    )
    assert (r.returncode == 0) == (result == "correct"), r.stdout + r.stderr
    args = json.loads(marker.read_text())
    assert "--ignore-scripts" in args and "--global" in args
    assert args[-1] == "pnpm@12.18.0" and args[args.index("--prefix") + 1] == str(
        prefix
    )

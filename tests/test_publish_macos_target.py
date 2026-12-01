"""Run the production publisher against an isolated Git remote and issue."""

import json
import os
import subprocess
from pathlib import Path

PUBLISH = Path("scripts/publish-macos-target.sh").resolve()
TARGET = Path("snapshots/github-hosted/hosted-macos-target.json")


def test_publish_next_major_and_reject_stale_observer(tmp_path):
    work = tmp_path / "checkout"
    remote = tmp_path / "origin.git"
    source = tmp_path / "input"
    source.mkdir()
    topic = source / "hosted-target.json"
    issue = tmp_path / "issue"
    issue.touch()
    gh = tmp_path / "gh"
    gh.write_text(
        """#!/bin/bash
set -eu
case "$1 $2" in
    'auth setup-git') ;;
    'issue view') test "$3" = 24; cat "$ISSUE" ;;
    'api -X')
        test "$3 $4 $5" = 'PATCH repos/melten-ai/runner-images/issues/24 -f'
        test "$GH_TOKEN" = fixture
        printf '%s' "${6#body=}" > "$ISSUE"
        echo patch >> "$ISSUE.calls"
        ;;
    *) exit 1 ;;
esac
"""
    )
    gh.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{tmp_path}:{os.environ['PATH']}",
        ISSUE=str(issue),
        ISSUE_TOKEN="fixture",
        GIT_ALLOW_PROTOCOL="file",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
    )

    def git(*args, cwd=tmp_path):
        return subprocess.check_output(["git", *args], cwd=cwd, env=env, text=True)

    def publish(major, digest=None, observed_at=None):
        generation = major if digest is None else digest
        item = {
            "major": major,
            "base": f"ghcr.io/cirruslabs/macos-fixture-base@sha256:{generation:064x}",
        }
        topic.write_text(json.dumps(item))
        (source / "latest-inventory.json").write_text(json.dumps({"id": generation}))
        baseline = observed_at or git("rev-parse", "main", cwd=remote).strip()
        subprocess.run(
            ["bash", PUBLISH, topic],
            cwd=work,
            env={**env, "GITHUB_SHA": baseline},
            check=True,
        )
        return item

    def revert_publication():
        git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.org",
            "revert",
            "--no-edit",
            "HEAD",
            cwd=work,
        )
        git("push", "origin", "HEAD:main", cwd=work)
        return git("rev-parse", "main", cwd=remote).strip()

    git("init", "--bare", "-b", "main", str(remote))
    git("clone", str(remote), str(work))
    (work / TARGET.parent).mkdir(parents=True)
    (work / TARGET.parent / "existing.json").write_text("{}")
    git("add", str(TARGET.parent), cwd=work)
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-m",
        "seed",
        cwd=work,
    )
    git("push", "origin", "main", cwd=work)

    # Withdrawing the very first observation removes the target file.
    initial = git("rev-parse", "main", cwd=remote).strip()
    publish(26)
    withdrawn = revert_publication()
    issue.write_text("withdrawn")
    publish(26, observed_at=initial)
    assert git("rev-parse", "main", cwd=remote).strip() == withdrawn
    assert not (work / TARGET).exists()
    assert issue.read_text() == "withdrawn"

    expected = publish(27)
    revision = git("rev-parse", "main", cwd=remote).strip()
    assert json.loads(git("show", f"{revision}:{TARGET}", cwd=remote)) == expected
    assert f"Target revision: `{revision}`" in issue.read_text()
    assert expected["base"] in issue.read_text()
    for major in (27, 26):
        publish(major)
        assert git("rev-parse", "main", cwd=remote).strip() == revision
    assert Path(f"{issue}.calls").read_text().splitlines() == ["patch", "patch"]

    # A retry retains its original source revision and old observation.
    old_baseline = revision
    expected = publish(27, digest=28)
    current = git("rev-parse", "main", cwd=remote).strip()
    issue.write_text("outdated")
    publish(27, observed_at=old_baseline)
    assert git("rev-parse", "main", cwd=remote).strip() == current
    assert expected["base"] in issue.read_text()
    assert f"Target revision: `{current}`" in issue.read_text()

    # A same-major rollback can restore the original bytes at a newer commit.
    restored = publish(27)
    rollback = git("rev-parse", "main", cwd=remote).strip()
    publish(27, digest=28, observed_at=old_baseline)
    assert git("rev-parse", "main", cwd=remote).strip() == rollback
    assert restored["base"] in issue.read_text()

    # A concurrent update within 27 cannot supersede the observation of 28.
    upgraded = publish(28, observed_at=old_baseline)
    assert upgraded["base"] in issue.read_text()
    assert json.loads(git("show", f"main:{TARGET}", cwd=remote)) == upgraded

    # Replaying the original observation must honor a subsequent Git rollback.
    upgrade_revision = git("rev-parse", "main", cwd=remote).strip()
    reverted = revert_publication()
    for baseline in (old_baseline, upgrade_revision):
        publish(28, observed_at=baseline)
        assert git("rev-parse", "main", cwd=remote).strip() == reverted
        assert f"Target revision: `{reverted}`" in issue.read_text()
        assert restored["base"] in issue.read_text()

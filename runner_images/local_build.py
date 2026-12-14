"""One local invocation builds/uploads; the hosted release workflow finishes it."""

import fcntl
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import cast
from urllib.parse import quote

from runner_images.qualification import digest, read_object
from runner_images.rebuild import input_id
from runner_images.release import evidence_branch, oneup_command, release_tag


def invoke(
    command: list[str], root: Path, env: dict[str, str], *, output: bool = False
) -> str:
    process = subprocess.Popen(
        command,
        cwd=root,
        env=env,
        text=True,
        stdout=subprocess.PIPE if output else None,
    )
    try:
        stdout, _ = process.communicate()
    except KeyboardInterrupt:
        # The terminal already signals the foreground process group. Do not
        # send a second signal or kill a child running its cleanup/finally.
        while True:
            try:
                process.communicate()
                break
            except KeyboardInterrupt:
                continue
        raise
    except BaseException:
        process.kill()
        process.wait()
        raise
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command, stdout)
    return stdout.strip() if output else ""


def consume_release(
    root: Path, profile: str, receipt: Path, env: dict[str, str]
) -> None:
    """Run an explicitly registered, host-local consumer after publication."""
    config = Path(env.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
    hook = config / "runner-images" / "melten-ai" / profile / "after-release.json"
    if not hook.exists():
        return
    command: object = json.loads(hook.read_text())
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(arg, str) and arg for arg in cast(list[object], command))
    ):
        raise ValueError("after-release.json must contain a nonempty command array")
    invoke([*cast(list[str], command), str(receipt.parent.resolve())], root, env)


PROFILES = ("xcode", "xcode-android")


def pending_images(root: Path, profile: str) -> set[str]:
    """Images still referenced by another profile's unfinished local journal."""
    # macos/rebuild.sh keeps one checkout per profile: STATE/PROFILE/source.
    if root.name != "source" or root.parent.name != profile:
        return set()
    names: set[str] = set()
    for other in PROFILES:
        journal = root.parent.parent / other / "source/artifacts/rebuild.json"
        if other == profile or not journal.exists():
            continue
        state = read_object(journal)
        if not state.get("done"):
            names.add(str(state.get("image")))
            names.update(map(str, cast(list[object], state.get("superseded", []))))
    return names


def delete_local_images(
    root: Path, profile: str, state: dict[str, object], env: dict[str, str]
) -> list[str]:
    """Delete this journal's local Tart images once its release is verified.

    Consumers pull the released image from GHCR by digest, so the 50-90 GB
    local copy is redundant. Only stopped local images owned by this journal
    are deleted; an absent image is already clean. Returns the cleaned names.
    Failures are reported and never fail the completed release.
    """
    cleaned = [str(name) for name in cast(list[object], state.get("cleaned", []))]
    if "image" not in state:
        return cleaned
    try:
        image = str(state["image"])
        receipt = read_object(root / str(state["released_receipt"]))
        qualification = root / "artifacts/tart" / image / "qualification.json"
        if not qualification.exists() or receipt.get("qualification_sha256") != digest(
            qualification
        ):
            raise ValueError(f"{image} is not the released candidate")
        owned = [
            *map(str, cast(list[object], state.get("superseded", []))),
            image,
        ]
        wanted = [name for name in owned if name not in cleaned]
        if not wanted:
            return cleaned
        pending = pending_images(root, profile)
        machines = {
            str(machine.get("Name")): machine
            for machine in cast(
                list[dict[str, object]],
                json.loads(
                    invoke(["tart", "list", "--format", "json"], root, env, output=True)
                ),
            )
            if machine.get("Source") == "local"
        }
        for name in wanted:
            machine = machines.get(name)
            if name in pending:
                print(f"Kept local image {name}: an unfinished build references it")
                continue
            if machine is not None and machine.get("State") != "stopped":
                print(f"Kept local image {name}: it is {machine.get('State')}")
                continue
            if machine is not None:
                invoke(["tart", "delete", name], root, env)
                print(f"Deleted local image {name}; the release is on GHCR")
            cleaned.append(name)
    except Exception as error:  # Cleanup must not fail a completed release.
        print(f"Local image cleanup skipped: {error}", file=sys.stderr)
    return cleaned


def rebuild(root: Path, profile: str) -> None:
    if profile not in PROFILES:
        raise ValueError("unknown image profile")
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise ValueError("run the issue command on an Apple Silicon Mac")
    (root / "artifacts").mkdir(exist_ok=True)
    with (root / "artifacts/rebuild.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        perform(root, profile)


def perform(root: Path, profile: str) -> None:
    env = dict(os.environ)
    env["GH_TOKEN"] = invoke(
        ["gh", "auth", "token", "--hostname", "github.com"], root, env, output=True
    )
    env["TART_REGISTRY_PASSWORD"] = env["GH_TOKEN"]
    env["TART_REGISTRY_USERNAME"] = invoke(
        ["gh", "api", "user", "--jq", ".login"], root, env, output=True
    )
    journal = root / "artifacts/rebuild.json"
    state = read_object(journal) if journal.exists() else {}

    def save() -> None:
        temporary = journal.with_suffix(".tmp")
        temporary.write_text(json.dumps(state) + "\n")
        temporary.replace(journal)

    if state.get("released_receipt") and not state.get("done"):
        receipt = root / str(state["released_receipt"])
        released = read_object(receipt)
        if released.get("status") != "released" or released.get(
            "qualification_sha256"
        ) != digest(receipt.parent / "qualification.json"):
            raise ValueError("released qualification receipt is mismatched")
        state["cleaned"] = delete_local_images(root, profile, state, env)
        save()
        consume_release(root, profile, receipt, env)
        state["done"] = True
        save()
        print(f"Release adoption completed: {released['url']}")
        return

    # Refresh only before uploading/recording a candidate. Once publication has
    # started, finish that immutable candidate before considering newer inputs.
    unpublished = (
        bool(state)
        and not state.get("recorded")
        and not (
            root / "artifacts/tart" / str(state.get("image")) / "publication.json"
        ).exists()
    )
    if state.get("done") and state.get("released_receipt"):
        # Retry images a previous completed run kept (for example, running).
        state["cleaned"] = delete_local_images(root, profile, state, env)
        save()
    previous = state
    if not state or state.get("done") or unpublished:
        if invoke(["git", "status", "--porcelain"], root, env, output=True):
            raise ValueError("isolated build checkout has uncommitted source changes")
        previous_inputs = state.get("input_id") or input_id(root, profile)
        invoke(["git", "fetch", "origin", "main", "--tags"], root, env)
        invoke(["git", "checkout", "-B", "main", "origin/main"], root, env)
        desired = input_id(root, profile)
        if not (unpublished and not state.get("done") and previous_inputs == desired):
            if unpublished and not state.get("done"):
                recovery = root / "artifacts/recovery" / uuid.uuid4().hex
                recovery.mkdir(parents=True)
                shutil.copy2(journal, recovery / "rebuild.json")
            state = {}
        for path in (root / f"qualifications/tart/{profile}").glob("*/release.json"):
            released = read_object(path)
            if (
                released.get("status") == "released"
                and released.get("input_id") == desired
            ):
                if released.get("qualification_sha256") != digest(
                    path.parent / "qualification.json"
                ):
                    raise ValueError("released qualification receipt is mismatched")
                released_path = str(path.relative_to(root))
                state = cast(
                    dict[str, object],
                    {"done": False, "released_receipt": released_path},
                )
                if previous.get("released_receipt") == released_path:
                    # Keep this run's image names so a kept image is retried.
                    state.update(
                        (key, previous[key])
                        for key in ("image", "superseded", "cleaned")
                        if key in previous
                    )
                save()
                consume_release(root, profile, path, env)
                state["done"] = True
                save()
                print(f"Already released: {released['url']}")
                return
        if not state:
            # Fail before the expensive VM build if the finalizer is not activated.
            invoke(
                [
                    "gh",
                    "workflow",
                    "view",
                    "release-tart.yml",
                    "--repo",
                    "melten-ai/runner-images",
                    "--ref",
                    "main",
                    "--yaml",
                ],
                root,
                env,
                output=True,
            )
            state = cast(
                dict[str, object],
                {
                    "input_id": desired,
                    "image": f"macos-26-{profile}-local-{uuid.uuid4().hex}",
                    "source": invoke(
                        ["git", "rev-parse", "HEAD"], root, env, output=True
                    ),
                },
            )
            save()
    source = str(state["source"])
    image = str(state["image"])
    bundle = root / "artifacts/tart" / image
    if not (bundle / "qualification.json").exists():
        # A failed build keeps diagnostics. Its next attempt gets a fresh name;
        # the failed name is deleted with this journal's image after release.
        if bundle.exists():
            superseded = cast(list[object], state.get("superseded", []))
            state["superseded"] = [*superseded, image]
            image = f"macos-26-{profile}-local-{uuid.uuid4().hex}"
            state["image"] = image
            bundle = root / "artifacts/tart" / image
            save()
        invoke(["git", "checkout", "-B", "main", source], root, env)
        while True:
            machines = cast(
                list[dict[str, object]],
                json.loads(
                    invoke(["tart", "list", "--format", "json"], root, env, output=True)
                ),
            )
            if sum(m.get("State") == "running" for m in machines) < 2:
                break
            print("Waiting for a free macOS VM slot…", flush=True)
            time.sleep(30)
        invoke(
            [
                "bash",
                "macos/build-image.sh",
                image,
                "ghcr.io/cirruslabs/macos-tahoe-xcode:latest",
                profile,
            ],
            root,
            env,
        )
    if not (bundle / "publication.json").exists():
        invoke(["git", "checkout", "-B", "main", source], root, env)
        # Findings are release evidence, not a publication gate (README
        # "Vulnerability gate exception"); scanner failures still stop here.
        invoke(
            [
                "grype",
                f"sbom:{bundle / 'sbom.syft.json'}",
                "--config",
                "macos/grype.json",
                "--output",
                "json",
                "--file",
                str(bundle / "vulnerabilities.json"),
            ],
            root,
            env,
        )
        invoke(["python3", "scripts/publish-candidate.py", str(bundle)], root, env)
    identity = digest(bundle / "qualification.json")
    qualification = f"qualifications/tart/{profile}/{identity}"
    if not state.get("recorded"):
        pending = root / qualification
        if pending.exists():
            # A failed validation/commit can leave only our generated directory.
            # Preserve it outside the source tree before replaying this stage.
            recovery = root / "artifacts/recovery" / uuid.uuid4().hex
            recovery.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(pending), recovery)
        # Protected main accepts only the release workflow's token; the
        # workflow imports this evidence branch and records it on main.
        evidence = evidence_branch(qualification)
        invoke(["git", "checkout", "-B", evidence, source], root, env)
        # Use the existing gh session for Git too; never change global config.
        invoke(
            [
                "git",
                "-c",
                "credential.helper=",
                "-c",
                "credential.helper=!gh auth git-credential",
                "config",
                "--local",
                "credential.https://github.com.helper",
                "!gh auth git-credential",
            ],
            root,
            env,
        )
        invoke(
            [
                "bash",
                "scripts/commit-qualification.sh",
                str(bundle),
                evidence,
                "--require-publication",
            ],
            root,
            env,
        )
        state["recorded"] = True
        save()
    if not state.get("tag"):
        # Tag here with the maintainer's login: GITHUB_TOKEN cannot create a ref
        # at a source whose workflow files differ from main's, which happens
        # whenever main's workflows change during a build.
        invoke(["git", "fetch", "origin", "--tags", "--force"], root, env)
        version_file = root / "artifacts/release-version.go"
        version_file.write_text('package release\nconst Version = "0.0.0"\n')
        state["tag"] = release_tag(
            profile,
            invoke(oneup_command(profile, version_file), root, env, output=True),
        )
        save()
    tag = str(state["tag"])
    if not state.get("tagged"):
        try:
            invoke(
                [
                    "gh",
                    "api",
                    "--method",
                    "POST",
                    "repos/melten-ai/runner-images/git/refs",
                    "-f",
                    f"ref=refs/tags/{tag}",
                    "-f",
                    f"sha={source}",
                ],
                root,
                env,
                output=True,
            )
        except subprocess.CalledProcessError as error:
            # A replay after a lost response finds its own tag; anything else fails.
            existing = invoke(
                [
                    "gh",
                    "api",
                    f"repos/melten-ai/runner-images/git/ref/tags/{quote(tag)}",
                    "--jq",
                    ".object.sha",
                ],
                root,
                env,
                output=True,
            )
            if existing != source:
                raise ValueError(
                    f"release tag {tag} points to a different commit"
                ) from error
        state["tagged"] = True
        save()
    title = f"Release Tart {qualification}"

    def find_run() -> dict[str, object] | None:
        runs = cast(
            list[dict[str, object]],
            json.loads(
                invoke(
                    [
                        "gh",
                        "run",
                        "list",
                        "--repo",
                        "melten-ai/runner-images",
                        "--workflow",
                        "release-tart.yml",
                        "--branch",
                        "main",
                        "--event",
                        "workflow_dispatch",
                        "--limit",
                        "100",
                        "--json",
                        "databaseId,displayTitle,status,conclusion",
                    ],
                    root,
                    env,
                    output=True,
                )
            ),
        )
        return next((run for run in runs if run.get("displayTitle") == title), None)

    run = find_run()
    failed = None
    if (
        run is not None
        and run.get("status") == "completed"
        and run.get("conclusion") != "success"
    ):
        # Dispatch again instead of rerunning: a rerun replays the failed run's
        # workflow revision and misses fixes merged since.
        failed = run["databaseId"]
        run = None
    if run is None:
        if not state.get("dispatched") or failed is not None:
            invoke(
                [
                    "gh",
                    "workflow",
                    "run",
                    "release-tart.yml",
                    "--repo",
                    "melten-ai/runner-images",
                    "--ref",
                    "main",
                    "-f",
                    f"tag={tag}",
                    "-f",
                    f"qualification={qualification}",
                ],
                root,
                env,
            )
            state["dispatched"] = True
            save()
        deadline = time.monotonic() + 120
        while run is None and time.monotonic() < deadline:
            time.sleep(2)
            run = find_run()
            if run is not None and run["databaseId"] == failed:
                run = None
        if run is None:
            raise TimeoutError(
                "release was requested; rerun the same issue command to reconnect"
            )
    run_id = str(run["databaseId"])
    invoke(
        [
            "gh",
            "run",
            "watch",
            run_id,
            "--repo",
            "melten-ai/runner-images",
            "--exit-status",
        ],
        root,
        env,
    )
    # A successful Actions run alone is insufficient: read its durable receipt.
    invoke(["git", "fetch", "origin", "main"], root, env)
    invoke(["git", "checkout", "-B", "main", "origin/main"], root, env)
    receipt = root / qualification / "release.json"
    released = read_object(receipt)
    if (
        released.get("status") != "released"
        or released.get("qualification_sha256") != identity
    ):
        raise ValueError("published release receipt is missing or mismatched")
    state["released_receipt"] = str(receipt.relative_to(root))
    save()
    # Free the local copy before a consumer pulls the release from GHCR.
    state["cleaned"] = delete_local_images(root, profile, state, env)
    save()
    consume_release(root, profile, receipt, env)
    state["done"] = True
    save()
    print(
        f"Release and issue reconciliation completed: https://github.com/melten-ai/runner-images/actions/runs/{run_id}"
    )

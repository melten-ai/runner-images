# Runner images

See [README.md](README.md) for architecture, build workflows, and usage.

## Public-Repo & Evidence Boundaries

- **Public source:** Synthetic examples only; keep private fleet/candidate
  inventories, infra details, destination IDs, and credentials out of commits
  and artifacts.
- **Real observations:** Collect from real machines; tool lists are expected
  config, not proof of installed tools.
- **Hosted PRs & snapshots:** Public PRs use hosted runners; public recipes
  build locally without a registered runner. Version snapshots under
  `snapshots/github-hosted/` (commit diffs only; preserve/version schemas).

## Required Checks

- `uv run python scripts/check.py` — static gate (`ruff`, `pyright`, `shfmt`,
  `shellcheck`).
- `uv run python scripts/test.py` — behavioral and coverage suite.
- `actionlint` — after workflow changes.
- `uv run python scripts/check-runner-security.py` — after policy changes.
- `python3 cloud/check-kernel-security.py` — with Grype after kernel rules.

## Release & Qualification Invariants

- **macOS/Tart:** Append bundles under `qualifications/tart/` only on passing
  checks. Local command reuses `gh` auth, uses an isolated checkout (never
  cleans a developer tree), journals stages, keeps failures in
  `artifacts/recovery`, reconnects on replay, and dispatches `main`-only
  releases. Provenance names the local builder; fleet updates use a registered
  host-local consumer only.
- **Rebuild reminders:** Bot marker per profile on `image-rebuild-issues` with
  one-command bootstrap. Close only from an asset-verified Release in Git for
  the current fingerprint; keep old uploads.
- **Cloud:** Auto-publishes from `main` (no rebuild issues; isolated
  fingerprint). Base profiles qualify smoke only (attach parity diffs; no
  hosted-equivalence claim). Require read-back, signed evidence, security
  checks, and verified assets; cleanup deletes owned resources only and keeps
  released images. Azure gallery versions are excluded-from-latest; consumers
  use receipt IDs.

## Security Policies

- **Legacy risks:** [security-exceptions.md](security-exceptions.md) — preserve
  advisory/name/version/type/location scope and `ignoredMatches`.
- **Kernel dispositions:**
  [cloud/security-dispositions.md](cloud/security-dispositions.md) — keep
  `cloud/kernel-fixes.json`, `cloud/grype.json`, and
  `cloud/linux/verify-kernel.py` coupled; unreleased-fix, not-affected, and
  unknown cases stay blocking.
- **Temporary Runner #23 bypass:** Cloud release logs High/Critical findings
  without blocking during Ubuntu kernel/toolchain review
  ([cloud/security-dispositions.md](cloud/security-dispositions.md)). Not a
  risk acceptance — re-enable before gating; other findings stay blocking.
- **Android Bouncy Castle:**
  [macos/android-bc-security.md](macos/android-bc-security.md) — keep JAR
  checksums, classpath integrity, rollback, and qualification-bound receipts.

## Workflow & Org Policies

- Follow `melten-pr-workflow`, `melten-milestone-workflow`, and
  `melten-context`.

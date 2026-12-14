# Runner images

See [README.md](README.md).

## Boundaries

- **Public source:** Synthetic examples only; keep private fleet/candidate
  inventories, infra, destination IDs, credentials out of repo/artifacts.
- **Real machines:** Collect on real machines; tool lists are expected config,
  not installed-tool proof.
- **PRs & snapshots:** Public PRs use GitHub-hosted runners only; public
  recipes build locally without registered runners. Version
  `snapshots/github-hosted/` (Git is durable; artifacts pass between jobs;
  commit diffs only; preserve/version JSON schemas).

## Checks

- `uv run python scripts/check.py`: static (`ruff`, `pyright`, `shfmt`,
  `shellcheck`).
- `uv run python scripts/test.py`: tests & branch coverage.
- `actionlint` (workflows); `uv run python scripts/check-runner-security.py`
  (policies).
- `python3 cloud/check-kernel-security.py`: w/ Grype after
  `kernel-fixes`/`grype`/`verify-kernel` edits.

## Releases

- **macOS/Tart:** Append immutable bundles in `qualifications/tart/`; failed
  comparison/image-identity checks never issue passing records. Local command:
  `gh` auth, isolated checkout (never cleans dev trees), stage journal,
  `artifacts/recovery` on failure, replay reconnect, `main`-only releases.
  Signed provenance names local builder and separates hosted validation from
  building; fleet updates use only a registered host-local consumer.
- **Rebuild reminders:** Stable bot-only marker/profile; issue mutations share
  `image-rebuild-issues` concurrency queue; include one-command bootstrap.
  Close only from published, asset-verified GitHub Release recorded in Git for
  current fingerprint (local qualification/GHCR/artifacts alone insufficient);
  keep old uploads.
- **Cloud:** Auto-publishes on trusted `main` events (no rebuild issues;
  isolated fingerprint). Base profiles qualify smoke only (attach parity diffs;
  not hosted equivalence). Require source/ownership read-back, signed evidence,
  security checks, verified assets; cleanup deletes owned resources only and
  keeps released images. Azure gallery versions exclude-from-latest; use
  receipt IDs.

## Security

- **[Legacy risks](security-exceptions.md):** Keep
  advisory/name/version/type/location scope and `ignoredMatches`.
- **[Kernel dispositions](cloud/security-dispositions.md):** Couple
  `cloud/kernel-fixes.json`, `cloud/grype.json`, `cloud/linux/verify-kernel.py`;
  unreleased-fix, not-affected, unknown stay blocking in security regression.
- **[Temp Runner #23 bypass](README.md#automatic-gcp-and-azure-images):** Cloud
  release logs High/Critical without blocking during Ubuntu kernel/toolchain
  review; not a risk acceptance, re-enable before security-qualification gate.
  Security regression checks stay blocking.
- **[Tart vulnerability gate exception](README.md#vulnerability-gate-exception):**
  Tart releases record Grype findings without `--fail-on` (owner decision
  2026-12-14); keep the scan and `vulnerabilities.json` asset.
- **[Android Bouncy Castle](macos/android-bc-security.md):** Keep official JAR
  checksums, classpath integrity, rollback, qualification-bound receipts;
  component validation ≠ factory image qualification.

## Workflow

`melten-pr-workflow`, `melten-milestone-workflow`, `melten-context` if present.

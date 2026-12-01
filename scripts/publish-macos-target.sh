#!/usr/bin/env bash
set -euo pipefail
path=snapshots/github-hosted/hosted-macos-target.json
gh auth setup-git
# Refresh before comparing; an older observer cannot overwrite a newer target.
for attempt in 1 2 3; do
	git fetch origin main
	git switch --detach origin/main
	if [[ -f $path ]] && jq -e --slurp '.[0].major > .[1].major' "$path" "$1" >/dev/null; then
		echo "A newer hosted major is already recorded."
		exit 0
	fi
	cp "$1" "$path"
	cp "$(dirname "$1")/latest-inventory.json" snapshots/github-hosted/hosted-macos-latest-inventory.json
	git add -- "$path" snapshots/github-hosted/hosted-macos-latest-inventory.json
	if git diff --cached --quiet; then break; fi
	git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' commit -m 'Record the observed macos-latest base image'
	if git push origin HEAD:main; then break; fi
	[[ $attempt != 3 ]] || exit 1
done
revision=$(git log -1 --format=%H -- "$path")
body=$(jq -r --arg rev "$revision" '"Hosted macOS major \(.major)\n\nBase image: `\(.base)`\n\nTarget revision: `\($rev)`"' "$path")
export GH_TOKEN="$ISSUE_TOKEN"
if [[ $(gh issue view 24 --json body --jq .body) != "$body" ]]; then
	gh api -X PATCH repos/melten-ai/runner-images/issues/24 -f body="$body" >/dev/null
fi

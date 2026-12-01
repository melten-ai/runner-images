#!/usr/bin/env bash
set -euo pipefail
path=snapshots/github-hosted/hosted-macos-target.json
inventory=snapshots/github-hosted/hosted-macos-latest-inventory.json
baseline=${GITHUB_SHA:?The source revision of the observation is required}
gh auth setup-git
git rev-parse --verify "$baseline^{commit}" >/dev/null
observed_major=$(jq -er '.major | numbers | select(. > 0 and . == floor)' "$1")
# Publish only against the observations visible to the collecting workflow.
for attempt in 1 2 3; do
	git fetch origin main
	git switch --detach origin/main
	if [[ -f $path ]]; then
		current_major=$(jq -er '.major | numbers | select(. > 0 and . == floor)' "$path")
		if ((current_major > observed_major)); then
			echo "A newer hosted major is already recorded."
			break
		fi
	fi
	# Only publisher commits for a lower major may be crossed. An operator
	# change, including reverting the first publication, supersedes the artifact.
	history=$(git log --first-parent --format='%H %(trailers:key=Hosted-Mac-Major,valueonly,separator=%x2C)' "$baseline..HEAD" -- "$path" "$inventory")
	if [[ -n $history ]]; then
		while read -r _ published_major; do
			if [[ $published_major =~ ^[1-9][0-9]*$ ]] && ((published_major < observed_major)); then
				continue
			fi
			echo "A later publication or operator change supersedes this artifact."
			[[ -f $path ]] || exit 0
			break 2
		done <<<"$history"
	fi
	cp "$1" "$path"
	cp "$(dirname "$1")/latest-inventory.json" "$inventory"
	git add -- "$path" "$inventory"
	if git diff --cached --quiet; then break; fi
	git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' commit -m 'Record the observed macos-latest base image' -m "Hosted-Mac-Major: $observed_major"
	if git push origin HEAD:main; then break; fi
	[[ $attempt != 3 ]] || exit 1
done
revision=$(git log -1 --format=%H -- "$path")
body=$(jq -r --arg rev "$revision" '"Hosted macOS major \(.major)\n\nBase image: `\(.base)`\n\nTarget revision: `\($rev)`"' "$path")
export GH_TOKEN="$ISSUE_TOKEN"
if [[ $(gh issue view 24 --json body --jq .body) != "$body" ]]; then
	gh api -X PATCH repos/melten-ai/runner-images/issues/24 -f body="$body" >/dev/null
fi

#!/bin/sh
# Brings the server to one commit of main and checks the result. Runs on the server, in a clone
# of the repository that has its .env and backend/.env (docs/deploy.md, "In a cloud"):
#
#   sh scripts/deploy.sh <commit>
#
# The workflow ai-deploy.yml calls it after every merge to main. It ends with an error when a
# step or a check fails, and the server then stays where it is: nothing goes back by itself,
# because the backend may have changed its tables (docs/deploy.md, "the way back"). A change of
# this file works from the deployment after it: the shell has read the old one by then.

set -eu

# In a function: "git checkout" replaces this file while the shell is reading it.
main() {
	commit="${1:?usage: sh scripts/deploy.sh <commit>}"
	case "$commit" in
		*[!0-9a-f]*) echo "not a commit: $commit" >&2; exit 2 ;;
	esac
	cd "$(dirname "$0")/.."
	compose="docker compose -f docker-compose.yml -f docker-compose.cloud.yml"
	before="$(git rev-parse HEAD)"

	git fetch --quiet origin main
	# Only what is on main: the workflow can be started by hand on any branch.
	if ! git merge-base --is-ancestor "$commit" origin/main; then
		echo "not on main: $commit" >&2
		exit 2
	fi
	# An older commit has no file for Caddy: after the checkout nothing here could start it.
	if ! git cat-file -e "$commit:docker-compose.cloud.yml"; then
		echo "from before the deployment files: $commit" >&2
		exit 2
	fi
	git checkout --quiet --detach "$commit"

	# Without Ollama: the server has no memory for the local model, so there is no fallback.
	$compose up --build --detach --wait --wait-timeout 600 frontend backend worker db redis ai prometheus grafana caddy
	# Docker does not notice that the files in ops/ have changed.
	$compose restart backend grafana caddy
	# Until they are healthy again: the checks below wait 90 seconds and no longer.
	$compose up --detach --wait --wait-timeout 300 backend grafana caddy
	python3 scripts/check_stack.py --without-ollama
	docker image prune --force > /dev/null
	echo "Deployed $commit (before: $before)."
}

main "$@"

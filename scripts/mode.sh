#!/usr/bin/env bash
#
# Switch between the release service and a debug run.
#
#   scripts/mode.sh status            what is running, which commit is deployed
#   scripts/mode.sh debug             stop the release service (frees port 1234, I2C, OLED)
#   scripts/mode.sh release [BRANCH]  deploy BRANCH (default: current branch), rebuild, restart
#
# Two checkouts of the same repo:
#   debug   this directory      any branch, any build type, uncommitted edits are fine
#   release ~/bp-deploy         worktree on branch "deploy"; the bp-monitor service runs from here
# They have separate build/ and bin/, so switching branches here never touches the service.
# Only committed code can be deployed.

set -uo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY="$(git -C "$REPO_ROOT" worktree list --porcelain | awk '/^worktree /{p=$2} /^branch refs\/heads\/deploy$/{print p}')"
[ -n "$DEPLOY" ] || { echo "No worktree on branch 'deploy'. Create it: git worktree add ~/bp-deploy -b deploy" >&2; exit 1; }

case "${1:-status}" in
    status)
        echo "service : $(systemctl is-active bp-monitor 2>&1)"
        echo "deployed: $(git -C "$DEPLOY" log --oneline -1)   ($DEPLOY)"
        echo "debug   : $(git -C "$REPO_ROOT" log --oneline -1)   (branch $(git -C "$REPO_ROOT" branch --show-current))"
        git -C "$REPO_ROOT" status --short | grep -q . && echo "          uncommitted changes here are NOT in the deployed build"
        ;;
    debug)
        sudo systemctl stop bp-monitor
        echo "Release service stopped. Debug here:"
        echo "  cd $REPO_ROOT && scripts/build.sh --debug && ./blood_pressure --calib S/D"
        echo "Back to release: scripts/mode.sh release"
        ;;
    release)
        BRANCH="${2:-$(git -C "$REPO_ROOT" branch --show-current)}"
        git -C "$REPO_ROOT" status --short | grep -q . &&
            echo "Warning: uncommitted changes in $REPO_ROOT are not deployed." >&2
        git -C "$DEPLOY" merge --ff-only "$BRANCH" || {
            echo "Cannot fast-forward deploy to $BRANCH (deploy has diverged?)." >&2; exit 1; }
        (cd "$DEPLOY" && scripts/build.sh --release) || { echo "Release build failed; service untouched." >&2; exit 1; }
        sudo systemctl restart bp-monitor
        echo "Deployed $(git -C "$DEPLOY" log --oneline -1)"
        ;;
    *) echo "Usage: scripts/mode.sh status | debug | release [BRANCH]" >&2; exit 1 ;;
esac

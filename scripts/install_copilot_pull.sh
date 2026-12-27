#!/bin/bash
# Install or update the daily Copilot pull from a commit (default: origin/main).
# It installs the code only. The schedule is a Hermes cron job; see README.md.
#
#   scripts/install_copilot_pull.sh [REF]
set -euo pipefail
umask 077

APP="$HOME/.axis/copilot/app"
SCRIPTS="$HOME/.hermes/profiles/axis/scripts"

cd "$(dirname "${BASH_SOURCE[0]}")/.."
commit="$(git rev-parse --verify "${1:-origin/main}^{commit}")"

# Unpack the new copy first. If that fails, the installed one is untouched.
mkdir -p "$APP" "$SCRIPTS"
rm -rf "$APP.new" "$APP.old"
mkdir "$APP.new"
git archive "$commit" axis hermes/scripts/axis_copilot_pull.py | tar -x -C "$APP.new"
mv "$APP" "$APP.old"
mv "$APP.new" "$APP"
rm -rf "$APP.old"
cp "$APP/hermes/scripts/axis_copilot_pull.py" "$SCRIPTS/"
echo "installed the Copilot pull from ${commit:0:7}"

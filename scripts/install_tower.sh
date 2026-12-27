#!/bin/bash
# Run Axis Tower as a Mac service on the Tailscale address. Installing it needs the owner's approval.
#
#   scripts/install_tower.sh [REF]          install or update from a commit (default: origin/main)
#   scripts/install_tower.sh --print        show the service file, change nothing
#   scripts/install_tower.sh --uninstall    stop the service and remove it
#
# The service runs its own copy in ~/.axis/tower/app, so work in a checkout never affects it.
# It starts at login and restarts by itself. Needs uv and Node on PATH.
set -euo pipefail
umask 077

LABEL="com.projectaxis.tower"
HOME_DIR="$HOME/.axis/tower"
APP="$HOME_DIR/app"
DATA_DIR="${AXIS_DATA_DIR:-$HOME/Axis-Vault}" # the vault the app reads
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

plist() {
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$APP/.venv/bin/python</string>
    <string>-m</string>
    <string>axis.tower</string>
    <string>--tailscale</string>
  </array>
  <key>WorkingDirectory</key><string>$APP</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>AXIS_DATA_DIR</key><string>$DATA_DIR</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$HOME_DIR/tower.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/tower.log</string>
</dict>
</plist>
EOF
}

stop() {
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  # bootout returns before the service is gone, and loading it again too early fails.
  for _ in $(seq 20); do
    launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1 || return 0
    sleep 0.5
  done
  echo "the old service did not stop" >&2
  return 1
}

case "${1:-}" in
  --print) plist; exit 0 ;;
  --uninstall) stop; rm -f "$PLIST"; rm -rf "$HOME_DIR"; echo "removed $LABEL"; exit 0 ;;
  -*) echo "unknown option: $1" >&2; exit 2 ;;
esac

cd "$(dirname "${BASH_SOURCE[0]}")/.."
commit="$(git rev-parse --verify "${1:-origin/main}^{commit}")"

# Build the new copy first. If that fails, the running one is untouched.
mkdir -p "$HOME_DIR" "$(dirname "$PLIST")"
rm -rf "$APP.new"
mkdir "$APP.new"
git archive "$commit" | tar -x -C "$APP.new"
make -C "$APP.new" web
# The server has no dependencies and runs from its folder, so this environment can be moved.
uv sync --quiet --locked --no-dev --no-install-project --directory "$APP.new"
rm -rf "$APP.new/web/node_modules"

stop
rm -rf "$APP.old"
[[ ! -d "$APP" ]] || mv "$APP" "$APP.old"
mv "$APP.new" "$APP"
plist > "$PLIST"
plutil -lint "$PLIST" >/dev/null
launchctl bootstrap "$DOMAIN" "$PLIST"
rm -rf "$APP.old"
echo "installed $LABEL from ${commit:0:7}"
echo "log: $HOME_DIR/tower.log"

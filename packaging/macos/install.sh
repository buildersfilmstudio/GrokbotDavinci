#!/bin/bash
# Grokbot Davinci 0.9.2 Mac installer.
# Worker flags and Resolve scripting environment are taken from the installed
# Grokbot Resolve Connector source (Core.swift and Main.swift), not guessed.
set -euo pipefail

VERSION="0.9.2"
HERE="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="${HOME:?}"
BASE="$HOME_DIR/.grokbot-davinci"
VENV="$BASE/venv"
TOKEN="$BASE/worker-token"
STATE_DIR="$BASE/edit-state"
STATE="$STATE_DIR/approvals.sqlite3"
IMPORT_ROOT="$HOME_DIR/Desktop/Everblog"
OUTPUT_ROOT="$BASE/relink-backups"
RELAY="https://br-delicate-tooth-bejk4rk2-resolve.compute.c-9.us-east-2.aws.neon.tech"
WORKER_ID="peters-mac"
LABEL="com.buildersfilmstudio.GrokbotDavinciWorker"
AGENT_DIR="$HOME_DIR/Library/LaunchAgents"
PLIST="$AGENT_DIR/$LABEL.plist"
WHEEL="$HERE/grokbot_davinci-${VERSION}-py3-none-any.whl"
LOG_DIR="$BASE/logs"
UID_NUM="$(id -u)"

die() {
  echo "ERROR: $*" >&2
  exit 1
}

echo "Installing Grokbot Davinci ${VERSION}..."

[[ -f "$WHEEL" ]] || die "This package is missing $(basename "$WHEEL")."
[[ -d "$BASE" ]] || die "Expected $BASE was not found. This installer will not create a new token."
[[ -f "$TOKEN" ]] || die "Missing worker token at $TOKEN. Existing token was not replaced, and a new one was not created."
TOKEN_MODE="$(stat -f %Lp "$TOKEN" 2>/dev/null || stat -c %a "$TOKEN")"
[[ "$TOKEN_MODE" == "600" ]] || die "Worker token must be chmod 600 (found $TOKEN_MODE). Nothing was changed."

if [[ ! -x "$VENV/bin/python3" ]]; then
  die "Expected virtualenv $VENV was not found. This installer will not invent a new environment without the existing one."
fi

# Stop a previously loaded agent and any leftover worker started by the Connector app.
if launchctl print "gui/${UID_NUM}/${LABEL}" >/dev/null 2>&1; then
  launchctl bootout "gui/${UID_NUM}/${LABEL}" >/dev/null 2>&1 || true
fi
if pgrep -f "/.grokbot-davinci/venv/bin/grokbot-davinci-watch" >/dev/null 2>&1; then
  pkill -f "/.grokbot-davinci/venv/bin/grokbot-davinci-watch" >/dev/null 2>&1 || true
fi
if pgrep -f "/.grokbot-davinci/venv/bin/grokbot-davinci-worker" >/dev/null 2>&1; then
  pkill -f "/.grokbot-davinci/venv/bin/grokbot-davinci-worker" >/dev/null 2>&1 || true
fi
sleep 1

# Keep existing token, session files, state database, and media roots.
mkdir -m 700 -p "$STATE_DIR" "$OUTPUT_ROOT" "$LOG_DIR" "$AGENT_DIR"
if [[ ! -d "$IMPORT_ROOT" ]]; then
  echo "NOTE: Import root $IMPORT_ROOT is not present. The path was kept in the LaunchAgent as configured; nothing was created there."
fi

"$VENV/bin/pip" install --upgrade --force-reinstall --no-deps "$WHEEL"
# Reinstall runtime deps already in the venv if the wheel metadata needs them.
"$VENV/bin/pip" install --upgrade "$WHEEL" >/dev/null
[[ -x "$VENV/bin/grokbot-davinci-watch" ]] || die "grokbot-davinci-watch was not installed into the virtualenv."
[[ -x "$VENV/bin/grokbot-davinci-worker" ]] || die "grokbot-davinci-worker was not installed into the virtualenv."
# Confirm we did not overwrite the token while installing.
[[ -f "$TOKEN" ]] || die "Worker token disappeared during install; stopping."

# Write the LaunchAgent with verified flags and scripting environment.
umask 077
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${VENV}/bin/grokbot-davinci-watch</string>
    <string>--relay</string>
    <string>${RELAY}</string>
    <string>--worker-id</string>
    <string>${WORKER_ID}</string>
    <string>--token-file</string>
    <string>${TOKEN}</string>
    <string>--allow-edits</string>
    <string>--state</string>
    <string>${STATE}</string>
    <string>--import-root</string>
    <string>${IMPORT_ROOT}</string>
    <string>--output-root</string>
    <string>${OUTPUT_ROOT}</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONPATH</key>
    <string>/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules</string>
    <key>RESOLVE_SCRIPT_API</key>
    <string>/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting</string>
    <key>RESOLVE_SCRIPT_LIB</key>
    <string>/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/watch.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/watch.err</string>
</dict>
</plist>
PLIST

launchctl bootstrap "gui/${UID_NUM}" "$PLIST"

echo
echo "SUCCESS: Grokbot Davinci ${VERSION} is installed. It starts when DaVinci Resolve is open and stops when Resolve quits. You do not need to renew a session or click Renew in Grokbot Resolve Connector."
echo
echo "Please quit Grokbot Resolve Connector if it is open, so it does not start a second worker."
echo "The Neon relay should be on 0.9.2 so it records the session ending when Resolve quits (an older relay still works; the worker will ignore a missing presence route)."
echo
echo "Known limits (not guessed, left as found in the Connector source):"
echo "- Import root is only ${IMPORT_ROOT}. If you later added more --import-root flags on the Mac, they were not in that source and were not copied."
echo "- Resolve is detected as process name Resolve, or as /Applications/DaVinci Resolve/DaVinci Resolve.app. A different install path is unverified."
echo "- Existing token, session files, ${STATE}, and ${OUTPUT_ROOT} were kept."

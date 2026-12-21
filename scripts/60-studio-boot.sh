#!/bin/bash
# Install the LocalCode UI at boot under the invoking account. Keep just one listener.
source "$(dirname "$0")/lib.sh"
need_macos
[[ $EUID -ne 0 ]] || die "Run make web-boot as the Mac user. The installer uses sudo when needed."
umask 077
label=com.local-agent.studio
agent="$HOME/Library/LaunchAgents/$label.plist"
daemon="/Library/LaunchDaemons/$label.plist"
logs="$HOME/Library/Logs/local-agent-mcp"
mkdir -p "$logs"
tmp=$(mktemp -d)
trap 'rm -f "$tmp/service.plist"; rmdir "$tmp"' EXIT
# Start with the same arguments and logs as the optional login agent.
python3 - "$REPO_ROOT" "$tmp/service.plist" <<'PY'
import os, plistlib, pwd, sys
from pathlib import Path

repo = Path(sys.argv[1])
owner = pwd.getpwuid(os.getuid())
data = plistlib.loads((repo / "config/launchd/com.local-agent.studio.plist").read_bytes())
data["ProgramArguments"][1] = str(repo / "scripts/launchd/studio-start.sh")
for key in ("StandardOutPath", "StandardErrorPath"):
    data[key] = data[key].replace("__HOME__", owner.pw_dir)
data.update(UserName=owner.pw_name, WorkingDirectory=str(repo), Umask=0o077,
            EnvironmentVariables={"HOME": owner.pw_dir, "USER": owner.pw_name, "LOGNAME": owner.pw_name})
Path(sys.argv[2]).write_bytes(plistlib.dumps(data))
PY
plutil -lint "$tmp/service.plist"
uv run --quiet --script studio/server.py --help >/dev/null
if [[ -f "$daemon" ]]; then
  [[ "$(plutil -extract UserName raw "$daemon")" == "$(id -un)" ]] || die "Existing service has a different owner."
  cp "$daemon" "$logs/$label.previous"
fi
sudo /usr/bin/install -o root -g wheel -m 0644 "$tmp/service.plist" "$daemon"
if launchctl print "gui/$UID/$label" >/dev/null 2>&1; then
  launchctl bootout "gui/$UID/$label"
fi
if launchctl print "system/$label" >/dev/null 2>&1; then
  sudo launchctl bootout "system/$label"
fi
sudo launchctl bootstrap system "$daemon"
for i in {1..45}; do
  if curl --noproxy '*' --max-time 5 -fsS http://127.0.0.1:8780/api/config >/dev/null 2>&1 &&
     launchctl print "system/$label" | grep 'state = running' >/dev/null; then
    if [[ -f "$agent" ]]; then
      mv "$agent" "$logs/$label.login-$(date +%s).plist"
    fi
    log "LocalCode starts at boot as $(id -un). Logs are in $logs/studio.log"
    exit 0
  fi
  sleep 1
done
die "LocalCode has not answered yet. Check $logs/studio.log and the LAN interface."

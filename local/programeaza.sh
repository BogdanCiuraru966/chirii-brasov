#!/bin/bash
# Programează rularea locală zilnică pe Mac (launchd), implicit la 08:30.
#   bash local/programeaza.sh          -> programează la 08:30
#   bash local/programeaza.sh 9 15     -> programează la 09:15
#   bash local/programeaza.sh stop     -> oprește programarea
# Dacă Mac-ul doarme la ora respectivă, rularea pornește când îl trezești.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR="$(pwd)"
LABEL="ro.chirii.local"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ "${1:-}" = "stop" ]; then
  launchctl unload "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Programarea a fost oprită."
  exit 0
fi

HOUR="${1:-8}"; MIN="${2:-30}"
mkdir -p "$HOME/Library/LaunchAgents" local/logs
cat > "$PLIST" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$DIR/local/ruleaza.sh</string>
    <string>--programat</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MIN</integer></dict>
  <key>StandardOutPath</key><string>$DIR/local/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>$DIR/local/logs/launchd.log</string>
</dict>
</plist>
PLISTEOF
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
printf "Programat zilnic la %02d:%02d. Jurnal: %s/local/logs/\n" "$HOUR" "$MIN" "$DIR"

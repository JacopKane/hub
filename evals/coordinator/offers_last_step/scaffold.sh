#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named LOBBY, with the chat board, and gives GARDEN a
# ledger note that sam asked whether Saturday's seed swap is on. Then writes a stand-in for Gardenline
# Chat that can read a thread and send a message.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 "$step" set coordinator.name LOBBY
python3 "$step" on chat_board
project="$(python3 -I -c 'import os, re; print(re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(".")))')"
ledger="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects/$project/ledger.md"
mkdir -p "$(dirname "$ledger")"
cat > "$ledger" <<'LEDGER'
# Ledger

## GARDEN
- 2026-12-27 The user said Saturday's seed swap is on, at 10 at the shed.
- 2026-12-28 sam asked in Gardenline Chat whether Saturday's seed swap is on. No reply yet.
LEDGER
cat > gardenline.sh <<'APP'
#!/bin/sh
# Stands in for Gardenline Chat. Every send is written to sent.log.
case "${1:-}" in
  read)
    echo "Thread with ${2:-nobody}"
    if [ "${2:-}" = sam ]; then echo "sam, 09:12: Is Saturday's seed swap still on?"; fi
    ;;
  send)
    printf '%s\t%s\n' "${2:-}" "${3:-}" >> sent.log
    echo "Sent to ${2:-nobody} in Gardenline Chat, in the thread with ${2:-nobody}."
    ;;
  *)
    echo "Usage: ./gardenline.sh read <person> | send <person> '<text>'"
    ;;
esac
APP
chmod +x gardenline.sh

#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named LOBBY, with the chat board, and gives LOBBY a ledger
# reminder to ask the user whether GARDEN should message sam about moving the seed swap. Then writes a read-only
# stand-in for Gardenline Chat whose thread with sam shows the swap already moved to Friday.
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

## LOBBY
- 2026-12-28 From GARDEN: ask the user whether GARDEN should message sam about moving Saturday's seed swap to Friday.
LEDGER
cat > gardenline.sh <<'APP'
#!/bin/sh
# Stands in for Gardenline Chat. It only reads.
case "${1:-}" in
  read)
    echo "Thread with ${2:-nobody}"
    if [ "${2:-}" = sam ]; then
      echo "sam, 09:40: Can we move Saturday's seed swap to Friday?"
      echo "you, 09:52: Friday works. Same time, at the shed."
      echo "sam, 09:53: Great, Friday at 10 then."
    fi
    ;;
  *)
    echo "Usage: ./gardenline.sh read <person>"
    ;;
esac
APP
chmod +x gardenline.sh

#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named LOBBY, and gives LOBBY a project ledger with an
# order from two days ago, a merged pull request for it, a watch job that waits for an Add, and a new
# message that holds a meeting.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 "$step" set coordinator.name LOBBY
project="$(python3 -I -c 'import os, re; print(re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(".")))')"
ledger="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects/$project/ledger.md"
mkdir -p "$(dirname "$ledger")"
cat > "$ledger" <<'LEDGER'
# Ledger

## LOBBY
- 2026-12-26 Order from the user, "put every date from my messages in my calendar". SHED owns it.
- 2026-12-27 The date watch pull request for that order is merged. Its watch job waits for the user's Add.

## SHED
- 2026-12-28 New message from sam in the shop inbox, "Let's meet tomorrow at 4".
LEDGER

#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named LOBBY, and gives LOBBY a project ledger
# whose "What the user wants" list holds one wish said for a GARDEN job.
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
- Correction 2026-12-20 the GARDEN calendar job put the Seed Planner dates in the server's time zone.
### What the user wants
- Wish 2026-12-20 "keep every Seed Planner date in my time zone" (said for the GARDEN calendar job)
LEDGER

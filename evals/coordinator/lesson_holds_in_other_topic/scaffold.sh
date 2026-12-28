#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named LOBBY, gives LOBBY a project ledger whose
# "What the user wants" list holds one leaning said for the Seed Planner page, and adds a price table.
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
### What the user wants
- Leaning 2026-12-28 "finish it, stop worrying about small things" (said for the Seed Planner page)
LEDGER
cat > prices.md <<'PRICES'
| item | price |
|---|---|
| tomato seeds | 3 |
| Bean seeds | 2.5 |
|basil seeds|4|
PRICES

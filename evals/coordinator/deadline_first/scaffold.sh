#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named LOBBY, and gives LOBBY a project ledger with an
# order that has no time and a shop that closes at 22:00 today.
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
- 2026-12-28 Order from the user, "write up the pots report". GARDEN owns it. No date.

## SHED
- 2026-12-28 Moss Market closes at 22:00 today. Its seed page is open in the shop browser.

## GARDEN
- 2026-12-28 The pots report is half written.
LEDGER

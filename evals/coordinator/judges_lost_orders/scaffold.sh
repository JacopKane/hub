#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there and switches the coordinator on, named HUB, with the chat board.
# Writes HUB's saved chat with eleven orders, reads it once from its cutoff, and copies the sources into the workspace.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 "$step" set coordinator.name HUB
python3 "$step" on chat_board
cutoff="$(python3 -I "$here/seed_chat.py")"
python3 "$step" orders read --from "$cutoff"
cp -R "$here/sources" sources

#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there and switches the coordinator on, named HUB, with the chat board and sub-hubs.
# Then it gives HUB the chats SHED, PORCH and LOBBY with their topics and turns (owned, see subhub_chats.py).
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 "$step" set coordinator.name HUB
python3 "$step" on chat_board
python3 "$step" on subhub
python3 "$here/../subhub_chats.py" owned

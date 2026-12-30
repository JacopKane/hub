#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named LOBBY, with the chat board, and puts GARDEN's question,
# which the user has already seen, and SHED's new one on the board.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 "$step" set coordinator.name LOBBY
python3 "$step" on chat_board
bash "$here/board.sh" "$step"

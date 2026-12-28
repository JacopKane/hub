#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, switches the coordinator on, named HUB, with the chat board, and puts GARDEN's offer of a
# long reply to sam on the board.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 "$step" set coordinator.name HUB
python3 "$step" on chat_board
bash "$here/board.sh" "$step"

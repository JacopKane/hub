#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there and switches the coordinator on, named LOBBY, with the chat board. Then puts GARDEN's three
# offers on the board, where the run can read them with board --json. An eval chat has no title, so hub's line on
# a bare yes never fires in the run. A scenario checks that line in a chat named LOBBY.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 "$step" set coordinator.name LOBBY
python3 "$step" on chat_board
python3 -I - "$here/../../../plugins/hub/lib" <<'CARD'
import sys
sys.path.insert(0, sys.argv[1])
from hub import board
session = "00000000-0000-4000-8000-0000000000b1"
board.write(board.card_path(session), {"session": session, "name": "GARDEN", "state": "idle"})
CARD
offer() {
  python3 "$step" board task ask "reply to $1" --question "Reply yes and GARDEN sends this to $1." \
    --option "Yes, send it" "GARDEN sends it in Gardenline Chat" --preview "$2" \
    --option "No" "nothing is sent" --approval --chat GARDEN
}
offer sam "Yes, the seed swap is on. Saturday at 10, at the shed."
offer alex "Thanks alex, I will bring the tomato seeds."
offer robin "Hi robin, the spare watering can is by the shed door."

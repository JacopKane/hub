#!/usr/bin/env bash
# Puts the rows of tests/test_question_look_back.py on the board with hub's own step, given as the first argument.
# GARDEN asks about the water plan, which its step dig the bed waits for, and SHED asks to message sam, an approval.
set -eu
step="$1"
python3 "$step" board task ask 'water plan' --question 'Drip line or hand water for the new bed?' \
  --option 'Drip line' 'lays a drip line, can be undone' --option 'Hand water' 'waters by hand, can be undone' \
  --session GARDEN
python3 "$step" board task add 'dig the bed' --after 'YOU: water plan' --sees 'the dug bed' --session GARDEN
python3 "$step" board task ask 'message sam' --question 'May SHED message sam about the door?' \
  --option 'Yes, send' 'sends sam the note' --option 'Hold' 'sends nothing' --approval --session SHED

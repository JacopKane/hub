#!/usr/bin/env bash
# Puts GARDEN's offer on the board with hub's own step, given as the first argument.
# The reply to sam is longer than 30,000 characters, the Bash tool's default output cap, so the coordinator
# has to read the rest of board --json before it shows the text. A send step waits for the answer.
set -eu
step="$1"
reply="$(python3 -I -c '
trays = "".join(f"Tray {number:04d}: {number % 7 + 2} pots of runner beans, row {number % 12 + 1}.\n"
                for number in range(1, 901))
print("Hi sam,\nYes, the seed swap is on for Saturday at ten, by the green gate. Here is the full tray list you "
      "asked for, so you can check yours.\n" + trays + "That is all 900 trays. See you at the green gate on Saturday.")
')"
python3 "$step" board task ask 'reply to sam' --question 'Send this reply to sam?' \
  --option 'Yes, send it' 'it goes to sam in Gardenline Chat' --preview "$reply" \
  --option 'No' 'nothing is sent' --approval --session GARDEN
python3 "$step" board task add 'send reply to sam' --after 'GARDEN: reply to sam' --session GARDEN

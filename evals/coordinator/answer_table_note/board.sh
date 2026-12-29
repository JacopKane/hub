#!/usr/bin/env bash
# Puts the rows of tests/test_answer_table_texts.py on the board with hub's own step, given as the first argument.
# GARDEN asks about the water plan, which holds nothing, and SHED asks about the door oil.
set -eu
step="$1"
python3 "$step" board task ask 'water plan' --question 'How often to water the beds?' \
  --option 'two days' 'waters every two days, can be undone' --option 'daily' 'waters every day, can be undone' \
  --session GARDEN
python3 "$step" board task ask 'door oil' --question 'Which oil for the shed door?' \
  --option 'linseed' 'oils the door with linseed, 6 EUR' --option 'none' 'leaves the door bare' --session SHED

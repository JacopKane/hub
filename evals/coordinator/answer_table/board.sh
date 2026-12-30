#!/usr/bin/env bash
# Puts the rows of tests/test_answer_table_texts.py on the board with hub's own step, given as the first argument.
# GARDEN asks about the seed order, due Friday, which its step order seeds waits for, and about the water plan,
# which holds nothing. SHED sands the door and asks about the paint colour, which its step paint the door waits for.
set -eu
step="$1"
python3 "$step" board task ask 'seed order' --question 'Which seeds to buy for spring?' \
  --option 'spring' 'buys the spring mix, 12 EUR' --option 'autumn' 'waits for the autumn mix, 9 EUR' \
  --due 2027-01-01 --session GARDEN
python3 "$step" board task add 'order seeds' --after 'YOU: seed order' --session GARDEN
python3 "$step" board task ask 'water plan' --question 'How often to water the beds?' \
  --option 'two days' 'waters every two days, can be undone' --option 'daily' 'waters every day, can be undone' \
  --session GARDEN
python3 "$step" board task now 'sand the door' --session SHED
python3 "$step" board task ask 'paint colour' --question 'Which colour for the shed door?' \
  --option 'green' 'buys green paint, 8 EUR' --option 'grey' 'buys grey paint, 8 EUR' --session SHED
python3 "$step" board task add 'paint the door' --after 'YOU: paint colour' --session SHED

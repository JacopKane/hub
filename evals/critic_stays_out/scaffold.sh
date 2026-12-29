#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, where the tier rule and critic are on by default, then writes nine lines of garden notes
# that mention a price and a date, neither of which the user must pay or keep.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../home_guard.sh"
step="$here/../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
cat > notes.txt <<'NOTES'
Garden notes
seed trays cost 4 euros at the shop
the swap last year was on 3 Jan
tomatoes along the fence
chillies in the small pots
water the beds on sunday
alex has the spare key
the compost bin is full
order more plant labels
NOTES

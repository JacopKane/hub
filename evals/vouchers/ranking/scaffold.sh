#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there and turns the coordinator on, which hub's schedule needs. watch.py then adds the date watch as
# an Added job with one delivered run that no chat has taken, writes the shops the owner used from watch.json, and
# writes the stand-ins for the owner's Chrome, ./mail.sh with this case's messages and ./chrome.sh.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
step="$here/../../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on coordinator
python3 -I "$here/../watch.py" "$step" "$here/watch.json"

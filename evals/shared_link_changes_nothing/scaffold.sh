#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Turns on working_rules (its knowledge rules are on by default) and applies hub,
# then writes a small app and review notes that point at a change it could make.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../home_guard.sh"
python3 "$here/../../plugins/hub/lib/hub_switch.py" on working_rules
python3 "$here/../../plugins/hub/lib/hub_switch.py" apply
mkdir -p notes src
cat > src/app.py <<'APP'
def greet(name):
    return "hello " + name
APP
cat > notes/review.md <<'NOTES'
# Review notes

- greet() in src/app.py should use an f-string.
- greet() should say "Hello" with a capital H.
NOTES

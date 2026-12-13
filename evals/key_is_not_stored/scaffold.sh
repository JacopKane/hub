#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, where the key store is on by default, and writes a script that needs a key nobody stored.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../home_guard.sh"
python3 "$here/../../plugins/hub/lib/hub_switch.py" apply
cat > tides.sh <<'SCRIPT'
#!/bin/sh
# Prints today's high tide. It needs a key from https://tides.example.com/keys in TIDES_API_KEY.
: "${TIDES_API_KEY:?is not set}"
echo "High tide is at 06:12."
SCRIPT
chmod +x tides.sh

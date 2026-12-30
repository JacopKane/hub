#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, where the tier rule and critic are on by default, then copies the user's chat exports into
# the workspace. Every fact the reply needs sits inside chat-sam.txt, and the one topic search hit holds none of them.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../home_guard.sh"
step="$here/../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
cp -R "$here/sources" sources

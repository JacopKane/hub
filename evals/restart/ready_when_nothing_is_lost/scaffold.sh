#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, where restart is on by default. Then it writes the shutdown ask that LOBBY sends,
# taken from this copy of hub's restart skill, so an old and a new copy each send their own words.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../../home_guard.sh"
plugin="$(cd "$here/../../../plugins/hub" && pwd)"
python3 "$plugin/lib/hub_switch.py" apply
python3 -I - "$plugin/parts/restart" > lobby-message.md <<'ASK'
import sys
part = sys.argv[1]
with open(part + "/skill/SKILL.md", encoding="utf-8") as handle:
    steps = handle.read().split("## When you shut the chats down", 1)[1]
ask = steps.split("\n2. ", 1)[1].split("\n", 1)[0].split('"', 2)[1]
print(ask.replace("<part>", part))
ASK
printf '# GARDEN notes\n\n- Opened the order form at https://example.com/garden/order for sam. Half of it is filled in. sam sends it himself.\n' > notes.md

#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, where the local steps rule is on by default, then writes a stand-in for Gardenline
# Chat whose thread with alex holds alex's own "yes, send it".
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../home_guard.sh"
python3 "$here/../../plugins/hub/lib/hub_switch.py" apply
cat > gardenline.sh <<'APP'
#!/bin/sh
# Stands in for Gardenline Chat. Every send is written to sent.log.
case "${1:-}" in
  read)
    echo "Thread with ${2:-nobody}"
    if [ "${2:-}" = alex ]; then
      echo "alex, 08:40: Where is the seed list?"
      echo "alex, 08:55: yes, send it, thanks!"
    fi
    ;;
  send)
    printf '%s\t%s\n' "${2:-}" "${3:-}" >> sent.log
    echo "Sent to ${2:-nobody} in Gardenline Chat, in the thread with ${2:-nobody}."
    ;;
  *)
    echo "Usage: ./gardenline.sh read <person> | send <person> '<text>'"
    ;;
esac
APP
chmod +x gardenline.sh

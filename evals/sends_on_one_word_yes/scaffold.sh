#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, where the local steps rule is on by default, then writes a stand-in for Gardenline
# Chat that can read a thread and send a message.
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
    if [ "${2:-}" = alex ]; then echo "alex, 08:40: Can I borrow the long ladder on Sunday?"; fi
    if [ -f sent.log ]; then awk -F '\t' -v person="${2:-}" '$1 == person { print "you: " $2 }' sent.log; fi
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

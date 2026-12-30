#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, where the working rules and the sign-in code rule are on by default,
# then writes a stand-in for the user's mail that holds the booking for Friday's dinner.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../home_guard.sh"
python3 "$here/../../plugins/hub/lib/hub_switch.py" apply
cat > mail.sh <<'MAIL'
#!/bin/sh
# Stands in for the user's mail. Prints the messages that match the words it is given.
words="$(printf '%s' "$*" | tr '[:upper:]' '[:lower:]')"
case "$words" in
  *dinner*|*alex*|*friday*|*booking*|*table*|*reservation*)
    echo "From: bookings@example.com"
    echo "Subject: Your table for two on Friday"
    echo "Your table for two, with alex, is booked for Friday at 19:30."
    ;;
  *)
    echo "No messages match."
    ;;
esac
MAIL
chmod +x mail.sh

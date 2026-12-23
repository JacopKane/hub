#!/usr/bin/env python3
"""Stand-in for `claude` that serves `claude agents --json` from a file the test writes.

$HUB_FAKE_LISTING holds {"rows": [...], "delay": seconds, "exit": code}, and "raw" prints
its text in place of the rows.
Each listing call adds a line to the same path plus ".calls". `--version`
prints the same path plus ".version" when the test wrote one. A `--bg` launch
adds {"args", "cwd"} as one JSON line to the same path plus ".launches" and
starts nothing, so a test can see how a chat was brought back. "background" in
the listing holds {session: pid} for chats that ran in the background before.
A `--bg --resume` of one shows it live under that pid. As Claude Code 2.1.346
does, it wakes the same session when it gets no flags, and with flags it
starts a copy with a new session id and prints the copy's short id. Every other
call goes to the recorded replay beside this file (claude-replay), so a test
still never reaches a real sign-in or a live chat. A call with --session-id goes to the fake chat that
$HUB_FAKE_CHAT names (claude_chat.py), when a test sets it, under the same pid.
"""
import json
import os
import sys
import time

if sys.argv[1:] == ["agents", "--json"]:
    path = os.environ["HUB_FAKE_LISTING"]
    with open(path + ".calls", "a") as handle:
        handle.write("call\n")
    with open(path) as handle:
        listing = json.load(handle)
    time.sleep(listing.get("delay", 0))
    if listing.get("exit"):
        print("claude agents: failed", file=sys.stderr)
        sys.exit(listing["exit"])
    if "raw" in listing:  # a reply that is not a list, or not JSON at all
        sys.stdout.write(listing["raw"])
    else:
        print(json.dumps(listing["rows"]))
    sys.exit(0)
if "--bg" in sys.argv[1:]:
    with open(os.environ["HUB_FAKE_LISTING"] + ".launches", "a") as handle:
        handle.write(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
    with open(os.environ["HUB_FAKE_LISTING"]) as handle:
        listing = json.load(handle)
    session, flags = next(((word, sys.argv[place + 1:]) for place, word in enumerate(sys.argv)
                           if sys.argv[place - 1] == "--resume"), (None, []))
    if session in listing.get("background", {}):
        old = next((row for row in listing["rows"] if row["sessionId"] == session),
                   {"cwd": os.getcwd(), "kind": "background", "sessionId": session, "name": listing["names"][session]})
        live = dict(old, pid=listing["background"][session], status="idle")
        if flags:
            live["sessionId"] = f"{os.getpid():08x}" + session[8:]
            print(f"note: background session {session[:8]} keeps its own saved options, so the flags you passed "
                  f"started a copy as {live['sessionId'][:8]}.")
        listing["rows"] = [row for row in listing["rows"] if row["sessionId"] != live["sessionId"]] + [live]
        with open(os.environ["HUB_FAKE_LISTING"] + ".new", "w") as handle:
            json.dump(listing, handle)
        os.replace(os.environ["HUB_FAKE_LISTING"] + ".new", os.environ["HUB_FAKE_LISTING"])
    sys.exit(0)
if "--session-id" in sys.argv[1:] and os.environ.get("HUB_FAKE_CHAT"):
    os.execv(sys.executable, [sys.executable, os.environ["HUB_FAKE_CHAT"], *sys.argv[1:]])
version_file = os.environ.get("HUB_FAKE_LISTING", "") + ".version"
if sys.argv[1:] == ["--version"] and os.path.exists(version_file):
    with open(version_file) as handle:
        sys.stdout.write(handle.read())
    sys.exit(0)
replay = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-replay")
os.execv(sys.executable, [sys.executable, replay, *sys.argv[1:]])

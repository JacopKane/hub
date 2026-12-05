"""The coordinator's closed named chats, so a chat that owned a topic comes back instead of a fresh one.

    chats find [words] [--json]
    chats resume <session>

`chats find` lists the named chats that do not run now and were active in the
last days (coordinator.resume_first.days), at most ten. A chat whose name the
words call comes first, then the most recent. Each row gives the name, the
session id, when it was last active, its working folder and its size.

`chats resume` brings one back under its own name, in its own folder, with its
last permission mode and model. In tmux it opens a new window next to the
caller's pane, and in iTerm a new tab next to the caller's tab. Anywhere else,
or when no tab opens, it resumes in the background. It waits until the chat
listing shows the chat and prints where to send the work.

Only names, ids, times, folders, sizes, modes and models are read out of a
transcript. Nothing here prints its messages.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import clock, closed_chats, resolve, sessions  # noqa: E402
from hub.adapters import terminal  # noqa: E402

SWITCH = "coordinator.resume_first"
DAYS = closed_chats.DAYS
CARRIED_MODES = ("acceptEdits", "plan", "auto")  # never bypassPermissions or dontAsk; default needs no flag
MODEL = re.compile(r"[A-Za-z0-9._\[\]-]+")
LAUNCH_SECONDS = 30
WAIT_SECONDS = 60  # HUB_CHATS_RESUME_WAIT may set another
POLL_SECONDS = 0.5


def flag_values():
    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]

    def value(flag_id):
        return (flags.get(flag_id) or {}).get("value")

    days = value(f"{SWITCH}.days")
    days = days if isinstance(days, int) and not isinstance(days, bool) and days > 0 else DAYS
    name = value("coordinator.name")
    return days, name if isinstance(name, str) and name.strip() else closed_chats.COORDINATOR_NAME


def found_rows(words, days, own_name):
    now = clock.epoch()
    live = closed_chats.live_names(sessions.listing())
    rows = closed_chats.closed_chats(closed_chats.projects_folder(), now, closed_chats.call_words(" ".join(words)),
                                     live, days, own_name)
    return [{"name": row["name"], "session": row["session"], "active": closed_chats.ago(now - row["active"]),
             "folder": row["cwd"], "size": closed_chats.size_text(row["size"])} for row in rows]


def find(words, as_json):
    days, own_name = flag_values()
    rows = found_rows(words, days, own_name)
    if as_json:
        print(json.dumps(rows))
    elif not rows:
        print(f"No closed named chat was active in the last {days} days.")
    else:
        for row in rows:
            print("\t".join(str(row[key]) for key in ("name", "session", "active", "folder", "size")))
    return 0


def carried_flags(chat):
    flags = []
    if chat.get("mode") in CARRIED_MODES:
        flags += ["--permission-mode", chat["mode"]]
    if chat.get("model") and MODEL.fullmatch(chat["model"]):
        flags += ["--model", chat["model"]]
    return flags


def caller_location():
    """Where the caller runs: its tmux pane, its iTerm tab, or None."""
    if os.environ.get("TMUX") and os.environ.get("TMUX_PANE"):
        return {"kind": "tmux", "server": os.environ.get("HUB_TMUX_SERVER") or None,
                "pane": os.environ["TMUX_PANE"]}
    tab = os.environ.get("ITERM_SESSION_ID") or ""
    if os.environ.get("TERM_PROGRAM") == "iTerm.app" and ":" in tab:
        return {"kind": "iterm", "session": tab.split(":", 1)[1]}
    return None


def wait_seconds():
    try:
        return float(os.environ.get("HUB_CHATS_RESUME_WAIT") or WAIT_SECONDS)
    except ValueError:
        return WAIT_SECONDS


def launched(chat, flags):
    """Start the chat next to the caller, else in the background. Returns a line saying why not, or None."""
    location = caller_location()
    row = {"kind": "interactive", "session": chat["session"], "name": chat["name"], "flags": flags,
           "cwd": chat["cwd"]}
    if location and terminal.open_tab(location, sessions.resume_command(row)):
        return None
    try:
        result = subprocess.run(["claude", "--bg", "--resume", chat["session"], *flags], cwd=chat["cwd"],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=LAUNCH_SECONDS)
    except (OSError, subprocess.SubprocessError) as error:
        return f"The background resume of {chat['name']} did not start ({type(error).__name__})."
    if result.returncode != 0:
        return f"The background resume of {chat['name']} exited {result.returncode}."
    return None


def resume(session):
    if sessions.SAFE_ID.search(session):
        print("A session id holds only letters, digits, hyphens and underscores.", file=sys.stderr)
        return 2
    chat = closed_chats.chat_by_session(closed_chats.projects_folder(), session)
    if chat is None:
        print(f"No named chat with session {session} and a known folder was found. Run chats find to see them.",
              file=sys.stderr)
        return 1
    if not os.path.isdir(chat["cwd"]):
        print(f"The folder of {chat['name']}, {chat['cwd']}, is gone, so it was not resumed.", file=sys.stderr)
        return 1
    live = sessions.find_live(chat["name"], sessions.listing(max_age=0))
    if live:
        print(f"{chat['name']} already runs. Send it the work with SendMessage to {live['address']}.")
        return 0
    problem = launched(chat, carried_flags(chat))
    if problem:
        print(problem, file=sys.stderr)
        return 1
    end = time.time() + wait_seconds()
    while True:
        live = sessions.find_live(chat["name"], sessions.listing(max_age=0))
        if live:
            print(f"{chat['name']} is back. Send it the work with SendMessage to {live['address']}.")
            return 0
        if time.time() >= end:
            break
        time.sleep(POLL_SECONDS)
    print(f"{chat['name']} was started but did not show in the chat listing within {wait_seconds():.0f} s.",
          file=sys.stderr)
    return 1


def main(argv):
    parser = argparse.ArgumentParser(prog="chats")
    verbs = parser.add_subparsers(dest="verb", required=True)
    command = verbs.add_parser("find")
    command.add_argument("words", nargs="*")
    command.add_argument("--json", action="store_true")
    command = verbs.add_parser("resume")
    command.add_argument("session")
    args = parser.parse_args(argv)
    if args.verb == "find":
        return find(args.words, args.json)
    return resume(args.session)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

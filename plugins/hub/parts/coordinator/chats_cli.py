"""The coordinator's closed named chats, so a chat that owned a topic comes back instead of a fresh one.

    chats find [words] [--json]
    chats resume <session>
    chats dispose <session>

`chats find` lists the named chats that do not run now and were active in the
last days (coordinator.resume_first.days), at most ten. A chat whose name the
words call comes first, then the most recent. Each row gives the name, the
session id, when it was last active, its working folder and its size. When the
chat listing fails, it lists nothing, since it can not tell which chats run.

`chats resume` brings one back under its own name, in its own folder, with its
last permission mode and model. In tmux it opens a new window next to the
caller's pane, and in iTerm a new tab next to the caller's tab. Anywhere else,
or when no tab opens, it resumes in the background. It waits until the chat
listing shows the chat and prints where to send the work. A chat counts as
running when a live row has its session, in the background too and under any
name, or has its name. Resume starts nothing while the chat runs, while the
chat listing fails, or while a restart or shutdown runs, so it never starts a
second copy of one chat.

`chats dispose` closes one of the coordinator's idle chats safely, through
restart's shutdown of that one chat, which chats resume undoes. It stops
nothing until the chat has said it is ready to close. Until then it prints the
message that asks the chat. It refuses the coordinator itself, a chat the
coordinator did not start, bring back or give work to, a chat that is not
live, and a name another chat shares, background chats included. It also
refuses any time the idle sweep or restart is off, another restart runs, or
another chat's answer to a restart is still fresh.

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

from hub import clock, closed_chats, files, idle_chats, resolve, sessions  # noqa: E402
from hub.adapters import terminal  # noqa: E402

SWITCH = "coordinator.resume_first"
IDLE_SWITCH = "coordinator.idle_sweep"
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


def found_rows(words, days, own_name, listed):
    now = clock.epoch()
    live = closed_chats.live_names(listed)
    rows = closed_chats.closed_chats(closed_chats.projects_folder(), now, closed_chats.call_words(" ".join(words)),
                                     live, days, own_name)
    return [{"name": row["name"], "session": row["session"], "active": closed_chats.ago(now - row["active"]),
             "folder": row["cwd"], "size": closed_chats.size_text(row["size"])} for row in rows]


def find(words, as_json):
    days, own_name = flag_values()
    listed = sessions.listing()
    if listed is None:
        return refused("The chat listing (claude agents --json) failed, so hub can not tell which chats are "
                       "closed. Nothing was listed.")
    rows = found_rows(words, days, own_name, listed)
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


def running_chat(chat, rows):
    """The chat's live copy with the address to send it work, or None: by its session first, then by its name."""
    for live in sessions.live_rows_of(chat["session"], rows):
        return dict(live, address=live["address"] or live["name"] or live["session"])
    return sessions.find_live(chat["name"], rows)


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
    restart, _ = restart_module()
    if restart_runs(restart):
        return refused("A restart or shutdown runs now, so nothing was started. Try again when it has ended.")
    rows = sessions.listing(max_age=0)
    if rows is None:
        return refused(f"hub could not read the chat listing, so it can not tell whether {chat['name']} runs. "
                       "Nothing was started.")
    live = running_chat(chat, rows)
    if live:
        print(f"{chat['name']} already runs. Send it the work with SendMessage to {live['address']}.")
        return 0
    problem = launched(chat, carried_flags(chat))
    if problem:
        print(problem, file=sys.stderr)
        return 1
    end = time.time() + wait_seconds()
    while True:
        live = running_chat(chat, sessions.listing(max_age=0))
        if live:
            print(f"{chat['name']} is back. Send it the work with SendMessage to {live['address']}.")
            return 0
        if time.time() >= end:
            break
        time.sleep(POLL_SECONDS)
    print(f"{chat['name']} was started but did not show in the chat listing within {wait_seconds():.0f} s.",
          file=sys.stderr)
    return 1


def idle_switch_runs():
    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
    return bool((flags.get(IDLE_SWITCH) or {}).get("runs"))


def restart_module():
    """restart.py from its own part folder, for its answers and its lock."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "restart", "restart.py")
    spec = importlib.util.spec_from_file_location("hub_restart_part", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def restart_runs(restart):
    """Whether a restart or shutdown runs now: its lock holds the pid of a live run."""
    lock = (files.read_text(files.state_path(os.path.join(restart.FOLDER, "lock"))) or "").strip()
    return lock.isdigit() and restart.runs(int(lock))


def refused(line):
    print(line, file=sys.stderr)
    return 1


def restart_name(row):
    """The name restart's `--only` matches a row by: its name, else its chat's title, else its short id."""
    data = sessions.record(row["sessionId"]) or {}
    title = data.get("title") if data.get("pid") == row.get("pid") else None
    return row.get("name") or title or row["sessionId"][:8]


def same_name_rows(name, rows):
    """Every row a restart limited to this name would pick, background chats too."""
    return [row for row in rows if isinstance(row, dict) and row.get("sessionId")
            and sessions.same_name(restart_name(row), name)]


def dispose_row(rows, session):
    """The row the idle sweep names for this session, its chat in a terminal when there is one, else its first row."""
    return sessions.row_for(rows, session, prefer=idle_chats.usable)


def dispose_refusal(session, state, rows, own_name, restart):
    """The one line that says why the chat may not be closed now, or None."""
    data = sessions.record(session) or {}
    row = dispose_row(rows, session)
    if data.get("coordinator") or (row and sessions.same_name(row.get("name"), own_name)):
        return f"{own_name} is the coordinator, so dispose never closes it."
    if session not in state["chats"]:
        return (f"Session {session} is not a chat the coordinator started, brought back or gave work to, "
                "so dispose leaves it alone.")
    if row is None or not idle_chats.usable(row):
        return f"Session {session} is not a live named chat in its own terminal, so there is nothing to close."
    if len(restart.one_row_per_chat(same_name_rows(row["name"], rows))) > 1:
        return f"More than one live chat is named {row['name']}, so a stop by that name could reach the other one."
    if restart.flag_values(os.getcwd())[restart.PART] != "on":
        return "Dispose closes a chat through restart, and the restart part is off. Say \"turn on restart\" first."
    if restart_runs(restart):
        return "Another restart or shutdown runs now, so nothing was stopped. Try again when it has ended."
    others = set(restart.answers("restart")) | set(restart.answers("shutdown"))
    if others - {session}:
        return ("Another chat has a fresh answer to a restart, which a shutdown would use up, so nothing was "
                "stopped. Try again when that restart has run.")
    return None


def dispose(session):
    if sessions.SAFE_ID.search(session):
        return refused("A session id holds only letters, digits, hyphens and underscores.")
    _, own_name = flag_values()
    if not idle_switch_runs():
        return refused("The idle sweep is off, so dispose closes nothing. Say \"turn on the idle sweep\" first.")
    path = files.state_path(idle_chats.STATE)
    state = idle_chats.cleaned(files.read_json(path))
    rows = sessions.listing(max_age=0)
    if rows is None:
        return refused("The chat listing (claude agents --json) failed, so nothing was stopped.")
    restart, restart_path = restart_module()
    problem = dispose_refusal(session, state, rows, own_name, restart)
    if problem:
        return refused(problem)
    name = dispose_row(rows, session)["name"]
    ready = restart.answers("shutdown").get(session) or {}
    if ready.get("answer") != "ready":
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "text", "idle_dispose_ask.md"),
                  encoding="utf-8") as handle:
            ask = files.fill_step(handle.read().strip())
        print(ask.format(chat=name, restart=f"python3 -I {restart_path}", session=session))
        return 0
    with files.locked(idle_chats.LOCK):
        current = idle_chats.cleaned(files.read_json(path))
        files.write_json(path, idle_chats.acted(current, session, name, "dispose"))
    caller = next((data["session"] for data in sessions.records()
                   if data.get("coordinator") and sessions.is_alive(data)), None)
    command = [sys.executable, "-I", restart_path, "shutdown", "--only", name, *(["--caller", caller] if caller else [])]
    result = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


def main(argv):
    parser = argparse.ArgumentParser(prog="chats")
    verbs = parser.add_subparsers(dest="verb", required=True)
    command = verbs.add_parser("find")
    command.add_argument("words", nargs="*")
    command.add_argument("--json", action="store_true")
    command = verbs.add_parser("resume")
    command.add_argument("session")
    command = verbs.add_parser("dispose")
    command.add_argument("session")
    args = parser.parse_args(argv)
    if args.verb == "find":
        return find(args.words, args.json)
    if args.verb == "dispose":
        return dispose(args.session)
    return resume(args.session)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

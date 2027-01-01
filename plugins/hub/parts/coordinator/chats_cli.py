"""The coordinator's closed named chats, so a chat that owned a topic comes back instead of a fresh one.

    chats find [words] [--json]
    chats resume <session>
    chats dispose <session or name> [<session or name> ...]
    chats keep <session or name> '<why>'
    chats folder [<path> ...]
    chats load
    chats subhub <name>

`chats find` lists the named chats that do not run now and were active in the
last days (coordinator.resume_first.days), at most ten. A chat whose name the
words call comes first, then the most recent. Each row gives the name, the
session id, when it was last active, its working folder and its size. A live
chat the words call by name gets a line after the rows that says it runs now
and gives its session, so a lookup of a running chat does not come back empty.
The JSON form lists only the closed chats. When the chat listing fails, it
lists nothing, since it can not tell which chats run.

`chats resume` brings one back under its own name, in its own folder, with its
last permission mode and model. A folder inside Claude Code's projects folder
is never used, and the chat comes back in home instead. In tmux it opens a new
window next to the caller's pane, and in iTerm a new tab next to the caller's
tab, both behind the tab the user has in front, so the view stays where it
was. Anywhere else, or when no tab opens, it resumes in the background. When
the terminal does not answer in time, the new tab may already hold the chat.
Resume then starts nothing else, waits for the chat, and says to look at that
tab if it does not show. For UNSURE_SECONDS after that, another resume of the
chat opens no tab, unless the listing shows it, and says when the hold ends.
The note behind that hold is written before the terminal is asked, so a
resume stopped while it waits holds back the next one too. It waits until the
chat listing shows the chat and prints where to send the work.
A chat that ran in the background before gets no flags there, since Claude Code
would start a copy with a new session id. Without flags it wakes with the
options Claude Code saved for it. When those skip permissions or can not be
read, or the listing no longer has the chat's ended row, it gets flags that do
not, and comes back as a copy. When a shutdown took the chat's entry and its
saved options away with `claude rm`, it gets the copy the shutdown kept, and
the copy is deleted once the chat is back. Resume waits for a copy and prints its session.
In a tab Claude Code does not use the saved options, so the command there
carries them, with the same rules. Resume prints which saved options are lost.
The chat comes back in the background when that command is too long to type,
holds a control key, or holds a value in JSON, which can be a secret.
A chat counts as running when a live row has its session, in the background
too and under any name, or has its name in a terminal, or has its name and
folder in the background. The last one finds the running copy of a chat, and
resume prints the copy's session. Resume starts nothing while the chat
runs, while the chat listing fails, or while a restart or shutdown runs, so it
never starts a second copy of one chat.

`chats dispose` closes the coordinator's idle chats in one restart shutdown,
which chats resume undoes. Each chat is a session id or the name of one live
chat, also one started outside hub, and a name that more than one live chat
has is refused. A chat is stopped when it has said it is ready to close.
With restart.idle_without_answer at always, the default, a chat that gave no
answer is also stopped when restart's plan finds it idle with nothing to
lose, and the shutdown checks it again before the stop. Any other chat gets
the message that asks it. When
auto mode refused the chat's ready, that is its no: dispose stops nothing,
says to keep it open and tell the user, and asks it again only after the user
types in it (lib/hub/restart_answers.py). When auto mode refused the
coordinator's own dispose of a chat, dispose and a shutdown leave that chat,
even after its ready, and print no ask, until the user types in it. Dispose
refuses the coordinator itself, a chat the coordinator did not start, bring
back or give work to, a chat that is not live, a name with a comma, and a name
another chat shares, background chats included. A chat open in several tabs
is refused with the tab count. The whole call is refused when an id is bad,
the chat listing fails, restart is off, or another restart runs. The shutdown
names only the chats it closes, so it uses up only their answers, and a hold
or ready from any other chat still counts. The idle sweep switch turns off
only the reminders, so dispose works with it on or off.

`chats keep` records why an idle chat stays open, for when closing it would
lose something that a later chat could not continue. It is never for a chat
that has nothing left to do. While the reason stands, the idle sweep leaves the
chat alone. It ends when the chat works again, gets a step or is closed, and
after 12 hours at the latest (lib/hub/idle_chats.py). Only the coordinator may
run it, only for one of its own live chats, and an empty reason is refused. It
works with restart off too, and while another restart runs.

`chats folder` prints a folder Claude Code already trusts, for a new chat to
start in, so no trust window comes up that someone would have to press. When
it is given paths it tries only those. With none, it tries the folder the
calling chat started in, then the folders the other live chats started in. It
prints the first one Claude Code's own record trusts (lib/hub/trust.py). The home folder never
counts, since Claude Code never saves trust there. When none is trusted it
prints one line and fails. It only reads that record and never writes it.

`chats load` prints, for the last six hours, how many of the coordinator's
turns each chat started with its idle notice or a message, and how many the
user typed. It prints how long each of the coordinator's idle chats has
waited, each live sub-hub with the open topics in its domain, and the
coordinator's permission mode next to the one a sub-hub would start in. It
gives counts and facts, never advice, and writes nothing.

`chats subhub` starts a background chat with that name as a sub-hub for the
open topics in the domain of the same name (topics open --domain). It starts
in a folder `chats folder` would print, with the coordinator's carried mode
and model (carried_flags), `--permission-mode default` when no mode is
carried, and the coordinator's own `--effort` when its value is a plain word.
No other start word of the coordinator passes, since one can hold a secret.
Its first line says to load hub-subhub and names its chats. The step then
marks the chat's record with the domain and records it as the coordinator's
chat, so `chats dispose` can close it. Only this step writes that mark. When
`claude --bg` prints no short id, or the listing does not show the chat within
the wait, the step writes the name mark a `claude -n` launch gets, so the
coordinator's next prompt after it shows takes it as its own chat and
`chats dispose` can close it. When the sub-hub it started runs, it starts no
second one and prints its address. When any other live chat has the name, it
says the name is taken and starts, marks and records nothing. An ended
background chat with no pid does not count.

Only names, ids, times, folders, sizes, modes and models are read out of a
transcript. Nothing here prints its messages.
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import (board, clock, closed_chats, files, idle_chats, links, resolve, restart_answers,  # noqa: E402
                 sessions, tasks, trust)
from hub.adapters import terminal  # noqa: E402

CARRIED_MODES = ("acceptEdits", "plan", "auto")  # never bypassPermissions or dontAsk; default needs no flag
SKIPS_PERMISSIONS = re.compile(r"bypassPermissions|dontAsk|skip-permissions")  # in any spelling of a saved option
MODEL = re.compile(r"[A-Za-z0-9._\[\]-]+")
FLAG_NAME = re.compile(r"--[A-Za-z][A-Za-z-]{1,40}")  # any other word may be a value, which can hold a secret
LAUNCH_SECONDS = 30
STARTED = re.compile(r"backgrounded · ([0-9a-f]{8})")  # Claude Code adds " · <name>" after the short id
WAIT_SECONDS = 60  # HUB_CHATS_RESUME_WAIT may set another
POLL_SECONDS = 0.5
UNSURE_SECONDS = 300  # how long a resume whose new tab did not answer stops another resume of that chat
TYPED_BYTES = 1000  # macOS cuts a line at 1,024 bytes when it is typed before the new tab's shell is ready


def flag_values():
    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]

    def value(flag_id):
        return (flags.get(flag_id) or {}).get("value")

    name = value("coordinator.name")
    name = name if isinstance(name, str) and name.strip() else closed_chats.COORDINATOR_NAME
    return closed_chats.days_set(flags), name


def found_rows(words, days, own_name, listed):
    now = clock.epoch()
    live = closed_chats.live_names(listed)
    rows = closed_chats.closed_chats(closed_chats.projects_folder(), now, closed_chats.call_words(" ".join(words)),
                                     live, days, own_name)
    return [{"name": row["name"], "session": row["session"], "active": closed_chats.ago(now - row["active"]),
             "folder": row["cwd"], "size": closed_chats.size_text(row["size"])} for row in rows]


def running_rows(words, own_name, listed):
    """The live chats the words call by name, one per session, with the coordinator left out."""
    call = closed_chats.call_words(" ".join(words))
    found = {}
    for row in listed:
        if not isinstance(row, dict) or not isinstance(row.get("sessionId"), str):
            continue
        name = row.get("name")
        if (closed_chats.live_names([row]) and closed_chats.names_call(name, call)
                and not sessions.same_name(name, own_name)):
            found.setdefault(row["sessionId"], name)
    return sorted(found.items(), key=lambda item: (item[1].lower(), item[0]))


def find(words, as_json):
    days, own_name = flag_values()
    listed = sessions.listing()
    if listed is None:
        return refused("The chat listing (claude agents --json) failed, so hub can not tell which chats are "
                       "closed. Nothing was listed.")
    rows = found_rows(words, days, own_name, listed)
    if as_json:
        print(json.dumps(rows))
        return 0
    if not rows:
        print(f"No closed named chat was active in the last {days} days.")
    for row in rows:
        print("\t".join(str(row[key]) for key in ("name", "session", "active", "folder", "size")))
    for session, name in running_rows(words, own_name, listed):
        print(f"{name} runs now (session {session}), so it is not in this list of closed chats.")
    return 0


def carried_flags(chat):
    flags = []
    if chat.get("mode") in CARRIED_MODES:
        flags += ["--permission-mode", chat["mode"]]
    if chat.get("model") and MODEL.fullmatch(chat["model"]):
        flags += ["--model", chat["model"]]
    return flags


def resume_flags(chat, row, restart):
    """(the flags for a resume in a tab, the flags for one in the background, what lost_options says of both). row
    is the chat's ended background row, or None.

    A chat with no such row and no saved options gets the options a shutdown kept for it before `claude rm` took its
    entry away (restart.keep_options). With no such copy it gets only the carried flags. It either never ran in the
    background, or its entry was taken away by another way, and hub can not tell which, so no line says they are
    lost. Any other chat also gets the options Claude Code saved for it, with the carried mode in place of the saved
    one, or the default mode when none is carried. In the background it gets no flags while it has its row, so it
    wakes as itself with its saved options, unless those skip permissions or can not be read. A copy has only the
    flags on the line, so it gets the chat's name too. When a saved option still skips permissions inside its value,
    such as in the JSON of --agents, the chat gets none of them."""
    carried = carried_flags(chat)
    short_id = (row or {}).get("id") or chat["session"][:8]
    if row is None and not os.path.lexists(os.path.join(links.claude_dir(), "jobs", short_id, "state.json")):
        kept = restart.kept_flags(chat["session"])
        if kept is None:
            return carried, carried, None
        saved, unknown = kept
    else:
        saved, unknown = restart.saved_flags(short_id)
    kept = restart.set_flags(restart.without_mode(saved), {"model": "keep"} if "--model" in carried else {})
    lost = lost_options(unknown)
    if any(map(SKIPS_PERMISSIONS.search, kept)):
        kept = []
        lost = ". hub left out its saved options, because one skips permissions, so any tool limit it had is gone."
    flags = kept + ([] if "--permission-mode" in carried else ["--permission-mode", "default"]) + carried
    wakes = row is not None and unknown is not None and not any(map(SKIPS_PERMISSIONS.search, saved + unknown))
    return flags, [] if wakes else ["-n", chat["name"], *flags], lost


def lost_options(unknown):
    """The end of the line that says which saved options a chat has no more, or None when it lost none."""
    if unknown is None:
        return ". hub could not read its saved options, so any tool limit it had is gone."
    names = dict.fromkeys(name if FLAG_NAME.fullmatch(name) else "an option with no clear name"
                          for name in unknown if not SKIPS_PERMISSIONS.search(name))
    return f" without {' and '.join(names)}, which hub does not know." if names else None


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


def can_be_typed(line, flags, restart):
    """Whether the line arrives whole in a new tab and shows no value in JSON, which can be a secret, there or in the
    shell's history."""
    return len(line.encode()) < TYPED_BYTES and restart.flags_problem([line], []) is None and \
        restart.without_json(flags) == flags


def tab_unsure_line(chat):
    return (f"The new tab or window for {chat['name']} did not answer, so nothing else was started. Look at it "
            "before you try again.")


def unsure_path(session):
    return files.state_path(os.path.join(sessions.FOLDER, session + ".resume.unsure"))


def tab_held_line(chat, seconds_left):
    minutes = max(1, -(-int(seconds_left) // 60))
    return (f"Nothing was started this time, because the new tab or window for {chat['name']} did not answer a short "
            f"while ago. Look at it, or try again in about {minutes} minute{'' if minutes == 1 else 's'}.")


def unsure_seconds_left(session, now):
    """How long a resume of this session that met a new tab with no answer still holds back the next one, else 0.
    A missing, broken or future note counts as none."""
    try:
        left = UNSURE_SECONDS - (now - float(files.read_text(unsure_path(session)) or "nan"))
    except (OSError, ValueError):
        return 0
    return left if 0 < left <= UNSURE_SECONDS else 0


def forget_unsure(session):
    try:
        os.unlink(unsure_path(session))
    except FileNotFoundError:
        pass


def launched(chat, tab_flags, flags, restart):
    """Start the chat next to the caller with tab_flags, else in the background with flags. Returns (why not, the
    copy's short id, the flags it got, whether the new tab gave no answer in time). The first two are None when there
    is none. A tab is left out when its line is not safe to type (can_be_typed). A tab that gave no answer may hold
    the chat, so nothing starts in the background then, and its note stays to hold back the next resume."""
    location = caller_location()
    row = {"kind": "interactive", "session": chat["session"], "name": chat["name"], "flags": tab_flags,
           "cwd": chat["cwd"]}
    line = sessions.resume_command(row)
    tab = bool(location) and can_be_typed(line, tab_flags, restart)
    if tab:  # written before the terminal is asked, so a resume stopped while it waits still holds back the next one
        try:
            files.write_text(unsure_path(chat["session"]), str(clock.epoch()))
        except OSError as error:
            return (f"hub could not write the note that holds back a second resume of {chat['name']} "
                    f"({type(error).__name__}), so nothing was started."), None, tab_flags, False
    opened = terminal.open_tab_result(location, line) if tab else None
    if tab and opened != "unsure":
        forget_unsure(chat["session"])
    if opened in ("typed", "unsure"):
        return None, None, tab_flags, opened == "unsure"
    try:
        result = subprocess.run(["claude", "--bg", "--resume", chat["session"], *flags], cwd=chat["cwd"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                timeout=LAUNCH_SECONDS)
    except (OSError, subprocess.SubprocessError) as error:
        return f"The background resume of {chat['name']} did not start ({type(error).__name__}).", None, flags, False
    if result.returncode != 0:
        return f"The background resume of {chat['name']} exited {result.returncode}.", None, flags, False
    copied = restart.COPY_NOTE.search(result.stdout + result.stderr)
    return None, copied.group(1) if copied else None, flags, False


def running_chat(chat, rows, copy=None):
    """The live chat with the address to send it work, or None: by its session first, then by its name in a
    terminal, then as a copy, a background chat with its name in its folder. With the short id of a copy, only that
    copy counts."""
    session = (sessions.copy_row(rows, copy) or {}).get("sessionId") if copy else chat["session"]
    for live in sessions.live_rows_of(session, rows):
        return dict(live, address=live["address"] or live["name"] or live["session"])
    if copy:
        return None
    in_terminal = sessions.find_live(chat["name"], rows)
    if in_terminal:
        return in_terminal
    copies = [dict(row, kind="interactive") for row in rows or [] if isinstance(row, dict)
              and row.get("kind") == "background" and isinstance(row.get("cwd"), str)
              and os.path.realpath(row["cwd"]) == os.path.realpath(chat["cwd"])]
    found = sessions.find_live(chat["name"], copies)
    return dict(found, copy=True) if found else None


def resume(session):
    if sessions.SAFE_ID.search(session):
        print("A session id holds only letters, digits, hyphens and underscores.", file=sys.stderr)
        return 2
    chat = closed_chats.chat_by_session(closed_chats.projects_folder(), session)
    if chat is None:
        print(f"No named chat with session {session} and a known folder was found. Run chats find to see them.",
              file=sys.stderr)
        return 1
    chat = dict(chat, cwd=closed_chats.resume_folder(session, chat["cwd"]))
    if not os.path.isdir(chat["cwd"]):
        print(f"The folder of {chat['name']}, {chat['cwd']}, is gone, so it was not resumed.", file=sys.stderr)
        return 1
    # Held until the chat shows in the listing, so a second resume of it waits and then finds it running.
    with files.locked(os.path.join(sessions.FOLDER, session + ".resume.lock")):
        return brought_back(chat)


def brought_back(chat):
    """Start the chat unless it runs, and wait until the listing shows it. Returns the exit code."""
    restart, _ = restart_module()
    if restart_runs(restart):
        return refused("A restart or shutdown runs now, so nothing was started. Try again when it has ended.")
    rows = sessions.listing(max_age=0)
    if rows is None:
        return refused(f"hub could not read the chat listing, so it can not tell whether {chat['name']} runs. "
                       "Nothing was started.")
    live = running_chat(chat, rows)
    if live:
        forget_unsure(chat["session"])
        print(f"{chat['name']} already runs. Send it the work with SendMessage to {live['address']}.")
        if live.get("copy"):  # the schedule reads this session too (schedule.worker_result)
            print(f"It runs with the session {live['session']}.")
        return 0
    held = unsure_seconds_left(chat["session"], clock.epoch())
    if held:
        return refused(tab_held_line(chat, held))
    ended = next((row for row in rows if isinstance(row, dict) and row.get("sessionId") == chat["session"]
                  and row.get("kind") == "background"), None)
    tab_flags, background_flags, lost = resume_flags(chat, ended, restart)
    problem, copy, flags, unsure = launched(chat, tab_flags, background_flags, restart)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    end = time.monotonic() + wait_seconds()  # stands still while the machine sleeps
    while True:
        live = running_chat(chat, sessions.listing(max_age=0), copy)
        if live:
            forget_unsure(chat["session"])
            restart.drop_kept_options(chat["session"])
            print(f"{chat['name']} is back. Send it the work with SendMessage to {live['address']}.")
            if copy:
                print(f"Claude Code started it as a copy with the session {live['session']}.")
            if flags and lost:  # the schedule finds this line in the output by its words (schedule.worker_result)
                print(f"{chat['name']} is back{' as a copy' if copy else ''}{lost}")
            return 0
        if time.monotonic() >= end:
            break
        time.sleep(POLL_SECONDS)
    if unsure:
        return refused(tab_unsure_line(chat))
    print(f"{chat['name']} was started but did not show in the chat listing within {wait_seconds():.0f} s.",
          file=sys.stderr)
    return 1


def restart_module():
    """restart.py from its own part folder, for its answers and its lock."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "restart", "restart.py")
    spec = importlib.util.spec_from_file_location("hub_restart_part", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def restart_runs(restart):
    """Whether a restart or shutdown runs now."""
    return restart.running_now() is not None


def refused(line):
    print(line, file=sys.stderr)
    return 1


def restart_name(row):
    """The name restart's `--only` matches a row by: its name, else its chat's title, else its short id."""
    data = sessions.record(row["sessionId"]) or {}
    title = data.get("title") if data.get("pid") == row.get("pid") else None
    return row.get("name") or title or row["sessionId"][:8]


def same_name_rows(name, rows):
    """Every running chat's row a restart limited to this name would pick, background chats too. An ended background
    chat stays in the listing with no pid, and does not count."""
    return [row for row in rows if isinstance(row, dict) and row.get("sessionId") and row.get("pid")
            and sessions.same_name(restart_name(row), name)]


def dispose_row(rows, session):
    """The row the idle sweep names for this session, its chat in a terminal when there is one, else its first row."""
    return sessions.row_for(sessions.one_row_per_chat(rows), session, prefer=idle_chats.usable)


def chat_refusal(session, state, rows, own_name, restart):
    """The one line that says why this chat may not be closed, or None."""
    data = sessions.record(session) or {}
    row = dispose_row(rows, session)
    if data.get("coordinator") or (row and sessions.same_name(row.get("name"), own_name)):
        return f"{own_name} is the coordinator, so dispose never closes it."
    if session not in state["chats"] and row is None:
        return f"No live chat has the session id or name {session}, so there is nothing to close."
    if session not in state["chats"]:
        return (f"Session {session} is not a chat the coordinator started, brought back or gave work to, "
                "so dispose leaves it alone.")
    if row is None or not idle_chats.usable(row):
        return f"Session {session} is not a running chat with a name, so there is nothing to close."
    if "," in row["name"]:
        return (f"{row['name']} has a comma in its name. Restart's stop by name splits names at commas, "
                "so dispose can not close it.")
    shared = restart.one_row_per_chat(same_name_rows(row["name"], rows))
    if len(shared) > 1 and all(each["sessionId"] == session for each in shared):
        return (f"{row['name']} is open in {len(shared)} tabs, so nothing was stopped. The user closes the extra "
                "tabs first, then dispose can close the last one.")
    if len(shared) > 1:
        return f"More than one live chat is named {row['name']}, so a stop by that name could reach the other one."
    return None


def call_refusal(session_ids, rows, restart):
    """The one line that refuses the whole call before any chat is looked at, or None."""
    if any(sessions.SAFE_ID.search(session) for session in session_ids):
        return "A session id holds only letters, digits, hyphens and underscores."
    if rows is None:
        return "The chat listing (claude agents --json) failed, so nothing was stopped."
    if restart.flag_values(os.getcwd())[restart.PART] != "on":
        return "Dispose closes a chat through restart, and the restart part is off. Say \"turn on restart\" first."
    if restart_runs(restart):
        return "Another restart or shutdown runs now, so nothing was stopped. Try again when it has ended."
    return None


def dispose_ask(session, name, restart_path, file_name="idle_dispose_ask.md", why=""):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "text", file_name),
              encoding="utf-8") as handle:
        ask = files.fill_step(handle.read().strip())
    return ask.format(chat=name, restart=f"python3 -I {shlex.quote(restart_path)}", session=session, why=why)


def dispose_answer(session, answered):
    """(the chat's shutdown answer that still counts, whether its refused ready stands, whether it is asked again).
    A refused ready is the chat's no: it takes back the ready before it, and it stands until the user types in the
    chat or the chat's own ready goes through after it."""
    record = sessions.record(session)
    if restart_answers.beaten(record, "shutdown", answered):
        answered = None
    return (answered, restart_answers.refused_at(record, "shutdown", answered) is not None,
            restart_answers.asked_again(record, "shutdown", answered))


def unasked_sessions(restart, rows, named):
    """(unasked, reasons). unasked: the sessions of the named chats that a shutdown would stop without a question
    now, since they are idle with nothing to lose. reasons: {session: why the shutdown plan asks that chat first}.
    Both are empty while restart.idle_without_answer does not allow a shutdown without a question. restart's own
    shutdown checks each one again before its stop."""
    values = restart.flag_values(os.getcwd())
    if not named or not restart.may_skip_question(values, "shutdown"):
        return set(), {}
    caller = next((data["session"] for data in sessions.live_coordinators()), None)
    options = restart.parser().parse_args(["shutdown", "--only", ",".join(name for _, name in named),
                                           *(["--caller", caller] if caller else [])])
    options.shutdown = True
    sessions_named = {session for session, _ in named}
    planned = [row for row in restart.plan(options, values, rows) if row["session"] in sessions_named]
    return ({row["session"] for row in planned if row.get("unasked")},
            {row["session"]: row["ask_reason"] for row in planned if row.get("ask_reason")})


def shut_down(ready, restart_path):
    """Mark each ready chat as disposed, then stop them all in one restart shutdown. Returns its exit code."""
    path = files.state_path(idle_chats.STATE)
    with files.locked(idle_chats.LOCK):
        current = idle_chats.read_state(path)
        for session, name in ready:
            current = idle_chats.acted(current, session, name, "dispose", clock.epoch())
        files.write_json(path, current)
    caller = next((data["session"] for data in sessions.live_coordinators()), None)
    command = [sys.executable, "-I", restart_path, "shutdown", "--only", ",".join(name for _, name in ready),
               *(["--caller", caller] if caller else [])]
    result = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


def named_session(chat, rows, verb="dispose"):
    """(session, refusal): a session id as it is, else the one live chat's session that has this name."""
    if rows is None or any(isinstance(row, dict) and row.get("sessionId") == chat for row in rows):
        return chat, None
    found = sorted({row["sessionId"] for row in rows if isinstance(row, dict) and row.get("pid")
                    and isinstance(row.get("sessionId"), str) and sessions.same_name(row.get("name"), chat)})
    if len(found) > 1:
        return None, (f"More than one live chat is named {chat}, so {verb} can not tell which one is meant. "
                      "Name it by its session id.")
    return (found[0] if found else chat), None


def part_module(part, file_name):
    """A step module from another part folder, such as restart.py or topics_cli.py."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), part, file_name)
    spec = importlib.util.spec_from_file_location(f"hub_{part}_{file_name[:-3]}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def domain_of(chat):
    """The domain a dispose of this chat clears: the mark on a sub-hub's record, else the name it was called by."""
    data = None if sessions.SAFE_ID.search(chat) else sessions.record(chat)
    mark = (data or {}).get("subhub")
    return mark if isinstance(mark, str) and mark else chat


def given_back(domain):
    """Clear this domain from every topic, under the topic list's lock, and return the names of its open topics.
    A topic list hub can not read keeps its domains, and the step says why."""
    topics_cli = part_module("coordinator", "topics_cli.py")
    try:
        with files.locked("topics.lock"):
            topics = topics_cli.read_topics(board.now())
            changed, names = topics_cli.without_domain(topics, domain)
            if changed != topics:
                files.write_json(files.state_path(topics_cli.TOPICS), {"topics": changed})
    except topics_cli.TopicError as error:
        print(error, file=sys.stderr)
        return []
    return names


def names_text(names):
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def subhub_line(form, name, names):
    """The fixed part of the user's line after a dispose of a sub-hub: closed, asked or refused."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "subhub", "text",
                        "subhub_ended.md")
    with open(path, encoding="utf-8") as handle:
        table = dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)
    return table[form].format(name=name, chats=names_text(names))


def gives_back(chat, rows, state):
    """Whether a dispose of this chat clears its domain. It does not when the call names one live chat that the
    coordinator did not start, bring back or give work to and that carries no sub-hub mark, since that dispose is
    refused."""
    session, unclear = named_session(chat, rows) if rows is not None else (None, "no listing")
    live = not unclear and any(isinstance(row, dict) and row.get("sessionId") == session and row.get("pid")
                               for row in rows)
    return not live or session in state["chats"] or bool((sessions.record(session) or {}).get("subhub"))


def dispose(chats):
    """Give each sub-hub's chats back first, so a refusal still leaves them with the coordinator, then close. A chat
    that is not the coordinator's keeps its domain, since its dispose is refused."""
    rows = sessions.listing(max_age=0)
    state = read_kept_state(rows)
    domains = [(chat, domain_of(chat)) for chat in chats if gives_back(chat, rows, state)]
    back = [(chat, domain, given_back(domain)) for chat, domain in domains]
    code, by_chat, forms = disposed(chats, rows)
    for chat, domain, names in back:
        if names:
            print(subhub_line(forms.get(by_chat.get(chat), "refused"), domain, names))
    return code


def disposed(chats, rows):
    """(exit code, {chat as called: session}, {session: "closed" or "asked"})"""
    _, own_name = flag_values()
    looked_up = [named_session(chat, rows) for chat in chats]
    by_chat = {chat: session for chat, (session, _) in zip(chats, looked_up) if session}
    unclear = [refusal for _, refusal in looked_up if refusal]
    for refusal in unclear:
        print(refusal, file=sys.stderr)
    session_ids = list(dict.fromkeys(session for session, _ in looked_up if session))
    if not session_ids:
        return 1, by_chat, {}
    restart, restart_path = restart_module()
    problem = call_refusal(session_ids, rows, restart)
    if problem:
        return refused(problem), by_chat, {}
    state = read_kept_state()
    refusals = [(session, chat_refusal(session, state, rows, own_name, restart)) for session in session_ids]
    passed = [session for session, refusal in refusals if refusal is None]
    for refusal in (refusal for _, refusal in refusals if refusal):
        print(refusal, file=sys.stderr)
    if not passed:
        return 1, by_chat, {}
    shutdown_answers = restart.answers("shutdown")
    named = [(session, dispose_row(rows, session)["name"]) for session in passed]
    looked = [(session, name, restart_answers.close_refused_at(sessions.record(session)) is not None,
               *dispose_answer(session, shutdown_answers.get(session))) for session, name in named]
    # A chat with no ready, no refusal and no new ask closes without a question when it is idle with nothing to lose.
    unanswered = [(session, name) for session, name, close_refused, answered, refused_stands, again in looked
                  if not (close_refused or refused_stands or again or (answered or {}).get("answer") == "ready")]
    unasked, reasons = unasked_sessions(restart, rows, unanswered)
    ready, asked = [], set()
    for session, name, close_refused, answered, refused_stands, again in looked:
        if close_refused:
            print(dispose_ask(session, name, restart_path, "idle_dispose_close_refused.md"))
        elif refused_stands:
            print(dispose_ask(session, name, restart_path, "idle_dispose_refused.md"))
        elif (answered or {}).get("answer") == "ready" or session in unasked:
            ready.append((session, name))
        else:
            asked.add(session)
            print(*([dispose_ask(session, name, restart_path, "idle_dispose_asked_again.md")] if again else []),
                  *([dispose_ask(session, name, restart_path, "idle_dispose_why.md", reasons[session])]
                    if session in reasons else []),
                  dispose_ask(session, name, restart_path), sep="\n")
    forms = dict.fromkeys(asked, "asked")
    if ready:
        code = shut_down(ready, restart_path)
        return code, by_chat, dict(forms, **({session: "closed" for session, _ in ready} if code == 0 else {}))
    return 1 if len(passed) < len(session_ids) or unclear else 0, by_chat, forms


def read_kept_state(rows=None):
    """The coordinator's idle state. A damaged file that the read set aside is written as the blank state that names
    the copy, so the next prompt still tells the coordinator. With a listing, each name mark moves to the chat its
    launch started, as at the next prompt, so a dispose in the turn the chat first shows takes it as the
    coordinator's."""
    path = files.state_path(idle_chats.STATE)
    if rows is not None:
        _, own_name = flag_values()
        coordinators = {data["session"] for data in sessions.records() if data.get("coordinator")}
        chats = idle_chats.candidates(rows, own_name, coordinators)
    with files.locked(idle_chats.LOCK):
        state = idle_chats.read_state(path)
        kept = state if rows is None else idle_chats.adopted(state, chats)
        if kept != state or (state["set_aside"] and not os.path.lexists(path)):
            files.write_json(path, kept)
    return kept


def busy_chats():
    """The sessions with an open task, none while the task list is off."""
    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
    if not (flags.get("task_list") or {}).get("runs"):
        return set()
    return idle_chats.busy_sessions(tasks.Store(files.state_path("task_list")).open_tasks())


def keep(chat, words):
    """Record why this chat stays open, so the idle sweep leaves it alone while the reason stands."""
    _, own_name = flag_values()
    why = " ".join(" ".join(words).split())
    if not why:
        return refused("Say why the chat stays open, as in chats keep <session> '<why>'.")
    if not (sessions.record(board.own_session()) or {}).get("coordinator"):
        return refused("Only the coordinator chat can say that a chat stays open, so nothing was recorded.")
    rows = sessions.listing(max_age=0)
    if rows is None:
        return refused("The chat listing (claude agents --json) failed, so nothing was recorded.")
    session, unclear = named_session(chat, rows, verb="keep")
    if unclear:
        return refused(unclear)
    coordinators = {data["session"] for data in sessions.records() if data.get("coordinator")}
    chats = idle_chats.candidates(rows, own_name, coordinators)
    row = sessions.row_for(chats, session)
    path, now, busy = files.state_path(idle_chats.STATE), clock.epoch(), busy_chats()
    with files.locked(idle_chats.LOCK):
        state = idle_chats.refreshed(idle_chats.read_state(path), chats, now, busy)
        if row is None or session not in state["chats"]:
            if state["set_aside"] and not os.path.lexists(path):
                files.write_json(path, state)  # the read set the damaged file aside, so the next prompt names it
            return refused(f"{chat} is not a live chat that the coordinator started, brought back or gave work to, "
                           "so there is nothing to keep open.")
        files.write_json(path, idle_chats.kept_open(state, session, why, now))
    print(f"{row['name']} stays open. The idle sweep leaves it alone until it works again, gets a step or is closed, "
          f"for at most {idle_chats.KEEP_SECONDS // 3600} hours.")
    return 0


def is_live_row(row):
    """Whether a listing row is a live chat, because its process still runs or hub's own record of the chat is
    alive. A background row with no pid is an ended chat unless that record says it still runs."""
    return isinstance(row, dict) and (bool(closed_chats.live_names([row]))
                                      or sessions.is_alive(sessions.record(row.get("sessionId"))))


def live_chat_folders():
    """The folders the live chats started in, else the folder each one runs in. When the listing fails, such as
    when it is slow, the live chats come from hub's own records of them instead."""
    rows = sessions.listing()
    chats = ([(row.get("sessionId"), row.get("cwd")) for row in rows if is_live_row(row)] if rows is not None
             else [(data["session"], data.get("cwd")) for data in sessions.records() if sessions.is_alive(data)])
    return (closed_chats.launch_folder(session) or cwd for session, cwd in chats)


def folders_to_try(paths):
    """Only the paths when any are given, so a chat for one project never starts in another. Else the calling
    chat's start folder, then the live chats' folders. An empty path, such as an unset variable, names no folder,
    so it is never read as the folder the step runs in."""
    if paths:
        yield from (os.path.abspath(os.path.expanduser(path)) for path in paths if path.strip())
        return
    yield closed_chats.launch_folder(board.calling_chat())
    yield from live_chat_folders()


def folder(paths):
    found = trust.first_trusted(folders_to_try(paths))
    if not found:
        return refused("Claude Code trusts none of the folders hub tried, so there is no folder to start a new chat "
                       "in without its trust window.")
    print(found)
    return 0


def coordinator_session():
    """The coordinator's session: the calling chat when it is the coordinator, else the first live one, or None."""
    caller = board.calling_chat()
    if caller and (sessions.record(caller) or {}).get("coordinator"):
        return caller
    return next((data["session"] for data in sessions.live_coordinators()), None)


def effort_flags(args):
    """--effort and its value from the coordinator's start words, when the value is a plain word, else nothing."""
    words = [word for word in args if isinstance(word, str)] if isinstance(args, list) else []
    values = [word.removeprefix("--effort=") if word.startswith("--effort=") else following
              for word, following in zip(words, [*words[1:], ""]) if word == "--effort" or word.startswith("--effort=")]
    return ["--effort", values[-1]] if values and MODEL.fullmatch(values[-1]) else []


def subhub_flags(session):
    """The flags a sub-hub of this coordinator starts with: its carried mode and model, or the default mode, and its
    effort."""
    chat = closed_chats.chat_by_session(closed_chats.projects_folder(), session) if session else None
    carried = carried_flags(chat or {})
    mode = [] if "--permission-mode" in carried else ["--permission-mode", "default"]
    return mode + carried + effort_flags((sessions.record(session) or {}).get("args") if session else None)


def coordinator_mode(session, state):
    """The coordinator's permission mode: from its last prompt's hook input, else its transcript, else default."""
    chat = closed_chats.chat_by_session(closed_chats.projects_folder(), session) if session else None
    return state["mode"] or (chat or {}).get("mode") or "default"


def domain_chats(domain):
    """The names of the open topics in this domain, or none when the topic list can not be read."""
    topics_cli = part_module("coordinator", "topics_cli.py")
    try:
        return topics_cli.without_domain(topics_cli.read_topics(board.now()), domain)[1]
    except topics_cli.TopicError:
        return []


def is_subhub(session, name):
    """Whether the chat's record carries the sub-hub mark of this name, which only chats subhub writes."""
    return sessions.same_name((sessions.record(session) or {}).get("subhub"), name)


def live_subhubs(rows):
    """(name, session) of each live chat whose record carries the sub-hub mark, sorted by name."""
    marked = {row["sessionId"]: (sessions.record(row["sessionId"]) or {}).get("subhub")
              for row in rows if isinstance(row, dict) and isinstance(row.get("sessionId"), str) and row.get("pid")}
    return sorted((mark, session) for session, mark in marked.items()
                  if isinstance(mark, str) and mark and sessions.live_rows_of(session, rows))


def plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


def turn_lines(turns, own_name):
    """The lines that count the coordinator's turns, and the ones each chat started, most first."""
    names = sorted({name for entry in turns for name in entry["messages"] + entry["notices"]})

    def counts(name):
        return (sum(name in entry["messages"] + entry["notices"] for entry in turns),
                sum(name in entry["notices"] for entry in turns), sum(name in entry["messages"] for entry in turns))

    ranked = sorted(((name, *counts(name)) for name in names), key=lambda item: (-item[1], item[0].lower()))
    return [f"In the last {idle_chats.TURNS_SECONDS // 3600} hours {own_name} had {plural(len(turns), 'turn')}, "
            f"and the user typed {sum(entry['typed'] for entry in turns)} of them.",
            *(f"{name} started {plural(started, 'turn')}, {notices} with its idle notice and {messages} with a "
              "message." for name, started, notices, messages in ranked)]


def idle_lines(state, now):
    waiting = sorted((chat["name"], now - chat["idle"]) for chat in state["chats"].values()
                     if chat["idle"] is not None and chat["missing"] is None and chat["name"])
    return [f"{name} is idle and has waited {closed_chats.ago(seconds).removesuffix(' ago')}."
            for name, seconds in waiting]


def subhub_lines(rows):
    if rows is None:
        return ["The chat listing (claude agents --json) failed, so no live sub-hub is shown."]
    return [f"{name} is a live sub-hub with {names_text(chats) if chats else 'no open topic'}."
            for name, chats in ((name, domain_chats(name)) for name, _ in live_subhubs(rows))]


def mode_line(session, state):
    flags = subhub_flags(session)
    return (f"Your permission mode is {coordinator_mode(session, state)}, and a sub-hub would start in "
            f"{flags[flags.index('--permission-mode') + 1]}.")


def load():
    """Counts and facts for the coordinator to weigh a sub-hub with. It writes nothing."""
    _, own_name = flag_values()
    state, now, session = read_kept_state(), clock.epoch(), coordinator_session()
    lines = [*turn_lines(idle_chats.recent_turns(state["turns"], now), own_name), *idle_lines(state, now),
             *subhub_lines(sessions.listing()), mode_line(session, state)]
    print(*lines, sep="\n")
    return 0


def first_line(name, chats):
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "subhub", "text",
                           "subhub_first_line.md"), encoding="utf-8") as handle:
        return handle.read().strip().format(name=name, chats=names_text(chats))


def started_text(name, chats):
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "subhub", "text",
                           "subhub_started.md"), encoding="utf-8") as handle:
        return handle.read().strip().format(name=name, chats=names_text(chats))


def launched_subhub(name, chats, folder, flags):
    """Start the sub-hub in the background. Returns (why not, its short id, whether claude ran)."""
    try:
        result = subprocess.run(["claude", "--bg", "-n", name, *flags, "--", first_line(name, chats)], cwd=folder,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                timeout=LAUNCH_SECONDS)
    except subprocess.TimeoutExpired:  # claude was still running, so the chat may have started
        return (f"The background start of {name} did not end within {LAUNCH_SECONDS} s, so hub can not tell "
                "whether it started."), None, True
    except (OSError, subprocess.SubprocessError) as error:
        return f"The background start of {name} did not start ({type(error).__name__}).", None, False
    found = STARTED.search(result.stdout + result.stderr)
    if result.returncode != 0 or not found:
        return f"The background start of {name} exited {result.returncode} and printed no short id.", None, True
    return None, found.group(1), True


def dispose_hint(name, when="once"):
    return f"Run chats dispose {shlex.quote(name)} {when} it shows to close it and give its chats back."


def name_marked(name, launch_time):
    """Write the name mark a `claude -n` launch gets, so the coordinator's next prompt takes the chat as its own
    once the listing shows it, and chats dispose can close it."""
    path = files.state_path(idle_chats.STATE)
    with files.locked(idle_chats.LOCK):
        state = idle_chats.read_state(path)
        files.write_json(path, idle_chats.launch_ran(idle_chats.launch_allowed(state, name, launch_time), name))


def shown_row(short):
    """The sub-hub's row once the listing shows it and its own record exists, else None when the wait ran out."""
    end = time.monotonic() + wait_seconds()  # stands still while the machine sleeps
    while True:
        row = sessions.copy_row(sessions.listing(max_age=0), short)
        if row and sessions.record(row["sessionId"]):
            return row
        if time.monotonic() >= end:
            return None
        time.sleep(POLL_SECONDS)


def address(session, rows, name):
    """Where a send reaches the chat: its inbox while its record names one, else its name."""
    return next((live["address"] for live in sessions.live_rows_of(session, rows) if live["address"]), name)


def subhub(name):
    """Start a sub-hub for the open topics in its domain, unless it runs, and mark it. Returns the exit code."""
    lock = os.path.join(sessions.FOLDER, "subhub-" + sessions.SAFE_ID.sub("", sessions.normalized(name)) + ".lock")
    with files.locked(lock):  # held until the mark is written, so a second start of the name finds the first
        return started_subhub(name.strip())


def started_subhub(name):
    rows = sessions.listing(max_age=0)
    if rows is None:
        return refused(f"hub could not read the chat listing, so it can not tell whether {name} runs. "
                       "Nothing was started.")
    named = sorted({row["sessionId"] for row in same_name_rows(name, rows)})
    if len(named) == 1 and is_subhub(named[0], name):
        print(f"{name} already runs as a sub-hub. Send it work with SendMessage to {address(named[0], rows, name)}.")
        return 0
    if named:
        return refused(f"The name {name} is taken by a live chat that hub did not start as a sub-hub. Nothing "
                       "was started, so pick another name.")
    chats = domain_chats(name)
    if not chats:
        return refused(f"No open topic is in {name}, so no sub-hub was started. Put its chats in it first with "
                       f"topics open <topic> --domain {shlex.quote(name)}.")
    found = trust.first_trusted(folders_to_try([]))
    if not found:
        return refused("Claude Code trusts none of the folders hub tried, so no sub-hub was started. Its trust "
                       "window would wait for a click.")
    launch_time = clock.epoch()
    problem, short, ran = launched_subhub(name, chats, found, subhub_flags(coordinator_session()))
    if problem and ran:  # the chat may still have started
        name_marked(name, launch_time)
        return refused(f"{problem} {dispose_hint(name, 'if')}")
    if problem:
        return refused(problem)
    row = shown_row(short)
    if row is None:
        name_marked(name, launch_time)
        return refused(f"{name} was started but did not show in the chat listing within {wait_seconds():.0f} s, "
                       f"so it is not marked as a sub-hub. {dispose_hint(name)}")
    sessions.update(row["sessionId"], subhub=name)
    path = files.state_path(idle_chats.STATE)
    with files.locked(idle_chats.LOCK):
        files.write_json(path, idle_chats.with_chat(idle_chats.read_state(path), row["sessionId"], name=row["name"]))
    print(f"{name} started in the background. Send it work with SendMessage to "
          f"{address(row['sessionId'], sessions.listing(max_age=0), name)}.")
    print(started_text(name, chats))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="chats")
    verbs = parser.add_subparsers(dest="verb", required=True)
    command = verbs.add_parser("find")
    command.add_argument("words", nargs="*")
    command.add_argument("--json", action="store_true")
    command = verbs.add_parser("resume")
    command.add_argument("session")
    command = verbs.add_parser("dispose")
    command.add_argument("sessions", nargs="+")
    command = verbs.add_parser("keep")
    command.add_argument("chat")
    command.add_argument("why", nargs="*")
    command = verbs.add_parser("folder")
    command.add_argument("paths", nargs="*")
    verbs.add_parser("load")
    command = verbs.add_parser("subhub")
    command.add_argument("name")
    args = parser.parse_args(argv)
    if args.verb == "find":
        return find(args.words, args.json)
    if args.verb == "dispose":
        return dispose(args.sessions)
    if args.verb == "keep":
        return keep(args.chat, args.why)
    if args.verb == "folder":
        return folder(args.paths)
    if args.verb == "load":
        return load()
    if args.verb == "subhub":
        return subhub(args.name)
    return resume(args.session)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

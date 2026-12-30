#!/usr/bin/env python3
"""A stand-in for `claude` in the restart scenarios. It never reaches a real chat.

Everything it knows lives in $HUB_FAKE_CHATS:

    rows/<session>.json     one row of `claude agents --json` per running chat
    rows/<session>-background.json  a row with no pid, listed before the chat's own row
                            while the file is there, as when a background chat was
                            resumed in a terminal
    status/<name>           idle, busy or waiting; read on every redraw. A background
                            chat also takes "missing", which leaves status out of its row
    status/<name>.state     a background chat's state: working, blocked, done (the
                            default), failed or stopped
    status/<name>.typed     text that sits in the chat's input box at its start
    status/<name>.suggestion  a grey suggestion that nobody typed, drawn dim in the chat's empty input box at its
                            start, as Claude Code shows one after a turn. The first key takes it away, so /exit
                            typed over it leaves the box holding exactly /exit
    status/<name>.jobs      the chat's footer says a shell still runs; its text, when
                            there is any, replaces "1 shell" in the footer
    status/<name>.footer    more footer words, such as "← 1 agent" or "7 agents"
    status/<name>.drops-name  a resume of that chat ignores -n, so it comes back named
                            after the last 8 characters of its session until /rename
    status/<name>.note      a line drawn above the input box, such as a pop-up or side note
    status/<name>.history   lines of older output drawn at the top of the screen, above everything else
    status/<name>.reload-fails  /reload-plugins draws an error line in place of the Reloaded line
    status/<name>.reload-spins  seconds that /reload-plugins first draws a spinner line under its echo, as
                            "· Kerfuffling…", before its Reloaded line comes
    status/<name>.busy-line where a busy chat shows "esc to interrupt". By default it is in the line under
                            the box, as Claude Code 2.1 draws it. "above" puts it in a spinner line above
                            the box, as older versions drew it. "none" draws no busy line at all, as when a
                            narrow terminal cuts that line short, while the listing still says busy
    status/<name>.own-work  work the chat started itself, such as "3 shells". While the file is there, the listing
                            says busy even after the turn has ended, and the screen looks as Claude Code 2.1.346
                            draws it: a line above the box says whether the turn runs or is done, the footer
                            counts the work, and the /exit menu takes the footer's place
    status/<name>.done-line  with own-work, the line drawn above the box once the turn is over, in place of
                            the done line that names the work, such as "✻ Waiting for 1 background agent to finish"
    status/<name>.old-band  with own-work, hub's band is not drawn above the box, and the title row of an old band
                            stands above the done line
    status/<name>.footer-cut  the number of characters of that footer a narrow terminal shows
    status/<name>.wakes     with own-work, /exit in the box starts a new turn, as a shell that ends just then does.
                            Its text is the line that turn draws, such as a reply that streams with no spinner
    status/<name>.next-turn  seconds after which the chat starts a new turn by itself once its Stop hook ran, as
                            when another Stop hook wakes it. It works once
    status/<name>.hook-lag  seconds between the moment the chat is idle in the listing and its Stop hook
    status/<name>.esc-lag   seconds the chat stays busy after an Esc that ends its turn
    status/<name>.resume-fails  a `--resume` of that chat prints "No conversation found"
                            and exits 1 at once, so it never comes back
    status/<name>.exit-move  two lines, a source and a target path. On /exit the chat moves
                            the source over the target just before it exits. The change is in
                            place once its process is gone, and no program in its tab made it
    status/<name>.exit-lag  seconds the chat still runs after /exit
    status/<name>.exit-dialog  the screen drawn after /exit and Return, as Claude Code draws its exit dialog when
                            background work runs, rows and trailing spaces kept. While it shows, Return exits as
                            /exit does, Esc closes it to an empty box and logs an "exit-cancelled" event, and other
                            keys do nothing
    status/<name>.rm-refuses  what `claude rm` prints when it refuses to remove that chat's entry
    status/<name>.rm-keeps  `claude rm` says it removed that chat's entry, but the row stays
    status/<name>.rm-wakes  an entry id and a pid. When `claude rm` removes another entry of that chat, this one
                            gets that process, as when the background service starts it again
    commands/<pid>.json     a command, as a JSON list of words, that the interactive chat with that pid runs as
                            its own child, as a chat runs a Bash call. Its code and output go to <pid>.out.json
    late-rows/<session>.json  a row that `claude agents --json` lists from its Nth call on, as a chat that
                            starts while a check runs. N is in late-rows/after (default 2), and the calls are
                            counted in listing-calls, which the test removes when it writes the row
    events.jsonl            start, resume, stop, rm, sent, reload, ctrl-c, interrupted, exit-cancelled, upgrade
                            and keys, in the order they happened. A keys event holds the keys an interactive
                            chat read in one go, so a test can tell keys typed and taken back from keys never
                            typed
    version                 what `claude --version` prints
    update-fails            when present, `claude update` exits 1
    update-hangs            when present, `claude update` waits until it is gone
    listing-fails           when present, `claude agents --json` exits 1 and prints no rows
    session_start.json      the SessionStart hook input the test copied from the fixtures
    saved/<session>.jsonl   the chat's saved file, made empty at its start, which its SessionStart hook names

An interactive chat (`claude --session-id S -n NAME ...` or `claude --resume S
-n NAME ...`) runs in its own terminal, the way Claude Code does: it runs
its SessionStart hook as a child through sh, draws an input box, reads keys
in raw mode, and exits when the box reads exactly /exit and Return comes.
`/rename NAME` and Return renames it. `/reload-plugins` and Return draws its echo and a Reloaded line, and
logs a "reload" event. Ctrl-C logs a "ctrl-c" event. Esc while it is busy ends the turn it is
streaming, the way it interrupts a real chat: an "interrupted" event is logged,
and its status drops to idle, which runs the turn-end hook. With
status/<name>.esc-lag holding a number of seconds, it stays busy that long
after Esc before it drops to idle, as a real chat can lag.
When its status leaves busy, its turn has
ended, and it runs hub's Stop hook (pre_check.sh, beside the dispatcher) the
way Claude Code runs it, and logs a turn-end event.
`claude --bg ...` starts a background chat with a short id (the last 8
characters of its session, so test sessions differ), which
`claude stop <id>` ends. It saves the chat's options in jobs/<id>/state.json of Claude Code's config folder.
`claude --bg --resume S` without flags wakes the same session with them. With flags, a session that ran in the
background before keeps them, and a copy with a new session id starts on the flags of the line, as Claude Code
2.1.346 does. `claude agents --json` lists the rows whose
process still runs. `claude rm <id>` takes a background row out of the list,
as Claude Code 2.1.346 does, and takes the chat's name in place of the id. It ends a process the session still has, and it
deletes jobs/<id> in Claude Code's config folder and the chat's folder inside
.claude/worktrees, with everything in them. The transcript stays.

`claude attach <chat>` and `claude agents`, also after `--model x`, stand for a window that has a background chat
open. Each puts its pid in $HUB_FAKE_TOOLS/processes, where the fake ps lists it, unless HUB_FAKE_UNLISTED=1.
When the folder $HUB_TEST_PROC is there, it also writes its command line to <pid>/cmdline in it, as /proc has it.
As Claude Code 2.1.355 does, attach keeps a file in daemon/attach-journal while it runs, and agents keeps one
only while it shows a chat. SIGTERM closes the window and takes its files away, and SIGKILL leaves them. In a terminal the window
draws what these files in status/ say, as Claude Code 2.1.355 lays it out, with made-up rows:

    window.shows            the name of the chat it shows, with its input box. An attach window shows the chat it
                            was opened for while this is missing
    window.peek             the name of the chat whose peek is open over the list
    window.typed            the text in the box or in the peek's reply input
    window.header           the list's selected line is the Completed group header, not a chat
    window.unnamed          the rule above a chat's box shows no name
    window.screen           dialog or shell: a permission dialog, or the shell an agents window was suspended to

With none of them, an agents window shows the list.

A background chat and a window leave the test's terminal, so ending that does not end them. They end by
themselves once the pytest run whose pid is in $HUB_FAKE_RUN is gone.

When $HUB_PROBE_LOG names a file, an interactive chat writes a timing line there when it reads the Return after
/exit, and another when its Python exits. If one turn of its loop, or its exit, takes longer than 1.5 s, it dumps
its stack to a file of the same name with .<pid>.stacks added.
"""
import atexit
import faulthandler
import json
import os
import select
import shlex
import shutil
import signal
import subprocess
import sys
import time

FOLDER = os.environ["HUB_FAKE_CHATS"]
ROWS = os.path.join(FOLDER, "rows")
VALUE_FLAGS = {"--model", "--effort", "--permission-mode", "--autocompact", "-n", "--name", "--resume",
               "--session-id", "--settings", "--append-system-prompt"}
MANY_VALUE_FLAGS = {"--mcp-config", "--add-dir", "--disallowedTools", "--tools"}
RULE = "─" * 30
PROMPT = "❯"
# What /reload-plugins draws under its echo, as Claude Code 2.1 words it.
RELOADED = "  ⎿  Reloaded: 4 plugins · 2 skills · 15 agents · 23 hooks · 2 plugin MCP servers · 2 plugin LSP servers"
RELOAD_FAILED = "  ⎿  Error: plugins could not be reloaded"
RELOAD_SPINNER = "· Kerfuffling…"  # the spinner line a slow reload draws under its echo first


def stamp(what):
    """A timing line in $HUB_PROBE_LOG, when that is set."""
    timings = os.environ.get("HUB_PROBE_LOG")
    if timings:
        with open(timings, "a") as handle:
            handle.write(f"{time.time():.3f} fake {os.getpid()} {what}\n")


def event(kind, **values):
    with open(os.path.join(FOLDER, "events.jsonl"), "a") as handle:
        handle.write(json.dumps({"event": kind, "time": time.time(), **values}) + "\n")


def runs(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def end_with_the_run():
    """Exit when the pytest run this fake belongs to is gone, also when it was killed."""
    run = os.environ.get("HUB_FAKE_RUN")
    if run and not runs(int(run)):
        os._exit(0)


def rows():
    found = []
    for name in sorted(os.listdir(ROWS)) if os.path.isdir(ROWS) else []:
        if not name.endswith(".json"):  # write_row's <session>.json.tmp would list the chat twice
            continue
        try:
            with open(os.path.join(ROWS, name)) as handle:
                row = json.load(handle)
        except (OSError, ValueError):
            continue
        if "pid" not in row or runs(row["pid"]):  # a row with no pid, such as a background twin, is listed as is
            found.append(row)
    return found


def late_rows():
    """Count this listing call, and give the late rows once the count reaches late-rows/after."""
    with open(os.path.join(FOLDER, "listing-calls"), "a") as handle:
        handle.write("call\n")
    with open(os.path.join(FOLDER, "listing-calls")) as handle:
        calls = len(handle.read().splitlines())
    folder = os.path.join(FOLDER, "late-rows")
    after = int(read_file(os.path.join(folder, "after")) or 2)
    names = sorted(name for name in os.listdir(folder) if name.endswith(".json")) if os.path.isdir(folder) else []
    return [json.loads(read_file(os.path.join(folder, name))) for name in names] if calls >= after else []


def read_file(path):
    try:
        with open(path) as handle:
            return handle.read().strip()
    except FileNotFoundError:
        return ""


def write_row(row):
    os.makedirs(ROWS, exist_ok=True)
    path = os.path.join(ROWS, row["sessionId"] + ".json")
    with open(path + ".tmp", "w") as handle:
        json.dump(row, handle)
    os.replace(path + ".tmp", path)


def drop_row(session):
    try:
        os.unlink(os.path.join(ROWS, session + ".json"))
    except FileNotFoundError:
        pass


def move_on_exit(name):
    """Move the source named in status/<name>.exit-move over its target in one step, while the chat still runs."""
    paths = read(name + ".exit-move").splitlines()
    if len(paths) == 2:
        os.replace(*paths)


def read(name, default=""):
    try:
        with open(os.path.join(FOLDER, "status", name)) as handle:
            return handle.read().strip()
    except OSError:
        return default


def parse(words):
    options, flags, prompt = {}, [], None
    index = 0
    while index < len(words):
        word = words[index]
        if word == "--":  # everything after it is the prompt
            prompt = " ".join(words[index + 1:]) or prompt
            break
        if word in MANY_VALUE_FLAGS:  # every word up to the next flag, as Claude Code reads it
            index += 1
            options.setdefault(word, [])
            while index < len(words) and (words[index] == "" or not words[index].startswith("-")):
                options[word].append(words[index])
                index += 1
            continue
        if word in VALUE_FLAGS and index + 1 < len(words):
            options[word] = words[index + 1]
            index += 2
            continue
        if word.startswith("-"):
            flags.append(word)
        else:
            prompt = word
        index += 1
    return options, flags, prompt


def session_start(session, name, source):
    with open(os.path.join(FOLDER, "session_start.json")) as handle:
        data = json.load(handle)
    # Each chat has a saved file, as a chat that has talked does, so --resume can bring it back. A test that needs
    # a chat with no saved file removes it.
    saved = os.path.join(FOLDER, "saved", session + ".jsonl")
    os.makedirs(os.path.dirname(saved), exist_ok=True)
    open(saved, "a").close()
    data.update(session_id=session, session_title=name, source=source, cwd=os.getcwd(), transcript_path=saved)
    path = os.path.join(FOLDER, f"start-{session}-{os.getpid()}.json")
    with open(path, "w") as handle:
        json.dump(data, handle)
    command = (f"{shlex.quote(sys.executable)} -I {shlex.quote(os.environ['HUB_FAKE_DISPATCH'])} SessionStart "
               f"< {shlex.quote(path)}")
    subprocess.run(["sh", "-c", command], stdout=subprocess.DEVNULL, check=True)


def draw(name, text, suggestion="", said=()):
    """Draw the chat's screen. `said` holds the lines of commands the chat ran since its start, such as the echo
    of /reload-plugins and its Reloaded line. They stand where Claude Code puts them, below the last output and
    with own work below the done line, since a command's echo is the newest output on the screen."""
    status = read(name, "idle")
    lines = [f"chat {name}", *read(name + ".history").splitlines(), ""]
    busy_line = read(name + ".busy-line", "below") if status == "busy" else ""
    if status == "waiting":
        lines += ["Do you want to proceed?", f"{PROMPT} 1. Yes", "  2. No", "Enter to select · Esc to cancel"]
    else:
        lines += [*said, ""] if said and not read(name + ".own-work") else []
        lines += [read(name + ".note"), ""] if read(name + ".note") else []
        lines += ["✻ Working… (esc to interrupt)", ""] if busy_line == "above" else []
        own_work = read(name + ".own-work")
        old_band = os.path.exists(os.path.join(FOLDER, "status", name + ".old-band"))
        band = ["1 hub ── ● " + name + " 1/3 ──", "● CI wait · " + name]
        if own_work:
            lines += band if old_band else []
            lines += [read(name + ".done-line") or "✻ Cooked for 2m 5s · done 19:54 · " + own_work + " still running",
                      ""]
            lines += [*said, ""] if said else []
            turn = [read(name + ".wakes")] if read(name + ".wakes") else [
                "⏺ Background command completed", "✢ Stewing… (12s · ↓ 1.2k tokens)"]
            lines += turn if status == "busy" else []
            lines += [] if old_band else band  # hub's band, right above the box
        # A grey suggestion is drawn dim, which a plain capture of the screen does not keep.
        shown = f"\x1b[2m{suggestion}\x1b[22m" if suggestion and not text else text
        lines += [RULE, f"{PROMPT} {shown}", RULE]
        if own_work:
            footer = (f"  ⏵⏵ auto mode on · {own_work}{' · esc to interrupt' if status == 'busy' else ''}"
                      " · ← 2 agents · ↓ to manage")
            width = int(read(name + ".footer-cut") or len(footer))
            footer = footer if len(footer) <= width else footer[:width - 1] + "…"
            lines += ["  ❯ /exit      Exit the CLI", "    /export    Export the chat"] if text == "/exit" else [footer]
            sys.stdout.write("\x1b[2J\x1b[H" + "\r\n".join(lines))
            sys.stdout.flush()
            return status
        footer = "✻ Working (esc to interrupt)" if busy_line == "below" else "? for shortcuts"
        if read(name + ".footer"):
            footer += f" · {read(name + '.footer')}"
        if os.path.exists(os.path.join(FOLDER, "status", name + ".jobs")):
            footer += f" · {read(name + '.jobs') or '1 shell'} still running"
        lines.append(footer)
    sys.stdout.write("\x1b[2J\x1b[H" + "\r\n".join(lines))
    sys.stdout.flush()
    return status


def draw_exit_dialog(name):
    """Draw status/<name>.exit-dialog as it is, with its trailing spaces and blank rows, and return the status."""
    with open(os.path.join(FOLDER, "status", name + ".exit-dialog")) as handle:
        rows = handle.read().split("\n")
    sys.stdout.write("\x1b[2J\x1b[H" + "\r\n".join(rows))
    sys.stdout.flush()
    return read(name, "idle")


def run_command():
    """Run the command the test left in commands/<pid>.json as this chat's own child, as a chat's Bash call runs.

    Its exit code and output go to commands/<pid>.out.json. hub sees the command come from this chat's process."""
    path = os.path.join(FOLDER, "commands", f"{os.getpid()}.json")
    try:
        with open(path) as handle:
            words = json.load(handle)
    except (OSError, ValueError):
        return
    os.unlink(path)
    done = subprocess.run(words, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    with open(path + ".part", "w") as handle:
        json.dump({"code": done.returncode, "stdout": done.stdout, "stderr": done.stderr}, handle)
    os.replace(path + ".part", path[:-len(".json")] + ".out.json")


def turn_end(session, name):
    """Run hub's Stop hook as Claude Code does at the end of a reply."""
    data = {"session_id": session, "hook_event_name": "Stop", "stop_hook_active": False, "cwd": os.getcwd()}
    hook = os.path.join(os.path.dirname(os.environ["HUB_FAKE_DISPATCH"]), "pre_check.sh")
    subprocess.run(["sh", hook, "Stop"], input=json.dumps(data), text=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    event("turn-end", name=name, session=session)


def interactive(words):
    import termios
    import tty
    options, _flags, prompt = parse(words)
    session = options.get("--resume") or options["--session-id"]
    name = options.get("-n") or options.get("--name") or session[:8]
    missing = [value for value in options.get("--mcp-config", []) if not os.path.exists(value)]
    if missing:
        event("resume-failed", name=name, session=session, missing=missing)
        print("Error: Invalid MCP configuration:\nMCP config file not found: " + missing[0], file=sys.stderr)
        sys.exit(1)
    if "--resume" in options and os.path.exists(os.path.join(FOLDER, "status", name + ".resume-fails")):
        event("resume-failed", name=name, session=session)
        print(f"No conversation found with session ID: {session}", file=sys.stderr)
        sys.exit(1)
    if "--resume" in options and os.path.exists(os.path.join(FOLDER, "status", name + ".drops-name")):
        name = session[-8:]
    session_start(session, name, "resume" if "--resume" in options else "startup")
    event("resume" if "--resume" in options else "start", name=name, session=session, pid=os.getpid(),
          args=words, prompt=prompt)
    row = {"cwd": os.getcwd(), "kind": "interactive", "startedAt": int(time.time() * 1000), "pid": os.getpid(),
           "status": "idle", "sessionId": session, "name": name}
    text = read(name + ".typed")
    suggestion = read(name + ".suggestion")
    descriptor = sys.stdin.fileno()
    saved = termios.tcgetattr(descriptor)
    tty.setraw(descriptor)
    turn = "idle"  # the listing's status can stay busy after the turn, so the turn is kept on its own
    idle_at = None  # when an Esc that ended a busy turn lets the chat go idle
    hook_at = None  # when the Stop hook of a turn that ended runs
    wake_at = None  # when a new turn starts by itself after one that ended
    said = []  # the lines that commands such as /reload-plugins drew
    spins_until = None  # until when a slow /reload-plugins shows its spinner in place of its last line
    exit_dialog = False  # whether the exit dialog of status/<name>.exit-dialog shows
    timings = os.environ.get("HUB_PROBE_LOG")
    # kept open, since faulthandler writes to it from its own thread
    stacks = open(f"{timings}.{os.getpid()}.stacks", "a") if timings else None
    try:
        while True:
            if stacks:  # each turn restarts the 1.5 s, so a stack shows only when one turn hangs
                faulthandler.dump_traceback_later(1.5, repeat=True, file=stacks)
            if idle_at is not None and time.time() >= idle_at:
                with open(os.path.join(FOLDER, "status", name), "w") as handle:
                    handle.write("idle")
                idle_at = None
            if wake_at is not None and time.time() >= wake_at:
                with open(os.path.join(FOLDER, "status", name), "w") as handle:
                    handle.write("busy")
                wake_at = None
            if spins_until is not None and time.time() >= spins_until:
                spins_until = None
            shown_said = [*said[:-1], RELOAD_SPINNER] if spins_until is not None else said
            was, turn = turn, draw_exit_dialog(name) if exit_dialog else draw(name, text, suggestion, shown_said)
            row["status"] = "busy" if turn == "idle" and read(name + ".own-work") else turn
            write_row(row)
            if was == "busy" and turn != "busy":
                hook_at = time.time() + float(read(name + ".hook-lag") or 0)
            if hook_at is not None and time.time() >= hook_at:
                hook_at = None
                turn_end(session, name)
                if read(name + ".next-turn"):
                    wake_at = time.time() + float(read(name + ".next-turn"))
                    os.unlink(os.path.join(FOLDER, "status", name + ".next-turn"))
            run_command()
            ready, _, _ = select.select([descriptor], [], [], 0.2)
            if not ready:
                continue
            received = os.read(descriptor, 1024).decode(errors="replace")
            event("keys", name=name, session=session, text=received)
            for character in received:
                suggestion = ""  # any key takes the grey suggestion away
                if exit_dialog and character == "\x1b":  # Esc closes the exit dialog to an empty box
                    exit_dialog, text = False, ""
                    event("exit-cancelled", name=name, session=session)
                    continue
                if exit_dialog and character not in "\r\n":
                    continue
                if character in "\r\n":
                    if text == "/exit" and not exit_dialog and os.path.exists(
                            os.path.join(FOLDER, "status", name + ".exit-dialog")):
                        exit_dialog = True
                        continue
                    if text == "/exit":
                        stamp(f"{name} got return")
                        atexit.register(stamp, f"{name} atexit")
                        event("stop", name=name, session=session, pid=os.getpid())
                        time.sleep(float(read(name + ".exit-lag") or 0))
                        drop_row(session)
                        move_on_exit(name)
                        # The fake empties the box on Return before it exits, because restart.py assumes real
                        # Claude Code does. This is not checked against real Claude Code. So the last frame shows
                        # an empty box, and the shell's prompt starts on its own line below it.
                        draw(name, "")
                        sys.stdout.write("\r\n")
                        sys.stdout.flush()
                        return
                    if text.startswith("/rename "):
                        name = row["name"] = text.split(" ", 1)[1]
                        event("rename", name=name, session=session)
                    elif text == "/reload-plugins":
                        fails = os.path.exists(os.path.join(FOLDER, "status", name + ".reload-fails"))
                        said = [*said, f"{PROMPT} /reload-plugins", RELOAD_FAILED if fails else RELOADED]
                        if read(name + ".reload-spins"):
                            spins_until = time.time() + float(read(name + ".reload-spins"))
                        event("reload", name=name, session=session, ok=not fails)
                    elif text:
                        event("sent", name=name, text=text)
                    text = ""
                elif character == "\x7f":
                    text = text[:-1]
                elif character == "\x1b":  # Esc ends the turn it is streaming, as it interrupts a real chat
                    if read(name) == "busy" and idle_at is None:
                        idle_at = time.time() + float(read(name + ".esc-lag") or 0)
                        event("interrupted", name=name, session=session)
                elif character == "\x03":
                    event("ctrl-c", name=name, session=session)
                elif character >= " ":
                    text += character
                    if text == "/exit" and os.path.exists(os.path.join(FOLDER, "status", name + ".wakes")):
                        with open(os.path.join(FOLDER, "status", name), "w") as handle:
                            handle.write("busy")
    finally:
        if stacks:  # the exit gets its own 1.5 s
            faulthandler.dump_traceback_later(1.5, repeat=True, file=stacks)
        termios.tcsetattr(descriptor, termios.TCSADRAIN, saved)


def saved_options(options, flags):
    """The words Claude Code saves as respawnFlags."""
    words = list(flags)
    for name, value in options.items():
        if name not in ("--resume", "--session-id", "-n"):
            words += [name, *(value if isinstance(value, list) else [value])]
    return words


def background(words):
    options, flags, prompt = parse(words)
    session = options.get("--resume") or options["--session-id"]
    asked = saved_options(options, flags)
    names = os.path.join(FOLDER, "names")
    os.makedirs(names, exist_ok=True)
    if options.get("-n"):
        with open(os.path.join(names, session), "w") as handle:
            handle.write(options["-n"])
    try:
        with open(os.path.join(names, session)) as handle:
            name = handle.read()
    except FileNotFoundError:  # a resume of a chat never started in the background, such as the tab-gone fallback
        name = session[-8:]
    else:
        if "--resume" in options and asked:
            old, session = session, f"{session[:-8]}{os.getpid():08x}"
            print(f"note: background session {old[-8:]} keeps its own saved options, so the flags you passed started "
                  f"a copy as {session[-8:]}. Without flags, the same command continues {old[-8:]} itself.", flush=True)
            write_row({"cwd": os.getcwd(), "kind": "background", "id": old[-8:], "sessionId": old, "name": name,
                       "state": "done"})
            with open(os.path.join(names, session), "w") as handle:
                handle.write(name)
    if asked or "--session-id" in options:
        config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        job = os.path.join(config, "jobs", session[-8:])
        os.makedirs(job, exist_ok=True)
        with open(os.path.join(job, "state.json"), "w") as handle:
            json.dump({"sessionId": session, "respawnFlags": asked}, handle)
    if os.fork():
        return
    os.setsid()
    if os.fork():
        os._exit(0)
    for number in (0, 1, 2):
        os.dup2(os.open(os.devnull, os.O_RDWR), number)
    event("resume" if "--resume" in options else "start", name=name, session=session, pid=os.getpid(),
          args=words, prompt=prompt, cwd=os.getcwd())
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    row = {"cwd": os.getcwd(), "kind": "background", "id": session[-8:], "startedAt": int(time.time() * 1000),
           "pid": os.getpid(), "sessionId": session, "name": name}
    written = None
    while True:
        end_with_the_run()
        # status/<name> is idle, busy or waiting, or "missing" for a row without a status; status/<name>.state is
        # working, blocked, done, failed or stopped. The row is written again only when one of them changes.
        status, state = read(name, "idle"), read(name + ".state", "done")
        if (status, state) != written:
            row.pop("status", None)
            row.update({"state": state} if status == "missing" else {"state": state, "status": status})
            write_row(row)
            written = (status, state)
        time.sleep(0.2)


def remove_entry(words):
    """`claude rm <id>`: the background row, its process, its job folder and its worktree go."""
    event("rm", args=words)
    row = next((row for row in rows() if row["kind"] == "background" and words[0] in (row.get("id"), row["name"])), None)
    if row is None:
        print(f"No session matching '{words[0]}'", file=sys.stderr)
        return 1
    refusal = read(row["name"] + ".rm-refuses")
    if refusal:
        print(refusal, file=sys.stderr)
        return 1
    if os.path.exists(os.path.join(FOLDER, "status", row["name"] + ".rm-keeps")):
        print(f"removed {row['id']}")
        return 0
    for other in rows():
        if other["sessionId"] == row["sessionId"] and other.get("pid"):
            os.kill(other["pid"], signal.SIGTERM)
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    job = os.path.join(config, "jobs", row["id"])
    os.unlink(job) if os.path.islink(job) else shutil.rmtree(job, ignore_errors=True)
    if "/.claude/worktrees/" in row["cwd"]:
        shutil.rmtree(row["cwd"], ignore_errors=True)
    woken = read(row["name"] + ".rm-wakes").split()
    for name in os.listdir(ROWS):
        path = os.path.join(ROWS, name)
        with open(path) as handle:
            other = json.load(handle)
        if other.get("id") == row["id"]:
            os.unlink(path)
        elif woken and other.get("id") == woken[0]:
            with open(path, "w") as handle:
                json.dump({**other, "pid": int(woken[1]), "status": "busy"}, handle)
    print(f"removed {row['id']}")
    return 0


WINDOW_RULE = "─" * 60
LIST_FOOTER = "  enter to open · space to reply · hold space to speak · ctrl+x to remove · ? for shortcuts"


def window_frame(attached_to):
    """The lines a window shows now, from the window.* files in status/."""
    chats = [row for row in rows() if row.get("kind") == "background"]
    shown, peek, typed = read("window.shows") or attached_to, read("window.peek"), read("window.typed")
    if read("window.screen") == "shell":
        return ["$ claude agents", "", "[1]+  Stopped                 claude agents", "$ "]
    if shown:
        unnamed = os.path.exists(os.path.join(FOLDER, "status", "window.unnamed"))
        rule = WINDOW_RULE if unnamed else "─" * (57 - len(shown)) + f" {shown} ─"
        lines = [f"⏺ The work of {shown} so far", ""]
        if read("window.screen") == "dialog":
            return lines + [rule, "Do you want to proceed?", f"{PROMPT} 1. Yes", "  2. No",
                            "Enter to select · Esc to cancel"]
        footer = "  ⏵⏵ auto mode on (shift+tab to cycle)" + ("" if typed else " · ← 2 agents")
        return lines + [rule, f"{PROMPT} {typed}", WINDOW_RULE, footer]
    header = os.path.exists(os.path.join(FOLDER, "status", "window.header"))
    lines = ["  Claude Code, a stand-in", f"  {len(chats)} completed", f"{PROMPT} Completed" if header else "  Completed"]
    for row in chats:
        selected = row["name"] == peek or (not peek and not header and row is chats[0])
        lines.append(f"{PROMPT if selected and not header else ' '} ✻ {row['name']}  waits for the next task")
    if not peek:
        return lines + [WINDOW_RULE, f"{PROMPT} describe a task for a new session", WINDOW_RULE, LIST_FOOTER]
    footer = "  enter to send · esc to close · ctrl+x to remove" if typed else \
        "  enter to open · space to close · hold space to speak · ctrl+x to remove"
    return lines + ["╭" + "─" * 58 + "╮", "│ " + "waits for the next task".ljust(57) + "│", "│" + " " * 58 + "│",
                    "│ " + f"{PROMPT} {typed or 'reply'}".ljust(57) + "│", "╰" + "─" * 58 + "╯", footer]


def window(surface, attached_to=""):
    """Runs until it is closed, with the files Claude Code keeps while a window shows a background chat."""
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    folder = os.path.join(config, "daemon", "attach-journal")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{os.getpid()}.json")
    unlisted = os.environ.get("HUB_FAKE_UNLISTED") == "1"
    proc = os.environ.get("HUB_TEST_PROC") or ""
    entry = os.path.join(proc, str(os.getpid())) if not unlisted and os.path.isdir(proc) else None
    if entry:  # before the ps listing, which tests wait for
        os.makedirs(entry)
        with open(os.path.join(entry, "cmdline"), "wb") as handle:
            handle.write(b"".join(word.encode() + b"\0" for word in [sys.executable, *sys.argv]))
    listed = None
    if not unlisted:
        listed = os.path.join(os.environ["HUB_FAKE_TOOLS"], "processes", str(os.getpid()))
        os.makedirs(os.path.dirname(listed), exist_ok=True)
        open(listed, "w").close()

    def close(_signal, _frame):
        for done in (path, listed, entry and os.path.join(entry, "cmdline")):
            if done and os.path.exists(done):
                os.unlink(done)
        if entry and os.path.isdir(entry):
            os.rmdir(entry)
        os._exit(0)

    def journal(keep):
        if keep and not os.path.exists(path):
            with open(path + ".tmp", "w") as handle:
                json.dump({"surface": surface, "startedAtEpochMs": int(time.time() * 1000), "pid": os.getpid()},
                          handle)
            os.replace(path + ".tmp", path)
        elif not keep and os.path.exists(path):
            os.unlink(path)

    signal.signal(signal.SIGTERM, close)
    journal(True) if surface == "bg_cli" else None
    shown = None
    while True:
        end_with_the_run()
        if surface == "fleet":
            journal(bool(read("window.shows")))
        if sys.stdout.isatty():
            frame = "\x1b[2J\x1b[H" + "\r\n".join(window_frame(attached_to))
            if frame != shown:
                sys.stdout.write(frame)
                sys.stdout.flush()
                shown = frame
        time.sleep(0.1)


def main(words):
    shown = words[2:] if words[:1] == ["--model"] else words  # `claude --model x agents` opens the same window
    if words == ["agents", "--json"]:
        if os.path.exists(os.path.join(FOLDER, "listing-fails")):
            print("claude agents: failed", file=sys.stderr)
            return 1
        print(json.dumps(rows() + late_rows()))
    elif shown == ["agents"] or shown[:1] == ["attach"]:
        window("fleet" if shown == ["agents"] else "bg_cli", " ".join(shown[1:2]))
    elif words == ["--version"]:
        print(f"{read('../version', '2.1.319')} (Claude Code)")
    elif words == ["update"]:
        event("upgrade")
        while os.path.exists(os.path.join(FOLDER, "update-hangs")):
            time.sleep(0.1)
        if os.path.exists(os.path.join(FOLDER, "update-fails")):
            print("update failed", file=sys.stderr)
            return 1
        with open(os.path.join(FOLDER, "version"), "w") as handle:
            handle.write("2.1.320")
        print("Updated to 2.1.320")
    elif words[:1] == ["stop"]:
        for row in rows():
            if row.get("id") == words[1]:
                event("stop", name=row["name"], session=row["sessionId"], pid=row.get("pid"))
                if row.get("pid"):
                    os.kill(row["pid"], signal.SIGTERM)
                drop_row(row["sessionId"])
    elif words[:1] == ["rm"]:
        return remove_entry(words[1:])
    elif words[:1] == ["logs"]:
        print(f"recent output of {words[1]}")
    elif "--bg" in words:
        background([word for word in words if word != "--bg"])
    elif "--session-id" in words or "--resume" in words:
        interactive(words)
    else:  # the step's own calls go to the recorded replay beside this file
        replay = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-replay")
        os.execv(sys.executable, [sys.executable, replay, *words])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

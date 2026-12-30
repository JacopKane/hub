#!/usr/bin/env python3
"""A recording stand-in for launchctl, systemctl, osascript, caffeinate, tmux, ps, security and secret-tool.

Copy it into a folder that comes first on PATH under each tool's name. It
picks its part by the name it runs as. Every call adds a line
{"tool", "args", "stdin"} to $HUB_FAKE_TOOLS/calls.jsonl, and the tools that
keep state (what launchd loaded, what systemd runs) keep it in
$HUB_FAKE_TOOLS/state.json, so a test reads back what hub asked for and
what is still loaded. It never reaches a real job runner, terminal or app.

osascript answers from $HUB_FAKE_TOOLS/iterm.json, a list of [session id, tty]
for each iTerm session, when the script asks for ttys. Each line is printed
the way iTerm prints it, with whatever the script puts between id and tty.
If iterm-output.txt is there, it is printed as it is instead. If
osascript-error.txt is there, the listing fails with that text. A script for one
session answers OK only when that session exists, and a row may add a pane
of a private tmux server that stands in for the tab. A close script closes
that session, killing its pane, only while it still holds the tty the script
names, and answers CHANGED otherwise. When $HUB_PROBE_LOG names a file, each
send-keys to such a pane is written there with when it started, how long it
took and its exit code. tmux always says no
server runs, for tests that must not reach a real tmux. ps lists only the
processes whose pid is a file name in $HUB_FAKE_TOOLS/processes, as the
real ps shows each one, whatever it is asked. If ps-fails is there, it fails.

iTerm's windows and the tab in front of each are in $HUB_FAKE_TOOLS/front.json,
a list of {"sessions": [ids], "current": id} with the frontmost window first.
Without it, iTerm has no current window. A script that asks for the current
session of the current window gets the front window's current session.
Each tab holds one session. A select works by position, as iTerm's loop
does: `select each_window` moves the window at the found window's place to
the front, and `select each_tab` makes the session at the found tab's place in
the window now at that place the current one. `select each_session` only
picks the pane inside its tab, as in iTerm, so it changes no current tab.
`create tab` adds a session, on a new window of the row's tmux server, makes
it current, brings its window to the front, and takes the write text; `select
kept_tab` then makes the earlier one current again, and `select kept_window`
brings back the window that was in front. A close drops the session from its
window. With $HUB_FAKE_TOOLS/no-current-window there, iTerm has windows but no
current window, so `set kept_window to current window` and `select
kept_window` each stop the script unless a try holds them. With
$HUB_FAKE_TOOLS/stray-keys.txt there, its text is typed into the new tab
right after `create tab`, as keys the user types while that tab is in front.
A script that makes a tab and returns the id and tty of its current session
prints them joined with "|". A number of seconds in $HUB_FAKE_TOOLS/slow-create
makes such a script wait that long after the tab is made, before any write
and before it answers, as iTerm may do while the new shell starts. With
create-tab-silent there, it makes no tab and gives no answer for 60 s. With
$HUB_FAKE_TOOLS/slow-tab there, a script that types into a new tab, in the
script that made it or in a later one aimed at its id, types and then gives
no answer for 60 s, as a slow iTerm does, so the caller's time limit ends it.
With write-error.txt there, such a script types nothing and fails with that
text, and the tab stays. With create-tab-error.txt there, a script that makes
a tab makes none and fails at once with that text.

A script with `display dialog` opens hub's window for a key. What the user does
there is in $HUB_FAKE_KEYCHAIN/window.json: {"does", "text", "after"}. does is
types, cancels, closes (the time limit, with text half typed), refuses (no
window may open, as over SSH), dies (it ends with no output, as without a screen),
breaks (its output ends in the middle), fails (exit 1 after a whole answer) or
hangs. With after, the window answers once that file exists. The fake answers
through the script's own `return` lines, with the one line break that the real
osascript adds. An error the script does not catch goes to stderr with exit 1.
window-pid beside window.json holds the fake's process id while it is open.

security and secret-tool keep their items in $HUB_FAKE_KEYCHAIN/items.json,
a folder outside the test home, so a test can search the whole home for a
key. Their stdin is recorded without the value. A word in
$HUB_FAKE_KEYCHAIN/mode makes them fail the way the real tools do: locked,
cancelled (the user closed the window), silent (no answer), slow, forgetful
(an add that stores nothing), undeletable or unavailable.
`security -i` exits 0 also when its command failed, reads lines of at most
4,096 bytes, and `-w` prints a value with unusual characters as hex.

secret-tool follows libsecret 0.21 with GNOME Keyring 48. Almost every failure
is exit 1, and lookup and clear say nothing then, whether the item is missing
or locked. search prints the value on stdout and the attributes on stderr, and
shows a locked item without its value. In the mode locked, nobody unlocked the
keyring since the login, and then search shows a hash for each attribute. store
needs a label and takes at most 8,192 bytes. unavailable means that no keyring
runs, and no-bus that there is no D-Bus session.
"""
import json
import os
import plistlib
import re
import subprocess
import sys
import time

FOLDER = os.environ["HUB_FAKE_TOOLS"]
TOOL = os.path.basename(sys.argv[0])
ARGS = sys.argv[1:]


def load(name, missing):
    try:
        with open(os.path.join(FOLDER, name)) as handle:
            return json.load(handle)
    except FileNotFoundError:
        return missing


def save_state(state):
    with open(os.path.join(FOLDER, "state.json"), "w") as handle:
        json.dump(state, handle)


stdin = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
shown_stdin = stdin
if TOOL == "security":
    shown_stdin = re.sub(r"(?<= -w )\S+", "<value>", stdin)
elif TOOL == "secret-tool":
    shown_stdin = "<value>" if stdin else ""
with open(os.path.join(FOLDER, "calls.jsonl"), "a") as handle:
    handle.write(json.dumps({"tool": TOOL, "args": ARGS, "stdin": shown_stdin}) + "\n")
state = load("state.json", {"launchd": [], "systemd": []})

if TOOL == "launchctl":
    verb = ARGS[0] if ARGS else ""
    if verb == "bootstrap":
        with open(ARGS[2], "rb") as handle:
            label = plistlib.load(handle)["Label"]
        if label in state["launchd"]:
            print("Bootstrap failed: 5: Input/output error", file=sys.stderr)
            sys.exit(5)
        state["launchd"].append(label)
        save_state(state)
    elif verb == "bootout":
        label = ARGS[1].rsplit("/", 1)[-1]
        if label not in state["launchd"]:
            print("Boot-out failed: 3: No such process", file=sys.stderr)
            sys.exit(3)
        state["launchd"].remove(label)
        save_state(state)
    elif verb == "print":
        label = ARGS[1].rsplit("/", 1)[-1]
        if label not in state["launchd"]:
            print(f"Could not find service \"{label}\"", file=sys.stderr)
            sys.exit(113)
        print(f"{ARGS[1]} = {{\n\tstate = waiting\n\tlast exit code = 0\n}}")
    sys.exit(0)

if TOOL == "systemctl":
    words = [word for word in ARGS if not word.startswith("--")]
    verb, units = (words[0], words[1:]) if words else ("", [])
    if verb == "enable":
        state["systemd"] = sorted(set(state["systemd"]) | set(units))
    elif verb == "disable":
        state["systemd"] = sorted(set(state["systemd"]) - set(units))
    elif verb == "show":  # only -p Result --value, for the doctor
        print("success" if any(unit.endswith(".service") for unit in units) else "")
    elif verb == "is-active":
        active = all(unit in state["systemd"] for unit in units)
        print("active" if active else "inactive")
        sys.exit(0 if active else 3)
    save_state(state)
    sys.exit(0)

if TOOL == "osascript" and "display dialog" in stdin:
    KEYCHAIN = os.environ["HUB_FAKE_KEYCHAIN"]
    with open(os.path.join(KEYCHAIN, "window.json")) as handle:
        window = json.load(handle)
    pid_path = os.path.join(KEYCHAIN, "window-pid")
    with open(f"{pid_path}.{os.getpid()}", "w") as handle:
        handle.write(str(os.getpid()))
    os.rename(f"{pid_path}.{os.getpid()}", pid_path)
    does, after = window["does"], window.get("after")
    opened = time.monotonic()
    while (does == "hangs" or (after and not os.path.exists(after))) and time.monotonic() < opened + 60:
        time.sleep(0.01)
    print(f"made up osascript noise with {window.get('text')}", file=sys.stderr)
    if does == "dies":
        sys.exit(134)
    if does in ("cancels", "refuses"):
        number, reason = {"cancels": (-128, "User canceled."), "refuses": (-1713, "No user interaction allowed.")}[does]
        caught = re.search(r'on error number (\w+)\s+if \1 is (-\d+) then return "([^"]*)"\s+return "([^"]*)"\s+end try',
                           stdin)
        if not caught:
            print(f"execution error: {reason} ({number})", file=sys.stderr)
            sys.exit(1)
        print(caught[3] if int(caught[2]) == number else caught[4])
        sys.exit(0)
    gave_up = re.search(r'if gave up of reply then return "([^"]*)"', stdin)
    typed = re.search(r'return "([^"]*)" & text returned of reply', stdin)
    sys.stdout.buffer.write((gave_up[1] if does == "closes" and gave_up else typed[1] + window["text"]).encode()
                            + (b"" if does == "breaks" else b"\n"))
    sys.exit(1 if does == "fails" else 0)

if TOOL == "osascript":
    import subprocess
    script = " ".join(ARGS) + stdin
    front = load("front.json", None)

    def save_front():
        if front is not None:
            with open(os.path.join(FOLDER, "front.json"), "w") as handle:
                json.dump(front, handle)

    def window_of(session):
        return next((window for window in front or [] if session in window["sessions"]), None)

    no_current_window = not front or os.path.exists(os.path.join(FOLDER, "no-current-window"))

    def fails_outside_try(step):
        """Whether the script runs step with no current window and no try around it, which stops the script."""
        return no_current_window and step in script and not re.search(r"try\s+" + step + r"\s+end try", script)

    if "current session of current window" in script and "each_session" not in script:
        if no_current_window:
            print("execution error: Can't get current window. (-1728)", file=sys.stderr)
            sys.exit(1)
        print(front[0]["current"])
        sys.exit(0)
    if "tty of" in script and "close each_session" not in script and "create tab" not in script:
        # Answer the way iTerm does. `log` writes to stderr, and each line holds whatever the script puts between
        # the id and the tty. Inside a tell to iTerm2, a bare `tab` is iTerm's tab class, so it prints as the word.
        failure = os.path.join(FOLDER, "osascript-error.txt")
        if os.path.exists(failure):
            print(open(failure).read(), file=sys.stderr)
            sys.exit(1)
        printed = os.path.join(FOLDER, "iterm-output.txt")
        if os.path.exists(printed):  # the exact lines a real iTerm printed
            print(open(printed).read(), end="", file=sys.stderr)
            sys.exit(0)
        joined = re.search(r"\(id of each_session\) & (.+?) & \(tty of each_session\)", script)
        between = joined.group(1) if joined else "tab"
        quoted = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', between)
        in_iterm = 'tell application "iTerm2"' in script
        separator = quoted.group(1) if quoted else "tab" if between == "tab" and in_iterm else "\t"
        for session, tty, *_ in load("iterm.json", []):
            print(f"{session}{separator}{tty}", file=sys.stderr)
        sys.exit(0)
    # A script for one session: answer OK only when that session exists. A row
    # may name a pane of a private tmux server {"tmux": name, "pane": id} that
    # stands in for the tab, so its screen and keys are real.
    wanted = re.search(r'if id of each_session is "((?:[^"\\]|\\.)*)" then', script)
    rows = {row[0]: (row[2] if len(row) > 2 else None) for row in load("iterm.json", [])}
    if not wanted or wanted.group(1) not in rows:
        print("NONE")
        sys.exit(0)
    pane = rows[wanted.group(1)]

    def tmux(*words):
        own = os.path.dirname(os.path.abspath(sys.argv[0]))
        folders = [folder for folder in os.environ["PATH"].split(os.pathsep) if os.path.abspath(folder) != own]
        real = next((os.path.join(folder, "tmux") for folder in folders
                     if os.access(os.path.join(folder, "tmux"), os.X_OK)), None)
        if pane and real:
            started = time.time()
            done = subprocess.run([real, "-L", pane["tmux"], *words], capture_output=True, text=True)
            timings = os.environ.get("HUB_PROBE_LOG")
            if timings and words[0] == "send-keys":
                with open(timings, "a") as handle:
                    handle.write(f"{started:.3f} osascript {words[-2:]!r} took {time.time() - started:.3f} s, "
                                 f"exit {done.returncode} {done.stderr.strip()!r}\n")
            return done.stdout
        return ""

    closing = re.search(r'if tty of each_session is not "((?:[^"\\]|\\.)*)" then return "CHANGED"', script)
    if closing and "close each_session" in script:
        # Close only when the session still holds that tty, as iTerm checks it in the same script.
        def device(tty):
            if ":" in tty and tty.replace(":", "").isdigit():
                return tty
            try:
                number = os.stat(tty).st_rdev
            except OSError:
                return tty
            return f"{os.major(number)}:{os.minor(number)}"
        held = {row[0]: row[1] for row in load("iterm.json", [])}[wanted.group(1)]
        if device(closing.group(1)) != device(held):
            print("CHANGED")
            sys.exit(0)
        if pane:
            tmux("kill-pane", "-t", pane["pane"])
        left = [row for row in load("iterm.json", []) if row[0] != wanted.group(1)]
        with open(os.path.join(FOLDER, "iterm.json"), "w") as handle:
            json.dump(left, handle)
        window = window_of(wanted.group(1))
        if window:
            window["sessions"].remove(wanted.group(1))
            if not window["sessions"]:
                front.remove(window)
            elif window["current"] == wanted.group(1):
                window["current"] = window["sessions"][-1]
            save_front()
        print("OK")
        sys.exit(0)
    if "create tab" in script and os.path.exists(os.path.join(FOLDER, "create-tab-silent")):
        time.sleep(60)  # iTerm is stuck, so no tab is made and no answer comes back in time
        sys.exit(0)
    types_into_new_tab = "write text" in script and ("create tab" in script or wanted.group(1).startswith("ITERM-NEW"))
    if "create tab" in script and os.path.exists(os.path.join(FOLDER, "create-tab-error.txt")):
        print(open(os.path.join(FOLDER, "create-tab-error.txt")).read(), file=sys.stderr)
        sys.exit(1)
    if "create tab" in script:
        # The new tab is a new window of the row's tmux server, listed in iterm.json and made current in its
        # iTerm window. The write text that follows goes to it.
        if fails_outside_try("set kept_window to current window"):
            print("execution error: Can't get current window. (-1728)", file=sys.stderr)
            sys.exit(1)
        made = tmux("new-window", "-d", "-P", "-F", "#{pane_id} #{pane_tty}").split()
        rows_now = load("iterm.json", [])
        new_session = f"ITERM-NEW{len(rows_now) + 1}"
        if len(made) == 2:
            rows_now.append([new_session, made[1], {"tmux": pane["tmux"], "pane": made[0]}])
        else:
            rows_now.append([new_session, f"/dev/ttys9{len(rows_now):02d}"])
        with open(os.path.join(FOLDER, "iterm.json"), "w") as handle:
            json.dump(rows_now, handle)
        window = window_of(wanted.group(1))
        if window:
            kept = window["current"]
            keeps_window = "set kept_window to current window" in script and not no_current_window
            kept_window = front[0] if keeps_window else None
            window["sessions"].append(new_session)
            window["current"] = kept if "select kept_tab" in script else new_session
            front.remove(window)  # iTerm brings the window of a new tab to the front
            front.insert(0, window)
            if kept_window is not None and "select kept_window" in script:
                front.remove(kept_window)
                front.insert(0, kept_window)
            save_front()
        if fails_outside_try("select kept_window"):  # the new tab stays, empty
            print("execution error: The variable kept_window is not defined. (-2753)", file=sys.stderr)
            sys.exit(1)
        pane = rows_now[-1][2] if len(rows_now[-1]) > 2 else None
        stray = os.path.join(FOLDER, "stray-keys.txt")
        if pane and os.path.exists(stray):  # keys the user types while the new tab is in front
            tmux("send-keys", "-t", pane["pane"], "-l", open(stray).read())
        slow_create = os.path.join(FOLDER, "slow-create")
        if os.path.exists(slow_create):  # the new shell is slow to start, and iTerm may answer only once it has
            time.sleep(float(open(slow_create).read().strip() or 0))
        if re.search(r"return \(id of current session of new_tab\) & \"\|\" & \(tty of current session of new_tab\)",
                     script):
            print(f"{rows_now[-1][0]}|{rows_now[-1][1]}")
            sys.exit(0)
    else:
        window = window_of(wanted.group(1))
        if window:
            # The loop holds each_window as an index into iTerm's windows and each_tab as an index into that
            # window's tabs, so each select acts on whatever window sits at that index when it runs.
            place, tab = front.index(window), window["sessions"].index(wanted.group(1))
            for step in re.findall(r"select (each_window|each_tab|each_session)\b", script):
                at = front[place]
                if step == "each_window":
                    front.remove(at)
                    front.insert(0, at)
                elif tab < len(at["sessions"]):
                    if step == "each_tab":  # selecting a session changes only its own tab's active pane
                        at["current"] = at["sessions"][tab]
                else:
                    print("execution error: Can't get tab of window. Invalid index. (-1719)", file=sys.stderr)
                    sys.exit(1)
            save_front()
    if types_into_new_tab and os.path.exists(os.path.join(FOLDER, "write-error.txt")):
        print(open(os.path.join(FOLDER, "write-error.txt")).read(), file=sys.stderr)
        sys.exit(1)
    # A write is a quoted text, one key by its character id, or a key joined to a text with &.
    text = re.search(r'write text (?:\(\(character id (\d+)\) & )?"((?:[^"\\]|\\.)*)"\)?( newline NO)?', script)
    key = re.search(r"write text \(character id (\d+)\) newline NO", script)
    key_names = {"13": "Enter", "21": "C-u", "27": "Escape", "127": "BSpace"}
    if "contents of each_session" in script:
        print(tmux("capture-pane", "-p", "-t", pane["pane"]) if pane else "", end="")
    elif key:
        tmux("send-keys", "-t", pane and pane["pane"], key_names.get(key.group(1), "Enter"))
        print("OK")
    elif text:
        if text.group(1):
            tmux("send-keys", "-t", pane and pane["pane"], key_names.get(text.group(1), "Enter"))
        typed = re.sub(r"\\(.)", r"\1", text.group(2))
        if typed:
            tmux("send-keys", "-t", pane and pane["pane"], "-l", typed)
        if not text.group(3):
            tmux("send-keys", "-t", pane and pane["pane"], "Enter")
        print("OK")
    else:
        print("OK")
    if types_into_new_tab and os.path.exists(os.path.join(FOLDER, "slow-tab")):
        sys.stdout.flush()
        time.sleep(60)  # the tab is made and its line typed, but no answer comes back in time
    sys.exit(0)

if TOOL in ("security", "secret-tool"):
    KEYCHAIN = os.environ["HUB_FAKE_KEYCHAIN"]
    ITEMS = os.path.join(KEYCHAIN, "items.json")
    mode_path = os.path.join(KEYCHAIN, "mode")
    mode = open(mode_path).read().strip() if os.path.exists(mode_path) else ""

    def fail(text, code):
        print(f"{TOOL}: {text}", file=sys.stderr)
        sys.exit(code)

    def items():
        return json.load(open(ITEMS)) if os.path.exists(ITEMS) else {}

    def save_items(kept):
        os.makedirs(KEYCHAIN, exist_ok=True)
        with open(ITEMS, "w") as handle:
            json.dump(kept, handle)

    def answer_for_a_value():
        """What the tool does when it needs the value of an item and the keychain does not open."""
        if mode == "silent":
            time.sleep(60)
        if mode == "slow":
            time.sleep(1)
        if mode == "locked":
            fail("SecKeychainItemCopyContent: User interaction is not allowed.", 36)
        if mode == "cancelled":
            fail("SecKeychainItemCopyContent: User canceled the operation.", 128)

    def option(words, name):
        return words[words.index(name) + 1] if name in words else None

if TOOL == "security":
    verb = ARGS[0] if ARGS else ""
    place = f"{option(ARGS, '-s')}/{option(ARGS, '-a')}"
    if verb == "-i":
        commands = [piece for line in stdin.split("\n")
                    for piece in [line[at:at + 4095] for at in range(0, max(len(line), 1), 4095)] if piece]
        for command in commands:
            words = command.split()
            place = f"{option(words, '-s')}/{option(words, '-a')}"
            if words[0] != "add-generic-password" or None in (option(words, "-s"), option(words, "-a"),
                                                              option(words, "-w")):
                print(f"security: {words[0]}: unknown command", file=sys.stderr)
                continue
            answer_for_a_value()
            if place in items() and "-U" not in words:
                print("add-generic-password: returned 45", file=sys.stderr)
            elif mode != "forgetful":
                save_items(dict(items(), **{place: option(words, "-w")}))
        sys.exit(0)
    if verb in ("find-generic-password", "delete-generic-password"):
        kept = items()
        if mode == "unavailable" or (mode == "undeletable" and verb == "delete-generic-password"):
            fail("SecKeychainSearchCopyNext: User interaction is not allowed.", 36)
        if place not in kept:
            fail("SecKeychainSearchCopyNext: The specified item could not be found in the keychain.", 44)
        if verb == "delete-generic-password":
            del kept[place]
            save_items(kept)
        elif "-w" in ARGS:
            answer_for_a_value()
            value = kept[place]
            print(value if re.fullmatch(r"[ -~]*", value) else value.encode().hex())
        else:
            print('class: "genp"')
        sys.exit(0)
    fail(f"{verb}: not a command the fake knows", 2)

if TOOL == "secret-tool":
    verb, words = (ARGS[0], [word for word in ARGS[1:] if not word.startswith("--")]) if ARGS else ("", [])
    place = f"{option(words, 'service')}/{option(words, 'account')}"
    if verb not in ("search", "lookup", "store", "clear"):
        fail(f"{verb}: not a command the fake knows", 2)
    if verb == "store" and not any(word.startswith("--label=") for word in ARGS):
        fail("must specify a label for the new item", 2)
    if mode == "unavailable":
        fail("The name org.freedesktop.secrets was not provided by any .service files", 1)
    if mode == "no-bus":
        fail("Cannot autolaunch D-Bus without X11 $DISPLAY", 1)
    kept, opens = items(), mode not in ("locked", "cancelled")
    if verb == "search":
        print("secret-tool-WARNING: a made up warning that names no item", file=sys.stderr)
        if place in kept:
            print("[/1]\nlabel = made up\n" + (f"secret = {kept[place]}" if opens else ""))
            if not opens:
                print("secret-tool: Cannot get secret of a locked object", file=sys.stderr)
            for name, value in zip(words[::2], words[1::2]):
                print(f"attribute.gkr:compat:hashed:{name} = 0b8e8d3c" if mode == "locked" else
                      f"attribute.{name} = {value}", file=sys.stderr)
        sys.exit(0)
    if verb == "clear":
        if not opens or mode == "undeletable" or place not in kept:
            sys.exit(1)
        del kept[place]
        save_items(kept)
        sys.exit(0)
    time.sleep({"silent": 60, "slow": 1}.get(mode, 0))
    if verb == "store":
        if not opens:
            fail("Cannot create an item in a locked collection", 1)
        save_items(kept if mode == "forgetful" else dict(kept, **{place: stdin[:8192]}))
    elif not opens or place not in kept:
        sys.exit(1)
    else:
        print(kept[place], end="")
    sys.exit(0)

if TOOL == "tmux":
    print("no server running on /tmp/tmux-fake/default", file=sys.stderr)
    sys.exit(1)

if TOOL == "ps":
    # hub's listing of every process: only the windows the fake claude put in processes/, read from the real ps
    # one pid at a time, so a test never reads the machine's own process table.
    if os.path.exists(os.path.join(FOLDER, "ps-fails")):
        print("ps: the process table could not be read", file=sys.stderr)
        sys.exit(1)
    folder = os.path.join(FOLDER, "processes")
    for pid in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if pid.isdigit():
            real = "/bin/ps" if os.path.exists("/bin/ps") else "/usr/bin/ps"
            print(subprocess.run([real, "-ww", "-o", "pid=,args=", "-p", pid], capture_output=True,
                                 text=True).stdout, end="")
    sys.exit(0)

sys.exit(0)  # caffeinate and anything else: recorded only

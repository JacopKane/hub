"""Which terminal a chat runs in, where its tab or pane is, and typing into it.

    detect(env)                 "tmux", "iterm" or "plain"
    locate(record)              the chat's tmux pane or iTerm session, or None
    find(record)                (that location or None, and whether every terminal it looked at answered)
    type_into(location, text)   types text and Enter there (enter=False: no Enter)
    press(location, key)        presses enter, esc or backspace there
    screen(location)            the text on that pane or tab now, or None
    gone(location)              whether the terminal answers that it has no such pane or tab
    open_tab_result(next_to, line)
                                opens a new iTerm tab or tmux window next to that location and types line there,
                                and keeps the tab that was in front there. Returns "typed", "refused", or "unsure"
                                when the terminal gave no answer to the typing in time, so the line may have been
                                typed. A new iTerm tab that refuses the line is closed again
    open_tab(next_to, line)     whether open_tab_result typed it
    focus(location)             brings that pane or tab to the front of its terminal
    in_front(location)          whether that pane or tab is the one the user sees in its terminal
    close(location, tty)        closes that pane or tab, only while it still holds that tty
    notify(title, text)         shows a notification with a sound on macOS; elsewhere it does nothing
    processes_on(tty)           [(pid, words)] of every process in that terminal now
                                (foreground=True: only its foreground process group,
                                parents=True: [(pid, parent pid, words)])
    machine_processes()         [(pid, words)] of every process on the machine now, from /proc
                                or else ps, None when that listing fails

tmux inside iTerm counts as tmux, because the pane is what a restart reopens.
locate() matches the tty in a chat's session record (sessions.note writes
it) against `tmux list-panes -a` and then the iTerm sessions, read through
osascript. A plain terminal has no location, so a restart holds those chats
and names them. A part never calls tmux or osascript itself.
"""
import os
import platform
import shutil
import subprocess

TIMEOUT = 5
# Making a new iTerm tab gets a longer limit than TIMEOUT. iTerm may answer `create tab` only once the new tab's
# shell has started, which can take longer than TIMEOUT on a busy Mac. That was not checked with a real iTerm.
NEW_TAB_SECONDS = 30
# Inside a tell to iTerm2, `tab` is iTerm's tab class, and `log` prints it as the word "tab", not a tab
# character. So the id and the tty are joined with "|", which neither of them holds.
ITERM_SEPARATOR = "|"
ITERM_TTYS = ('tell application "iTerm2" to repeat with each_window in windows\n'
              ' repeat with each_tab in tabs of each_window\n'
              '  repeat with each_session in sessions of each_tab\n'
              f'   log (id of each_session) & "{ITERM_SEPARATOR}" & (tty of each_session)\n'
              '  end repeat\n end repeat\nend repeat')


def detect(env=None):
    env = os.environ if env is None else env
    if env.get("TMUX"):
        return "tmux"
    if env.get("TERM_PROGRAM") == "iTerm.app":
        return "iterm"
    return "plain"


NO_ANSWER = "no answer"  # what _run gives, when asked, for a program that did not answer within TIMEOUT


def _run(args, stdin=None, late=None, seconds=None):
    """The finished program, or None when it is missing or fails to start. A program that does not answer within
    seconds, TIMEOUT unless given, gives late, which is None unless the caller must tell that from a refusal."""
    program = shutil.which(args[0])
    if program is None:
        return None
    try:
        return subprocess.run([program, *args[1:]], capture_output=True, text=True,
                              timeout=TIMEOUT if seconds is None else seconds, input=stdin,
                              stdin=None if stdin is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return late
    except OSError:
        return None


def _tmux(server, *args, late=None):
    return _run(["tmux", *(["-L", server] if server else []), *args], late=late)


def _device(tty):
    """(name, major:minor) of a tty as a device path, a ps name such as ttys003, or a /proc major:minor."""
    tty = (tty or "").strip()
    if not tty:
        return None, None
    if ":" in tty and tty.replace(":", "").isdigit():
        return None, tty
    path = tty if tty.startswith("/dev/") else "/dev/" + tty
    try:
        device = os.stat(path).st_rdev
        number = f"{os.major(device)}:{os.minor(device)}"
    except OSError:
        number = None
    return os.path.basename(path), number


def same_tty(first, second):
    first_name, first_number = _device(first)
    second_name, second_number = _device(second)
    if first_name and first_name == second_name:
        return True
    return bool(first_number) and first_number == second_number


def _linux_tty(tty_nr):
    """The major:minor of the tty_nr field in /proc/<pid>/stat, or None for no terminal."""
    if not tty_nr:
        return None
    return f"{(tty_nr >> 8) & 0xfff}:{(tty_nr & 0xff) | ((tty_nr >> 12) & 0xfff00)}"


def _processes_from_proc(tty, foreground=False, parents=False):
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", encoding="utf-8", errors="replace") as handle:
                fields = handle.read().rsplit(")", 1)[1].split()
            with open(f"/proc/{name}/cmdline", "rb") as handle:
                words = [word.decode("utf-8", "replace") for word in handle.read().split(b"\0") if word]
        except (OSError, IndexError):
            continue
        number = _linux_tty(int(fields[4])) if len(fields) > 4 and fields[4].lstrip("-").isdigit() else None
        if foreground and (len(fields) < 6 or fields[2] != fields[5]):
            continue  # its process group (field 2) is not the terminal's foreground group (field 5)
        if number and words and same_tty(number, tty):
            if parents:
                found.append((int(name), int(fields[1]), words))  # field 1 is the parent pid
            else:
                found.append((int(name), words))
    return found


def processes_on(tty, foreground=False, parents=False):
    """[(pid, words)] of every process whose terminal is tty, read from /proc or else from ps.

    words is the command line. From ps it is split on spaces, so a path with
    a space in it comes back in pieces. An unreadable listing gives [].
    With foreground=True only the terminal's foreground process group counts,
    which ps marks with a "+" in its state. login and jobs left in the
    background, such as MCP servers that outlived a chat, are left out.
    With parents=True each entry is (pid, parent pid, words).
    """
    name, _number = _device(tty)
    if not name and not _number:
        return []
    if os.path.isdir("/proc/self"):
        return _processes_from_proc(tty, foreground, parents)
    if not name:
        return []
    result = _run(["ps", "-ww", "-t", name, "-o", "pid=,ppid=,stat=,command="])
    if result is None or result.returncode != 0:
        return []
    rows = [line.split() for line in result.stdout.splitlines()]
    return [(int(fields[0]), int(fields[1]), fields[3:]) if parents else (int(fields[0]), fields[3:])
            for fields in rows if len(fields) > 3 and fields[0].isdigit() and fields[1].isdigit()
            and (not foreground or "+" in fields[2])]


def _command_line(folder, name):
    """The words of /proc/<name>/cmdline in folder, or [] when the process ended or can not be read."""
    try:
        with open(os.path.join(folder, name, "cmdline"), "rb") as handle:
            return [word.decode("utf-8", "replace") for word in handle.read().split(b"\0") if word]
    except OSError:
        return []


def _machine_processes_from_proc(folder):
    try:
        names = [name for name in os.listdir(folder) if name.isdigit()]
    except OSError:
        return None
    lines = ((int(name), _command_line(folder, name)) for name in names)
    return [(pid, words) for pid, words in lines if words]


def machine_processes():
    """[(pid, words)] of every process on the machine, read from /proc or else from ps, or None when that fails.

    From /proc each word is one whole argument. From ps the command line is split on spaces, as in processes_on.
    HUB_TEST_PROCESSES and HUB_TEST_PROC name stand-ins for ps and /proc, so a test never sees the processes of the
    machine it runs on.
    """
    proc = os.environ.get("HUB_TEST_PROC") or "/proc"
    if os.path.isdir(proc):
        return _machine_processes_from_proc(proc)
    result = _run([os.environ.get("HUB_TEST_PROCESSES") or "ps", "-A", "-ww", "-o", "pid=,args="])
    if result is None or result.returncode != 0:
        return None
    rows = [line.split() for line in result.stdout.splitlines()]
    return [(int(fields[0]), fields[1:]) for fields in rows if len(fields) > 1 and fields[0].isdigit()]


NO_TMUX_SERVER = ("no server running", "error connecting")  # what tmux says when no server runs, an answer too
ITERM_TIMED_OUT = "(-1712)"  # the AppleEvent timed out, so iTerm may run and hold the tab, and it is asked again


def _locate_tmux(tty, server):
    """(the pane, or None, and whether tmux answered). A missing tmux or a tmux with no server answers."""
    if shutil.which("tmux") is None:
        return None, True
    result = _tmux(server, "list-panes", "-a", "-F", "#{pane_id}\t#{pane_tty}", late=NO_ANSWER)
    if result is None or result is NO_ANSWER:
        return None, False
    if result.returncode != 0:
        return None, any(words in result.stderr for words in NO_TMUX_SERVER)
    for line in result.stdout.splitlines():
        pane, _, pane_tty = line.partition("\t")
        if pane and same_tty(tty, pane_tty):
            return {"kind": "tmux", "server": server, "pane": pane}, True
    return None, True


def _iterm_row(line):
    """(session id, tty) of one listed line, split at "|" or a tab character, or ("", "") with neither."""
    separator = ITERM_SEPARATOR if ITERM_SEPARATOR in line else "\t"
    session, found, session_tty = line.partition(separator)
    return (session, session_tty) if found else ("", "")


def _locate_iterm(tty):
    """(the session, or None, and whether osascript answered). A missing osascript answers, and so does an error,
    such as iTerm not installed (-1728, -10814) or Automation refused (-1743), unless the AppleEvent timed out."""
    if shutil.which("osascript") is None:
        return None, True
    result = _run(["osascript", "-e", ITERM_TTYS], late=NO_ANSWER)
    if result is None or result is NO_ANSWER:
        return None, False
    if result.returncode != 0:
        return None, ITERM_TIMED_OUT not in result.stderr
    for line in (result.stdout + result.stderr).splitlines():  # `log` writes to stderr
        session, session_tty = _iterm_row(line)
        if session and same_tty(tty, session_tty):
            return {"kind": "iterm", "session": session.strip()}, True
    return None, True


def find(record, tmux_server=None, kinds=("tmux", "iterm")):
    """(the location of the chat whose session record this is, or None, and whether every terminal looked at
    answered). A chat that is not found where every terminal answered runs in none of them."""
    tty = (record or {}).get("tty")
    if not tty:
        return None, True
    answered = True
    for kind in kinds:
        if kind == "tmux":
            found, kind_answered = _locate_tmux(tty, tmux_server)
        elif kind == "iterm":
            found, kind_answered = _locate_iterm(tty)
        else:
            found, kind_answered = None, True
        if found:
            return found, True
        answered = answered and kind_answered
    return None, answered


def locate(record, tmux_server=None, kinds=("tmux", "iterm")):
    """The location of the chat whose session record this is, or None."""
    return find(record, tmux_server, kinds)[0]


def _applescript_string(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _iterm_script(session, action):
    """A script that runs action on the one session with that id. It prints OK, or NONE when no session has it."""
    return (f'tell application "iTerm2" to repeat with each_window in windows\n'
            f' repeat with each_tab in tabs of each_window\n'
            f'  repeat with each_session in sessions of each_tab\n'
            f'   if id of each_session is {_applescript_string(session)} then\n'
            f'    {action}\n'
            f'   end if\n'
            f'  end repeat\n end repeat\nend repeat\nreturn "NONE"')


def _iterm_result(session, action):
    """"typed" when the script ran on that session, "unsure" when iTerm gave no answer in time, else "refused"."""
    result = _run(["osascript", "-e", _iterm_script(session, action + '\n    return "OK"')], late=NO_ANSWER)
    if result is NO_ANSWER:
        return "unsure"
    return "typed" if result and result.returncode == 0 and result.stdout.strip() == "OK" else "refused"


def _iterm(session, action):
    return _iterm_result(session, action) == "typed"


KEYS = {"enter": ("Enter", 13), "esc": ("Escape", 27), "backspace": ("BSpace", 127),
        "clear-line": ("C-u", 21), "interrupt": ("C-c", 3)}


def _leave_tmux_mode(server, pane):
    """Bring a scrolled pane back to its program, since a pane in copy mode or another tmux mode takes no typed text.
    Returns False when the pane is still in a mode."""
    for leave in (("send-keys", "-t", pane, "-X", "cancel"), ("copy-mode", "-q", "-t", pane), None):
        mode = _tmux(server, "display-message", "-p", "-t", pane, "#{pane_in_mode}")
        if mode is None or mode.returncode != 0 or mode.stdout.strip() in ("", "0"):
            return True  # a pane that is gone is told by the typing itself
        if leave:
            _tmux(server, *leave)
    return False


def type_into(location, text, enter=True):
    """Type text, then Enter unless enter is False, at the location. Returns whether it was typed.

    tmux and iTerm both aim at the pane or session id, never the tty, so a
    tty that a new tab took over gets nothing, and a closed one returns False.
    """
    if not location:
        return False
    if location["kind"] == "tmux":
        return _type_into_tmux(location.get("server"), location["pane"], text, enter) == "typed"
    if location["kind"] == "iterm":
        ending = "" if enter else " newline NO"
        return _iterm(location["session"], f"tell each_session to write text {_applescript_string(text)}{ending}")
    return False


def _type_into_tmux(server, pane, text, enter):
    """type_into for a tmux pane. Returns "typed", "refused", or "unsure" when a key went out but tmux gave no answer
    in time, so the text, and the Enter, may have arrived."""
    if not _leave_tmux_mode(server, pane):
        return "refused"
    typed = _tmux(server, "send-keys", "-t", pane, "-l", text, late=NO_ANSWER) if text else _tmux(
        server, "has-session", "-t", pane)
    if typed is NO_ANSWER:
        return "unsure"
    if typed is None or typed.returncode != 0:
        return "refused"
    if not enter:
        return "typed"
    entered = _tmux(server, "send-keys", "-t", pane, "Enter", late=NO_ANSWER)
    if entered is NO_ANSWER:
        return "unsure"
    return "typed" if entered and entered.returncode == 0 else "refused"


def open_tab(next_to, line):
    """Open a new tab (iTerm) or window (tmux) next to the location and type line there. Returns whether it was typed."""
    return open_tab_result(next_to, line) == "typed"


def open_tab_result(next_to, line):
    """open_tab, but returns "typed", "refused", or "unsure" when the terminal gave no answer in time. Unsure means
    the tab may be there with the line typed and running, so the caller must not start the chat anywhere else."""
    if not next_to:
        return "refused"
    # A new shell can read one key before its prompt, as oh-my-zsh's update question does, and turn "cd" into "d".
    # The leading space gives it that key. A shell that reads no key just skips the space.
    typed = " " + line
    if next_to["kind"] == "tmux":
        server = next_to.get("server")
        window = _tmux(server, "display-message", "-p", "-t", next_to["pane"], "#{window_id}")  # new-window takes no pane
        if window is None or window.returncode != 0 or not window.stdout.strip():
            return "refused"
        # A new window that did not answer in time has no line typed yet, so it counts as refused
        made = _tmux(server, "new-window", "-d", "-a", "-t", window.stdout.strip(), "-P", "-F", "#{pane_id}")
        pane = made.stdout.strip() if made is not None and made.returncode == 0 else ""
        return _type_into_tmux(server, pane, typed, True) if pane else "refused"
    if next_to["kind"] == "iterm":
        return _open_iterm_tab(next_to["session"], typed)
    return "refused"


def _new_iterm_tab(session):
    """(id, tty) of the session in a new tab next to that session, or None when iTerm made none or gave no answer.

    iTerm makes a new tab the current one and brings its window to the front, so the tab and the window that were
    in front are selected again. iTerm can have no current window, such as after its front window closed while it
    sat behind another app, so both steps on that window sit in a try. The script waits as long as NEW_TAB_SECONDS,
    in case iTerm answers only once the new tab's shell has started. That was not checked with a real iTerm."""
    script = _iterm_script(session, 'try\n'
                                    '     set kept_window to current window\n'
                                    '    end try\n'
                                    '    set kept_tab to current tab of each_window\n'
                                    '    tell each_window to set new_tab to (create tab with default profile)\n'
                                    '    select kept_tab\n'
                                    '    try\n'
                                    '     select kept_window\n'
                                    '    end try\n'
                                    '    return (id of current session of new_tab) & '
                                    f'"{ITERM_SEPARATOR}" & (tty of current session of new_tab)')
    made = _run(["osascript", "-e", script], seconds=NEW_TAB_SECONDS)
    if made is None or made.returncode != 0:
        return None
    new_session, _, new_tty = made.stdout.strip().partition(ITERM_SEPARATOR)
    return (new_session, new_tty) if new_session and new_tty else None


def _open_iterm_tab(session, typed):
    """open_tab_result in iTerm. It makes the tab, then types into that tab by its id.

    When iTerm gives no answer to making the tab, nothing was typed. That counts as refused, so the caller may start
    the chat elsewhere. A key the user types while the new tab is in front lands in its shell, so the write starts with
    Ctrl-U (character id 21), which clears the line first. When iTerm refuses the write, the tab hub just made holds
    only its shell, so hub closes it again."""
    made = _new_iterm_tab(session)
    if made is None:
        return "refused"
    new_session, new_tty = made
    written = _iterm_result(new_session, 'tell each_session to write text '
                                         f'((character id 21) & {_applescript_string(typed)})')
    if written == "refused":
        close({"kind": "iterm", "session": new_session}, new_tty)
    return written


def notify(title, text):
    """Show a notification with the Basso sound on macOS. Returns whether it was shown; elsewhere it does nothing."""
    if platform.system() != "Darwin":
        return False
    shown = _run(["osascript", "-e", f"display notification {_applescript_string(text)} with title "
                                    f"{_applescript_string(title)} sound name \"Basso\""])
    return bool(shown) and shown.returncode == 0


def press(location, key):
    """Press one of KEYS at the location. Returns whether it was sent."""
    if not location or key not in KEYS:
        return False
    tmux_key, code = KEYS[key]
    if location["kind"] == "tmux":
        if not _leave_tmux_mode(location.get("server"), location["pane"]):
            return False
        sent = _tmux(location.get("server"), "send-keys", "-t", location["pane"], tmux_key)
        return bool(sent) and sent.returncode == 0
    if location["kind"] == "iterm":
        return _iterm(location["session"], f"tell each_session to write text (character id {code}) newline NO")
    return False


def screen(location):
    """The text the pane or tab shows now, or None when it is gone."""
    if not location:
        return None
    if location["kind"] == "tmux":
        result = _tmux(location.get("server"), "capture-pane", "-p", "-t", location["pane"])
        return result.stdout if result is not None and result.returncode == 0 else None
    if location["kind"] == "iterm":
        result = _run(["osascript", "-e", _iterm_script(location["session"], "return contents of each_session")])
        if result is None or result.returncode != 0 or result.stdout.strip() == "NONE":
            return None
        return result.stdout
    return None


def gone(location):
    """Whether the terminal answered that it has no such pane or session. No answer, as from a busy terminal, is
    False. tmux answers with an error when its server has ended, and then the pane is gone too."""
    if location["kind"] == "tmux":
        result = _tmux(location.get("server"), "list-panes", "-a", "-F", "#{pane_id}")
        return result is not None and (result.returncode != 0 or location["pane"] not in result.stdout.split())
    result = _run(["osascript", "-e", _iterm_script(location["session"], 'return "OK"')])
    return result is not None and result.returncode == 0 and result.stdout.strip() == "NONE"


def focus(location):
    """Bring the location to the front of its terminal: its tmux window and pane, or its iTerm window, tab and
    session. It sends iTerm no activate.

    The iTerm script selects the session and the tab before the window. The loop holds the window as an index into
    iTerm's windows, which run front to back, so selecting the window first would move it to the front and point
    that index at another window."""
    if not location:
        return False
    if location["kind"] == "tmux":
        server, pane = location.get("server"), location["pane"]
        window = _tmux(server, "select-window", "-t", pane)
        chosen = _tmux(server, "select-pane", "-t", pane)
        return bool(window) and bool(chosen) and window.returncode == 0 and chosen.returncode == 0
    if location["kind"] == "iterm":
        return _iterm(location["session"], "select each_session\n    select each_tab\n    select each_window")
    return False


def in_front(location):
    """Whether the location is what the user sees in its terminal: the active pane of the active window of an
    attached tmux session, or the current session of iTerm's front window. False when that can not be read."""
    if not location:
        return False
    if location["kind"] == "tmux":
        found = _tmux(location.get("server"), "display-message", "-p", "-t", location["pane"],
                      "#{pane_active} #{window_active} #{session_attached}")
        if found is None or found.returncode != 0:
            return False
        flags = found.stdout.split()
        return len(flags) == 3 and flags[:2] == ["1", "1"] and flags[2].isdigit() and int(flags[2]) > 0
    if location["kind"] == "iterm":
        found = _run(["osascript", "-e", 'tell application "iTerm2" to return id of current session of current window'])
        return bool(found) and found.returncode == 0 and found.stdout.strip() == location["session"]
    return False


def close(location, tty):
    """Close the pane or tab at the location, only while it still holds tty. Returns whether it closed.

    Both aim at the pane or session id the plan saw. tmux starts pane ids
    again at %0 after its server restarts, so the tty check guards against a
    reused id. iTerm checks the tty and closes in one script, so no other tab
    can take the tty in between.
    """
    if not location or not tty:
        return False
    if location["kind"] == "tmux":
        server, pane = location.get("server"), location["pane"]
        found = _tmux(server, "display-message", "-p", "-t", pane, "#{pane_id}\t#{pane_tty}")
        if found is None or found.returncode != 0:
            return False
        pane_id, _, pane_tty = found.stdout.strip().partition("\t")
        if pane_id != pane or not same_tty(tty, pane_tty):
            return False
        closed = _tmux(server, "kill-pane", "-t", pane)
        return bool(closed) and closed.returncode == 0
    if location["kind"] == "iterm":
        name, number = _device(tty)
        wanted = "/dev/" + name if name else number
        return _iterm(location["session"], f'if tty of each_session is not {_applescript_string(wanted)} then '
                                           f'return "CHANGED"\n    close each_session')
    return False

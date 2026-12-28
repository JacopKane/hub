"""Which chats run, what each is named, and whether a chat is still alive.

It uses only documented signals. The session id and `session_title` come
from hook input (SessionStart and UserPromptSubmit carry the title once one
is set). A chat's inbox address is CLAUDE_CODE_MESSAGING_SOCKET, which Claude
Code exports to its hooks. The list of chats is `claude agents --json`,
which only reads and takes about 0.1 s, cached here for a few seconds.

Parts that read chats call note() for SessionStart, UserPromptSubmit and
SessionEnd. At SessionStart it writes one record per chat in
<state>/sessions/<session id>.json, with the pid of the chat's own process
(the hook's parent, past any shell), that process's start time, its tty and
its arguments. alive(pid, start) is the one liveness test, so a reused pid
never counts as alive.

One chat can be open in two windows, each its own process with the same
session id. The record lists each window under "windows", added at its
SessionStart or at its first UserPromptSubmit. At SessionEnd a window drops
its own entry, and the record stays while another listed window runs. Then
the record's own pid and start name a window that still runs. A hook looks
at its own process at most once (this_window): always at a start or an end,
and at other events only when the inbox address does not match. On macOS one
look runs ps several times, so the hook looks before it takes the lock.

Every write of a record holds one lock (WINDOWS_LOCK) and reads the record
again inside it, so two windows that close at once do not each keep the
other in the record, and a window's prompt does not write back a window that
just closed. Whether another listed window still runs is checked under the
lock, and that check can run ps. Code that holds counts.lock may take this
lock, and nothing takes another lock while it holds this one.

A listing that is slow or fails returns None and writes one line to the
doctor log, and callers then go on without it.
"""
import calendar
import functools
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import time
import unicodedata

from . import files, private_chats

FOLDER = "sessions"
LISTING = os.path.join(FOLDER, "listing.json")
WINDOWS_LOCK = os.path.join(FOLDER, "windows.lock")
LISTING_SECONDS = 3  # how long one listing answers every hook
LISTING_TIMEOUT = 1.5
DOCTOR_LOG = "doctor.log"
SHELLS = {"sh", "bash", "zsh", "dash", "fish", "ksh"}
PRINT_FLAG = re.compile(r"--print|-c*p[cdnrw]*")  # -p also joined with claude's other short flags, such as -pc
SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
# Folders where an app starts claude by itself for a moment, to read the plan's usage. Nobody works in them.
APP_PROBE_FOLDERS = ("/Library/Application Support/CodexBar/ClaudeProbe",)


# processes

def _ps_run(field, pid):
    """ps's answer for one field of pid, in C and UTC, or None when ps cannot run."""
    try:
        return subprocess.run(["ps", "-o", field + "=", "-p", str(pid)], capture_output=True, text=True,
                              env=dict(os.environ, LC_ALL="C", TZ="UTC"), timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _ps(field, pid):
    process = _ps_run(field, pid)
    return " ".join(process.stdout.split()) if process else ""


def _darwin_start(pid):
    """The start time of pid to the microsecond on macOS, from sysctl, or "".

    `ps -o lstart` counts whole seconds, so a pid reused in the same second
    would pass for the old process. kinfo_proc begins with the start timeval.
    """
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        mib = (ctypes.c_int * 4)(1, 14, 1, pid)  # CTL_KERN, KERN_PROC, KERN_PROC_PID
        buffer = ctypes.create_string_buffer(1024)
        size = ctypes.c_size_t(len(buffer))
        if libc.sysctl(mib, 4, buffer, ctypes.byref(size), None, 0) != 0 or size.value < 16:
            return ""
        seconds, microseconds = struct.unpack_from("qi", buffer.raw, 0)
    except (OSError, AttributeError, ValueError, struct.error):
        return ""
    return f"us:{seconds}.{microseconds:06d}" if seconds > 0 else ""


def _darwin_args(pid):
    """The arguments of pid on macOS, each one whole, from sysctl, or None when they can not be read.

    `ps` joins them with spaces, so a value with a space in it could not be
    told from two. KERN_PROCARGS2 gives the count, the program's path padded
    with zero bytes to a multiple of 8, the arguments and then the
    environment. Only the counted arguments are read, and nothing of the
    environment is kept. An empty first argument looks like padding and would
    move the count into the environment, so a start that is not a multiple
    of 8 counts as not read.
    """
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
        size = ctypes.c_size_t(os.sysconf("SC_ARG_MAX"))
        buffer = ctypes.create_string_buffer(size.value)
        if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, 0) != 0:
            return None
        data = buffer.raw[:size.value]
        count, = struct.unpack_from("i", data, 0)
        path_start = struct.calcsize("i")
        position = data.index(b"\0", path_start)
        while data[position] == 0:
            position += 1
        if count < 1 or (position - path_start) % 8:
            return None
        args = []
        for _ in range(count):
            end = data.index(b"\0", position)
            args.append(data[position:end].decode(errors="replace"))
            position = end + 1
    except (OSError, AttributeError, ValueError, IndexError, struct.error):
        return None
    return args


def process_info(pid):
    """{ppid, start, tty, name, args} of a running process, or None.

    Each of the args is one whole argument. When macOS does not give them, as
    for another user's process, they are the text of ps split at its spaces."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    proc = f"/proc/{pid}"
    if os.path.isdir("/proc/self"):
        try:
            with open(proc + "/stat") as handle:
                stat = handle.read()
            with open(proc + "/cmdline", "rb") as handle:
                # Each argument ends with a zero byte, so an empty one, as in --tools "", counts too.
                args = [part.decode(errors="replace") for part in handle.read().split(b"\0")[:-1]]
        except OSError:
            return None
        name = stat[stat.index("(") + 1:stat.rindex(")")]
        fields = stat[stat.rindex(")") + 2:].split()
        tty = int(fields[4])
        return {"ppid": int(fields[1]), "start": "ticks:" + fields[19], "name": name,
                "tty": f"{tty >> 8 & 0xfff}:{(tty & 0xff) | (tty >> 12 & 0xfff00)}" if tty else "",
                "args": args}
    start = (_darwin_start(pid) if os.uname().sysname == "Darwin" else "") or _ps("lstart", pid)
    if not start:
        return None
    ppid = _ps("ppid", pid)
    tty = _ps("tty", pid)
    return {"ppid": int(ppid) if ppid.isdigit() else 0, "start": start, "name": _ps("comm", pid),
            "tty": "" if tty in ("", "??", "?") else tty, "args": _darwin_args(pid) or _ps("args", pid).split(" ")}


def is_zombie(pid):
    """Whether pid has exited and only waits for its parent to reap it. On Linux a process whose main thread alone
    has ended also shows Z, so /proc must show one thread left too. A read that fails is never a zombie, so the
    process still counts as running."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.path.isdir("/proc/self"):
        try:
            with open(f"/proc/{pid}/stat") as handle:
                stat = handle.read()
            fields = stat[stat.rindex(")") + 2:].split()
            return fields[0] == "Z" and fields[17] == "1"
        except (OSError, ValueError, IndexError):
            return False
    process = _ps_run("stat", pid)
    return bool(process) and process.returncode == 0 and process.stdout.strip().startswith("Z")


def start_epoch(start):
    """A start from process_info in epoch seconds, or None if it is not one.

    A Linux start counts clock ticks since boot, so it is measured from now minus the uptime."""
    if not isinstance(start, str) or not start:
        return None
    kind, _, value = start.partition(":")
    try:
        if kind == "us":
            return float(value)
        if kind == "ticks":
            with open("/proc/uptime") as handle:
                uptime = float(handle.read().split()[0])
            return time.time() - uptime + int(value) / os.sysconf("SC_CLK_TCK")
        # the lstart of ps, which _ps reads in UTC
        return float(calendar.timegm(time.strptime(start, "%a %b %d %H:%M:%S %Y")))
    except (OSError, ValueError, IndexError):
        return None


def alive(pid, start):
    """Whether pid runs and started at start, so a reused pid is not alive."""
    try:
        os.kill(pid, 0)
    except (OSError, OverflowError, TypeError, ValueError):
        return False
    info = process_info(pid)
    return bool(info) and info["start"] == start


def chat_process():
    """(pid, info) of the chat's own process: the hook's parent, past any shell."""
    pid = os.getppid()
    for _ in range(4):
        info = process_info(pid)
        if info is None:
            return None, None
        name = os.path.basename(info["name"]).lstrip("-")
        if name in SHELLS and info["ppid"] > 1:
            pid = info["ppid"]
            continue
        return pid, info
    return None, None


def is_print_run(arguments):
    """Whether a process's arguments, program first, are those of a claude -p run, where nobody types or reads.

    Where the arguments come from ps as one text, a prompt with -p as a word of its own counts too."""
    program, *rest = arguments or [""]
    return os.path.basename(program) == "claude" and any(PRINT_FLAG.fullmatch(word) for word in rest)


def is_app_probe(cwd):
    """Whether the folder is one where an app starts claude only to read the usage, so hub leaves the chat out."""
    return isinstance(cwd, str) and any(folder + "/" in cwd + "/" for folder in APP_PROBE_FOLDERS)


def without_app_probes(rows):
    """The listing rows without the chats of is_app_probe."""
    return [row for row in rows if not (isinstance(row, dict) and is_app_probe(row.get("cwd")))]


def without_private_chats(rows):
    """The listing rows without the chats that are private now. hub shows, mails, keeps and closes none of them."""
    private = private_chats.running_ids() if isinstance(rows, list) else set()
    return [row for row in rows if not (isinstance(row, dict) and row.get("sessionId") in private)] if private \
        else rows


# records

def record_path(session):
    session = SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(FOLDER, session + ".json")) if session else None


def read_record(path):
    """The record at path, or None when it is missing or damaged, so the next note writes it again."""
    try:
        data = files.read_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def record(session):
    path = record_path(session)
    return read_record(path) if path else None


def records():
    folder = files.state_path(FOLDER)
    found = []
    try:
        names = sorted(os.listdir(folder))
    except FileNotFoundError:
        return found
    for name in names:
        if name.endswith(".json") and name != os.path.basename(LISTING):
            data = read_record(os.path.join(folder, name))
            if data and data.get("session"):
                found.append(data)
    return found


def note(event, hook_input):
    """Keep this chat's record. Returns the record, or None inside a subagent, without a session or in an app's
    own probe (is_app_probe)."""
    session = hook_input.get("session_id")
    path = record_path(session)
    if path is None or hook_input.get("agent_id"):
        return None
    if event == "SessionEnd":
        close_window(path)
        return None
    if is_app_probe(hook_input.get("cwd")):
        return None
    data = read_record(path)
    if event == "SessionStart" or data is None or (event == "UserPromptSubmit" and own_window(data) is None):
        this_window()  # a window that adds itself looks at its own process before the lock
    with files.locked(WINDOWS_LOCK):
        return write_record(path, session, event, hook_input, read_record(path))


def write_record(path, session, event, hook_input, data):
    """Write the record at path for one hook event, with this hook's window added when it is not listed yet."""
    if event == "SessionStart" or data is None:
        window = this_window()
        others = [entry for entry in windows_of(data) if not same_window(entry, window) and is_alive(entry)]
        data = dict(data or {}, session=session, pid=window["pid"], start=window["start"], tty=window["tty"],
                    args=window["args"], started=(data or {}).get("started") or time.time())
        data["address"] = window["address"] or data.get("address")
        data["windows"] = others + ([window] if window["pid"] else [])
    elif event == "UserPromptSubmit" and own_window(data) is None:
        window = this_window()  # a second window of the chat that this hub did not see start
        if window["pid"]:
            data["windows"] = windows_of(data) + [window]
    title = hook_input.get("session_title")
    if isinstance(title, str) and title.strip():
        data["title"] = title.strip()
    data["cwd"] = hook_input.get("cwd") or data.get("cwd")
    files.write_json(path, data)
    return data


def close_window(path):
    """Drop this hook's window from the record at path, and remove the record unless another listed window runs.
    When the process of the window that closes can not be found, the record goes, as it did before hub kept
    windows."""
    this_window()  # its own process, looked at before the lock
    with files.locked(WINDOWS_LOCK):
        drop_window(path, read_record(path))


def drop_window(path, data):
    """close_window for the record data read from path, under the lock."""
    window = (own_window(data) or this_window()) if data else None
    others = [entry for entry in windows_of(data) if not same_window(entry, window) and is_alive(entry)] \
        if window and window.get("pid") else []
    if not others:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    data["windows"] = others
    if not any(same_window(entry, data) for entry in others):
        data.update({field: others[-1].get(field) for field in WINDOW_FIELDS})
    files.write_json(path, data)


WINDOW_FIELDS = ("pid", "start", "tty", "args", "address")


def this_window():
    """This hook's window: {pid, start, tty, args, address} of the chat's own process. pid is None when that
    process can not be found. It looks once per hook process."""
    return dict(window_of_process(os.getpid()))


@functools.cache
def window_of_process(hook_pid):
    """this_window for the hook process hook_pid, so a forked child looks again."""
    pid, info = chat_process()
    info = info or {}
    return {"pid": pid, "start": info.get("start"), "tty": info.get("tty", ""), "args": info.get("args", []),
            "address": os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET") or None}


def windows_of(data):
    """The windows a record lists. A record from before hub kept windows lists its own process."""
    if not data:
        return []
    windows = data.get("windows")
    if isinstance(windows, list):
        return [entry for entry in windows if isinstance(entry, dict) and entry.get("pid")]
    return [{field: data.get(field) for field in WINDOW_FIELDS}] if data.get("pid") else []


def same_window(first, second):
    """Whether two entries name one window: the same inbox address, or the same pid and start."""
    if first.get("address") and first.get("address") == second.get("address"):
        return True
    return bool(first.get("pid")) and (first.get("pid"), first.get("start")) == (second.get("pid"),
                                                                                 second.get("start"))


def own_window(data):
    """The entry of the record's windows that is this hook's own window, or None. The inbox address answers
    first, and only without a match is the chat's process looked up."""
    windows = windows_of(data)
    address = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET")
    for entry in windows:
        if address and entry.get("address") == address:
            return entry
    if not windows:
        return None
    window = this_window()
    if not window["pid"]:
        return None
    return next((entry for entry in windows if (entry.get("pid"), entry.get("start")) == (window["pid"],
                                                                                            window["start"])), None)


def window_id(entry):
    """One text that names a window, for the tasks it opens: its pid and start."""
    return f"{entry['pid']}@{entry['start']}" if entry and entry.get("pid") else None


def own_window_id(session):
    """The id of this hook's window of the chat, or None when its process can not be found."""
    return window_id(own_window(record(session)) or this_window())


def other_live_windows(session):
    """The ids of the chat's other listed windows that still run. Empty when the chat has no record or this hook's
    own process can not be found, so a caller then treats the chat as one window."""
    data = record(session)
    window = (own_window(data) or this_window()) if data else None
    if not window or not window.get("pid"):
        return set()
    return {window_id(entry) for entry in windows_of(data) if not same_window(entry, window) and is_alive(entry)}


def update(session, **values):
    """Set values in a chat's own record, when it has one. It holds WINDOWS_LOCK, so it never writes back a window
    that closed in the meantime, or a record that was removed."""
    path = record_path(session)
    if path is None:
        return None
    with files.locked(WINDOWS_LOCK):
        data = read_record(path)
        if data is None:
            return None
        data.update(values)
        files.write_json(path, data)
        return data


def is_alive(data):
    return bool(data) and alive(data.get("pid"), data.get("start"))


def live_coordinators():
    """The records of the running chats marked as the coordinator, in record order."""
    return [data for data in records() if data.get("coordinator") and is_alive(data)]


# the listing

def doctor_line(text):
    files.append_text(files.state_path(DOCTOR_LOG), f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {text}\n")


def run_listing():
    """Run `claude agents --json` once, uncached. Returns (rows, None), or (None, why it failed). Every list of
    chats in hub starts here or in note, and both leave out the chats an app starts to read the usage."""
    program = shutil.which("claude")
    if program is None:
        return None, "claude is not on PATH"
    try:
        process = subprocess.run([program, "agents", "--json"], capture_output=True, text=True,
                                 timeout=LISTING_TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, f"it took longer than {LISTING_TIMEOUT} s"
    except OSError as error:
        return None, f"it could not run ({type(error).__name__})"
    if process.returncode != 0:
        return None, f"it exited with {process.returncode}"
    try:
        rows = json.loads(process.stdout)
    except ValueError as error:
        return None, f"it could not run ({type(error).__name__})"
    if not isinstance(rows, list):
        return None, "it printed no list"
    return without_app_probes(rows), None


def listing(max_age=LISTING_SECONDS):
    """The rows of `claude agents --json`, or None when the call failed. A private chat has no row here, and
    run_listing still shows it.

    A cached listing answers while it is younger than max_age seconds, so
    max_age=0 always asks again, as a restart does before each stop. A
    listing from the future, after the clock moved back, has no known age.
    """
    path = files.state_path(LISTING)
    try:
        cached = files.read_json(path)
    except ValueError:  # an empty or cut-off file is no cache, and the new listing replaces it
        cached = None
    if isinstance(cached, dict) and isinstance(cached.get("time"), (int, float)) \
            and 0 <= time.time() - cached["time"] < max_age:
        return without_private_chats(cached.get("rows"))
    rows, problem = run_listing()
    if problem:
        doctor_line(f"sessions: the chat listing (claude agents --json) failed, {problem}, so hub went on "
                    f"without it.")
    rows = without_private_chats(rows)
    files.write_json(path, {"time": time.time(), "rows": rows})
    return rows


def in_terminal(row):
    return isinstance(row, dict) and row.get("kind") != "background"


def one_row_per_chat(rows):
    """One row per chat from the listing.

    A background chat resumed in a terminal is listed twice, as a background
    row and as its terminal row. The terminal row is the chat, so a background
    row is left out whenever its session also has a terminal row. That way no
    stop by the background id reaches the chat in the terminal. Every terminal
    row stays, so one session open in two terminals counts as two chats."""
    session_rows = [row for row in rows if isinstance(row, dict) and row.get("sessionId")]
    sessions_in_terminal = {row["sessionId"] for row in session_rows if in_terminal(row)}
    return [row for row in session_rows if in_terminal(row) or row["sessionId"] not in sessions_in_terminal]


def row_for(rows, session, prefer=None):
    """The first row of this session, or None.

    One session can show twice, as a background row and as the same chat
    resumed in a terminal. With prefer, the first of its rows that prefer
    accepts comes before the others."""
    own_rows = [row for row in rows or [] if isinstance(row, dict) and row.get("sessionId") == session]
    preferred_rows = [row for row in own_rows if prefer(row)] if prefer else []
    return next(iter(preferred_rows + own_rows), None)


def copy_row(rows, copy):
    """The running row of the copy Claude Code started, by the short id it printed for it, or None."""
    return next((row for row in rows or [] if isinstance(row, dict) and row.get("pid") and (
        row.get("id") == copy or str(row.get("sessionId")).startswith(copy))), None)


def name_of(hook_input, use_listing=True):
    """This chat's name: its title from hook input or its record, else its row in the listing.

    With use_listing=False the listing is left out, so a chat with no title has no name."""
    title = hook_input.get("session_title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    session = hook_input.get("session_id")
    data = record(session)
    if data and data.get("title"):
        return data["title"]
    if not use_listing:
        return None
    row = row_for(listing(), session)
    return row.get("name") if row else None


def normalized(name):
    """Claude Code's own name match: NFKC, no control or format characters, trimmed, lower case, spaces as hyphens."""
    name = unicodedata.normalize("NFKC", name)
    name = "".join(character for character in name
                   if character.isspace() or unicodedata.category(character) not in ("Cc", "Cf", "Cs"))
    return re.sub(r"\s+", "-", name.strip().lower())


def same_name(first, second):
    return isinstance(first, str) and isinstance(second, str) and bool(first.strip()) and \
        normalized(first) == normalized(second)


def pid_runs(pid):
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError, TypeError, ValueError):
        return False
    return True


def live_chats(name, rows, exclude=None):
    """Every live interactive chat named name, as {session, pid, name, address}.

    A row counts while it has a pid. When hub holds a record of the chat, its
    pid must be alive with the recorded start time; without one, the row's
    pid must still run. The address is "uds:<socket>" when the record names a
    socket that exists, else None.
    """
    named = (row for row in rows or [] if isinstance(row, dict) and row.get("kind", "interactive") == "interactive"
             and row.get("sessionId") != exclude and same_name(row.get("name"), name))
    return [chat for chat in map(live_chat, named) if chat]


def live_rows_of(session, rows):
    """Every live row of this session, background rows too, as live_chats gives them, whatever the row's name."""
    own_rows = (row for row in rows or [] if isinstance(row, dict) and row.get("sessionId") == session)
    return [chat for chat in map(live_chat, own_rows) if chat]


def live_chat(row):
    """The row as {session, pid, name, address} while its process runs, else None. live_chats says how."""
    session = row.get("sessionId")
    if not row.get("pid"):
        return None
    data = record(session)
    if (data is not None and not is_alive(data)) or (data is None and not pid_runs(row.get("pid"))):
        return None
    address = data.get("address") if data else None
    return {"session": session, "pid": row.get("pid"), "name": row.get("name"),
            "address": "uds:" + address if isinstance(address, str) and os.path.exists(address) else None}


def find_live(name, rows, exclude=None):
    """The first live chat named name, with its address, or None.

    The address is the recorded inbox when its socket exists, else the name
    itself, which reaches one chat of that name.
    """
    for chat in live_chats(name, rows, exclude):
        return dict(chat, address=chat["address"] or chat["name"])
    return None


def chat_at(address):
    """The title of the chat whose record holds this inbox address, or None."""
    for data in records():
        if data.get("address") and "uds:" + data["address"] == address:
            return data.get("title")
    return None


def resume_command(row, prompt=None):
    """The shell line that brings a chat back in its own mode and under its own name.

    The prompt comes after --, because a flag such as --mcp-config takes every word up to the next flag, so a
    prompt right after it would be read as one more file."""
    if row["kind"] == "background":
        words = ["claude", "--bg", "--resume", row["session"], *row["flags"]]
    else:
        words = ["claude", "--resume", row["session"], "-n", row["name"], *row["flags"]]
    line = " ".join(shlex.quote(word) for word in words + (["--", prompt] if prompt else []))
    return f"cd {shlex.quote(row['cwd'])} && {line}"

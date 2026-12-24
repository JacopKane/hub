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
its arguments. SessionEnd removes it, unless it names another window of the
same chat that still runs. alive(pid, start) is the one liveness
test, so a reused pid never counts as alive.

A listing that is slow or fails returns None and writes one line to the
doctor log, and callers then go on without it.
"""
import calendar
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
        if names_other_window(read_record(path)):
            return None
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return None
    if is_app_probe(hook_input.get("cwd")):
        return None
    data = read_record(path)
    if event == "SessionStart" or data is None:
        pid, info = chat_process()
        data = dict(data or {}, session=session, pid=pid, start=(info or {}).get("start"),
                    tty=(info or {}).get("tty", ""), args=(info or {}).get("args", []),
                    started=(data or {}).get("started") or time.time())
        address = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET")
        data["address"] = address or data.get("address")
    title = hook_input.get("session_title")
    if isinstance(title, str) and title.strip():
        data["title"] = title.strip()
    data["cwd"] = hook_input.get("cwd") or data.get("cwd")
    files.write_json(path, data)
    return data


def names_other_window(data):
    """Whether the record belongs to another window that still runs. That happens when one session is open in two
    terminals and the window this hook runs for closes."""
    return is_alive(data) and chat_process()[0] not in (None, data["pid"])


def update(session, **values):
    """Set values in a chat's own record, when it has one."""
    path = record_path(session)
    data = read_record(path) if path else None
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

"""Where hub keeps its files, and how it writes them.

Every write is atomic, a temp file and then a rename. A write to a link goes
to the link's target, so the link stays. Settings writes take one lock file.
"""
import contextlib
import fcntl
import json
import os
import tempfile
import time
import unicodedata

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PARTS_DIR = os.path.join(PLUGIN_ROOT, "parts")
# hub's internal step, which the switch skill runs. It sits outside bin/, so no PATH holds it.
STEP = os.path.join(PLUGIN_ROOT, "lib", "hub_switch.py")
# The settings folder's name, under ~/.config. It sits in its own file, which pre_check.sh reads too.
CONFIG_NAME_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config_name")
with open(CONFIG_NAME_FILE, encoding="utf-8") as _name_file:
    CONFIG_NAME = _name_file.read().strip()
# The folder name the settings had before they moved to config_dir().
OLD_CONFIG_NAME = "hubctl"
# The state folder's name, under ~/.local/state, and the name it had before it moved to state_dir().
STATE_NAME = CONFIG_NAME
OLD_STATE_NAME = "hubctl"
# Flags hub no longer has, which a settings file may still name: the terminal link, which put an older
# hub's command on the PATH, the queue's flush job, the band's line time in hours, which is in minutes
# now, the band's state line, which only counted the parts on, the Cursor link, since hub no longer
# serves Cursor, four flags no code ever read (three tuner switches and the band's setup line), the
# permission relay's guard, which refused calls that named the relay's folder, the coordinator's work
# guard, which only refused calls, the tier guard, the choice between two looks of the roadmap, and the
# hours after which a pile of questions came up.
# Loading the settings leaves them out, and the next write drops them.
DROPPED_FLAGS = ("core.terminal_link", "queue.flush_job", "queue.flush_job.every_seconds",
                 "status_band.notices.keep_hours", "status_band.state",
                 "cursor_link", "cursor_link.plugin", "cursor_link.text_slots", "cursor_link.agent_copies",
                 "cursor_link.agent_copies.effort_map", "cursor_link.style_as_rule",
                 "cursor_link.tuner_chat_line", "tuner.tune.soften_gates", "tuner.tune.profile_facts",
                 "tuner.tune.unused_days", "status_band.setup_ready", "permission_relay.guard",
                 "coordinator.work_guard", "coordinator.work_guard.allowed", "tier_rule.guard",
                 "tier_rule.guard.allowed", "chat_board.tasks.auto_close", "chat_board.instructions.auto_close_rule",
                 "tuner.tune.offers", "coordinator.roadmap.look", "coordinator.task_sweep.waiting_hours")
# Parts hub removed. A settings file may still name any flag under them, so those go the same way.
DROPPED_PARTS = ("link_check", "pr_test_gate", "public_text_gate", "review_loop", "self_protection",
                 "sentry_write_gate", "slack_write_gate", "question_check", "queue", "handback_cap", "chrome_lock",
                 "live_notes")
# Flags that moved to a new id. Loading the settings gives the value to the new id, unless the settings
# already set it, before the old id is dropped. An off of a removed part counts for its moved flags.
# The work guard's paths now belong to the delegate nudge, and the rule broadcast of the removed live notes
# part is the coordinator's now.
MOVED_FLAGS = {"coordinator.work_guard.allowed": "coordinator.delegate_nudge.allowed",
               "live_notes.broadcast": "coordinator.broadcast"}


def is_dropped_flag(name):
    """Whether hub no longer has the flag, either on its own or with the part it belonged to."""
    return name in DROPPED_FLAGS or str(name).split(".", 1)[0] in DROPPED_PARTS


def without_dropped_flags(flags):
    """The flags without the ones hub no longer has, with each moved value under its new id."""
    if not isinstance(flags, dict) or not any(is_dropped_flag(name) for name in flags):
        return flags
    kept = {name: entry for name, entry in flags.items() if not is_dropped_flag(name)}
    for old, new in MOVED_FLAGS.items():
        old_part = old.split(".", 1)[0]
        part_entry = flags.get(old_part) if old_part in DROPPED_PARTS else None
        if new in kept:
            continue
        if isinstance(part_entry, dict) and part_entry.get("value") == "off":
            kept[new] = part_entry  # nothing in the part ran, so the flag that moved out of it stays off
        elif old in flags:
            kept[new] = flags[old]
    return kept


BROKEN_MARK = ".broken-"  # a damaged file that was set aside has this and the time behind its name


def home():
    return os.path.expanduser("~")


def in_tool_call():
    """Whether this process is a command the model runs in a tool call.

    Claude Code starts a tool's command with AI_AGENT ending in "_agent" and a
    hook with AI_AGENT ending in "_harness".
    The markers are a hint for hub's checks, not a security boundary.
    """
    return os.environ.get("AI_AGENT", "").endswith("_agent")


def config_base():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config")


def config_dir():
    folder = os.path.join(config_base(), CONFIG_NAME)
    move_old_config(old_config_dir(), folder)
    return folder


def old_config_dir():
    """The settings folder's old name."""
    return os.path.join(config_base(), OLD_CONFIG_NAME)


def move_old_config(old, new):
    """Move the settings folder from its old name on first use, with every choice in it.

    A dropped flag is taken out. When both folders exist, the new one wins
    and the old one stays as it is.
    """
    if os.path.lexists(new) or not os.path.isdir(old) or os.path.islink(old):
        return
    try:
        os.rename(old, new)
    except OSError:
        return
    path = os.path.join(new, "hub.json")
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return  # hub reports a file it can not read when it loads the settings
    flags = data.get("flags") if isinstance(data, dict) else None
    if not isinstance(flags, dict) or not any(is_dropped_flag(name) for name in flags):
        return
    data["flags"] = without_dropped_flags(flags)
    write_json(path, data)


def step_command():
    """The shell words that run the internal step, for a text the model reads."""
    import shlex
    return f"python3 -I {shlex.quote(STEP)}"


# A text the model reads writes {{step}} where it runs the step, since its path differs on each machine.
DOUBLE_QUOTES = str.maketrans(dict.fromkeys("\"“”„‟″＂", "'"))
STEP_PLACEHOLDER = "{{step}}"


def fill_step(text):
    return text.replace(STEP_PLACEHOLDER, step_command())


def state_base():
    return os.environ.get("XDG_STATE_HOME") or os.path.join(home(), ".local", "state")


def state_dir():
    folder = os.path.join(state_base(), STATE_NAME)
    move_old_state(old_state_dir(), folder)
    return folder


def old_state_dir():
    """The state folder's old name."""
    return os.path.join(state_base(), OLD_STATE_NAME)


def move_old_state(old, new):
    """Move the state folder from its old name on first use, with every record, the history and the held files.

    The links still point into the old folder until the next apply, which sees
    their recorded root and points them at the new one (see apply.is_fresh).
    After the rename the old name becomes a link to the new folder, so a chat
    that still runs an earlier hub writes into the same folder and does not
    start a second one. That link is never moved again, and uninstall removes it.
    When both folders exist, the new one wins and the old one stays as it is.
    Hooks start together, so a rename or a link another process made first is no error.
    """
    if os.path.lexists(new) or not os.path.isdir(old) or os.path.islink(old):
        return
    try:
        os.rename(old, new)
    except OSError:
        return
    try:
        # A relative link, so it still holds when the whole state base moves.
        os.symlink(os.path.basename(new), old)
    except OSError:
        return  # an earlier hub made a new folder there first; that is the both-folders case


def is_old_state_link(old, new):
    """Whether the old state name is the link move_old_state left, pointing at the new folder."""
    return os.path.islink(old) and os.path.realpath(old) == os.path.realpath(new)


def moved_state_path(path):
    """A path an earlier hub recorded inside the old state folder, as it is after the move.

    A path that is still there, or that is not inside the old folder, stays as it is.
    """
    old = old_state_dir()
    if os.path.lexists(path) or not path.startswith(old + os.sep):
        return path
    return os.path.join(state_dir(), os.path.relpath(path, old))


def state_path(name):
    return os.path.join(state_dir(), name)


def user_settings_path():
    return os.path.join(config_dir(), "hub.json")


def profile_path():
    return os.path.join(config_dir(), "profile.json")


def read_json(path, missing=None):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return missing


def read_object(path):
    """The JSON object in a file, or {} when it is missing or empty. Raises ValueError when it holds anything else."""
    text = read_text(path)
    if not (text or "").strip():
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("it holds JSON, but not an object in curly braces")
    return data


def is_damaged(path, fits):
    """Whether the file holds no JSON, or JSON that does not fit. False when it is missing, empty or hub may not read it."""
    try:
        text = read_text(path)
        return bool((text or "").strip()) and not fits(json.loads(text))
    except ValueError:
        return True
    except OSError:
        return False


def set_aside_copies(path):
    """The copies set_aside_damaged kept of the file, oldest first."""
    folder, start = os.path.dirname(path), os.path.basename(path) + BROKEN_MARK
    try:
        names = [name for name in os.listdir(folder) if name.startswith(start) and name[len(start):].isdecimal()]
    except OSError:
        return []
    return [os.path.join(folder, name) for name in sorted(names, key=lambda name: int(name[len(start):]))]


def set_aside_damaged(path, fits, now=None):
    """Give a damaged file another name, since the next write would replace it. Returns that name, or None."""
    if not is_damaged(path, fits):
        return None
    moment = int(time.time() if now is None else now)
    while os.path.lexists(f"{path}{BROKEN_MARK}{moment}"):
        moment += 1  # two in one second, so the earlier copy stays
    aside = f"{path}{BROKEN_MARK}{moment}"
    os.replace(path, aside)
    return aside


# hub's own state files that the next apply can build again, with what each must hold.
STATE_SHAPES = {"resolved.json": {"tools": dict}, "seen.json": {"parts": list, "nodes": list},
                "offers.json": {"offers": list}, "update-summary.json": {"changes": list},
                "switch-offers.json": {"offers": list}, "clashes.json": {"clashes": list},
                "agents-folder-made.json": {}, "cost.json": {}}


def read_state(name, missing=None):
    """One of the state files in STATE_SHAPES. A damaged one counts as missing, so it never stops hub.

    It is set aside at once, because the next write would replace it.
    """
    path, shape = state_path(name), STATE_SHAPES[name]

    def fits(data):
        return isinstance(data, dict) and all(isinstance(data.get(key), kind) for key, kind in shape.items())

    try:
        data = read_json(path, missing)
        if data is missing or fits(data):
            return data
    except ValueError:
        pass
    with contextlib.suppress(FileNotFoundError):  # another hook that started with this one set it aside first
        set_aside_damaged(path, fits)
    return missing


def one_line(text):
    """Text as one printable line, for a notice or a strip line a file may have forged.

    Line breaks, tabs and other spaces become one space each. Control and
    format characters, such as escape codes and direction marks, are dropped.
    """
    kept = (" " if char.isspace() else char for char in str(text)
            if char.isspace() or not unicodedata.category(char).startswith("C"))
    return " ".join("".join(kept).split())


def in_quotes(text):
    """Text from a chat with single quotes only, so it can not end hub's double quotes and go on as hub's own words."""
    return text.translate(DOUBLE_QUOTES)


def read_text(path):
    """A file's text, or None when it is missing."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def write_text(path, text):
    target = os.path.realpath(path) if os.path.islink(path) else path
    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(prefix=".hub-", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        if os.path.exists(target):
            os.chmod(temp, os.stat(target).st_mode & 0o777)
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def append_text(path, text):
    """Add text at the end of the file. A last line that was cut off, as by a full disk, stays on its own."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+b") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        if handle.seek(0, os.SEEK_END):
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                text = "\n" + text
        # half an emoji is written as its code, since UTF-8 has no form for it
        handle.write(text.encode("utf-8", "backslashreplace"))


def append_line(path, data):
    append_text(path, json.dumps(data, sort_keys=True, ensure_ascii=False) + "\n")


def read_lines(path, skip_damaged=False):
    """The JSON value of each line. A line that is no JSON raises ValueError, or is left out with skip_damaged."""
    found = []
    try:
        with open(path, encoding="utf-8", errors="replace" if skip_damaged else "strict") as handle:
            for line in handle:
                if line.strip():
                    try:
                        found.append(json.loads(line))
                    except ValueError:
                        if not skip_damaged:
                            raise
    except FileNotFoundError:
        pass
    return found


LOCK_TRY_GAP = 0.05  # seconds between tries while a lock with a wait is held


def take_lock(handle, wait):
    """Take the lock, waiting for it when wait is None, else for at most wait seconds, then raise TimeoutError."""
    if wait is None:
        fcntl.flock(handle, fcntl.LOCK_EX)
        return
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{handle.name} stayed locked for {wait} s") from None
            time.sleep(LOCK_TRY_GAP)


@contextlib.contextmanager
def locked(name="settings.lock", wait=None):
    """Hold one lock file in the state folder for the length of the block.

    With wait, a lock another process holds longer than wait seconds raises TimeoutError. The block gets the open
    lock file, so it can keep a note in it for the next holder (cut_calls).
    """
    path = state_path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+", encoding="utf-8") as handle:
        take_lock(handle, wait)
        try:
            yield handle
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def stamp(path):
    """A file's change stamp, or None when it is missing or its folder cannot be read.

    The mode is part of it, so a file the user makes unreadable, or readable again, changes the stamp.
    """
    try:
        info = os.stat(path)
    except OSError:
        return None
    return [info.st_mtime_ns, info.st_size, info.st_mode]

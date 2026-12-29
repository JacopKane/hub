"""A hook call that was stopped before it finished, as at Claude Code's time limit, leaves one line in errors.log.

While the dispatcher runs the parts of a tool call under the call's lock (dispatch.answer_for), the lock file holds
the time, the event and the part that runs now, and the run empties it when it ends. Claude Code stops a hook that
runs past its time limit, and a run can also end in an interrupt or a kill, so a run that was stopped leaves its
part in the lock. The next process that holds that lock, a second copy of hub's hook for the same call or the
doctor, writes the line and empties the lock. The doctor then counts the stopped call under that part. It is a
record only, and it changes no answer.
"""
import json
import os

from . import files, resolve

CUT = "stopped before it finished"


def note_of(time_stamp, event, part):
    """What the lock holds while the part runs."""
    return json.dumps({"at": time_stamp, "event": event, "part": part})


def cut_line(text):
    """The errors.log line of a run whose note was left in its lock, or None when the lock holds no such note."""
    try:
        left = json.loads(text)
    except ValueError:
        return None
    words = [left.get(field) for field in ("at", "part", "event")] if isinstance(left, dict) else [None]
    if not all(isinstance(word, str) and word and not any(space.isspace() for space in word) for word in words):
        return None
    at, part, event = words
    return f"{at} dispatch {part} {event}: {CUT}\n"


def write(lock, text):
    """Replace what the held lock file holds. A note that can not be written, as on a full disk, costs no answer."""
    try:
        lock.seek(0)
        lock.truncate()
        lock.write(text)
        lock.flush()
    except OSError:
        pass


def running(lock, event, part):
    """Note in the held lock that this part runs now."""
    write(lock, note_of(resolve.now(), event, part))


def ended(lock):
    write(lock, "")


def report(lock):
    """In the held lock: write the line of an earlier run that was stopped, and empty the lock. A lock or log that
    can not be read or written costs no answer."""
    try:
        lock.seek(0)
        line = cut_line(lock.read())
        if line:
            files.append_text(files.state_path("errors.log"), line)
            ended(lock)
    except (OSError, ValueError):  # ValueError: a lock that is not UTF-8
        pass


def keeps_note(entry):
    """Whether the folder entry is a call lock with something in it. A lock that went meanwhile keeps none."""
    try:
        return entry.name.endswith(".lock") and entry.stat().st_size > 0
    except OSError:
        return False


def report_all(folder):
    """Report each call lock in the folder that keeps a note and that no run holds now."""
    try:
        paths = [entry.path for entry in os.scandir(folder) if keeps_note(entry)]
    except OSError:  # no calls yet
        return
    for path in paths:
        try:
            with open(path, "a+", encoding="utf-8") as lock:
                files.take_lock(lock, 0)
                report(lock)
        except (OSError, TimeoutError):  # a run holds it now, or the lock went
            continue

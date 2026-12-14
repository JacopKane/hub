"""The change log every door writes and undo reads.

Each line of ~/.local/state/claude-hub/history.jsonl holds an id, the UTC time,
the flag, the scope, the repo for the project and local scopes, the old and
the new value, who set it, the door and a reason. The reason stays empty
until the tuner fills it in, or the user switches a flag off because of a bug.
Such a line also holds the hub version with the bug (bug_reminder.py). A change
that is not a flag value, such as taking an offer to switch, has an action
instead of a flag. Undo writes to the recorded repo, wherever it is run from.
"""
import os

from . import files

NAME = "history.jsonl"
# The door a change came through when the step ran it, in a terminal or a tool call. Lines an earlier hub
# wrote hold that hub's old name there instead, or "mod" for a change made in /hub, and nothing reads the
# label back.
STEP_DOOR = "step"


def path():
    return files.state_path(NAME)


def add(flag, scope, old, new, by, door, reason="", undoes=None, repo=None, bug_version=None):
    line = {"id": os.urandom(6).hex(), "time": files_time(), "flag": flag, "scope": scope,
            "old": old, "new": new, "by": by, "door": door, "reason": reason}
    if repo:
        line["repo"] = repo
    if bug_version:
        line["bug_version"] = bug_version
    if undoes:
        line["undoes"] = undoes
    files.append_line(path(), line)
    return line


def add_action(action, door, undoes=None, **fields):
    """A line for a change that is not a flag value, such as taking an offer."""
    line = {"id": os.urandom(6).hex(), "time": files_time(), "action": action, "door": door, **fields}
    if undoes:
        line["undoes"] = undoes
    files.append_line(path(), line)
    return line


def files_time():
    from .resolve import now
    return now()


def lines():
    """Every change in the log, oldest first. A cut-off or damaged line is left out, so it stops no apply or undo."""
    return [line for line in files.read_lines(path(), skip_damaged=True) if isinstance(line, dict)]


def last_undoable():
    """The newest change that is not an undo and has not been undone."""
    every = lines()
    undone = {line["undoes"] for line in every if isinstance(line.get("undoes"), str)}
    for line in reversed(every):
        if "undoes" not in line and line["id"] not in undone:
            return line
    return None


RECENT = 20


def recent(every, count=RECENT):
    """The newest changes first, at most count, each marked undone or not. An undo is not listed, since it can not be undone."""
    undone = {line["undoes"] for line in every if isinstance(line.get("undoes"), str)}
    changes = [line for line in every if "undoes" not in line]
    return [{**line, "undone": line["id"] in undone} for line in reversed(changes)][:count]


def value_text(value):
    from .screen import said
    return "unset" if value is None else said(value)


def row_text(line):
    """One change as the history step prints it: id, time, what changed, who, and whether it is undone."""
    from .screen import change_text
    what = (f"{line['flag']} {value_text(line['old'])} -> {value_text(line['new'])}  by {line['by']}"
            if "flag" in line else change_text(line))
    because = f"  because \"{files.one_line(line['reason'])}\"" if line.get("bug_version") else ""
    return f"{line['id']}  {line['time']}  {what}{because}" + ("  (undone)" if line["undone"] else "")


def undoable(line_id):
    """The change with this id, when it can still be undone. Raises ValueError with the reason."""
    from .changes import ChangeError
    every = lines()
    found = [line for line in every if line["id"] == line_id]
    if not found:
        raise ChangeError(f"no change has the id {line_id!r}")
    if "undoes" in found[0]:
        raise ChangeError(f"{line_id} is an undo itself, so it can not be undone")
    if any(line.get("undoes") == line_id for line in every):
        raise ChangeError(f"{line_id} is undone already")
    return found[0]

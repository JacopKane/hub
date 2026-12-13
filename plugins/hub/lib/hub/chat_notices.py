"""Notices kept for one chat until it next starts or takes a turn.

A part leaves text here when it must tell a chat something while that chat
is down, or while a post to it can not be trusted. The dispatcher adds it as
context at the chat's next SessionStart or UserPromptSubmit, once. It does
this whichever parts run then, so a notice from a part that was turned off
still arrives. The files are <state>/chat_notices/<session id>.jsonl.

A notice left with a mark may also go out when the chat's reply ends: the
dispatcher takes the marked ones at Stop (take_marked) and leaves the rest.
Reminders of what is off because of a bug become one when the chat takes them,
with what is still off then (bug_reminder.py).
"""
import json
import os
import re
import time

from . import files

FOLDER = "chat_notices"
EVENTS = ("SessionStart", "UserPromptSubmit")
AT_STOP = "at_stop"  # the mark of a notice that may also go out when the chat's reply ends
BUG_REMINDER = "bug_reminder"
SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")


def path_for(session):
    session = SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(FOLDER, session + ".jsonl")) if session else None


def leave(session, text, mark=None):
    """Keep text for the chat, with an optional mark. Returns whether it was kept."""
    path = path_for(session)
    if path is None or not text:
        return False
    entry = dict({"at": time.time(), "text": text}, **({"mark": mark} if mark else {}))
    append(path, [json.dumps(entry) + "\n"])
    return True


def append(path, lines):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(descriptor, "".join(lines).encode())
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def take_entries(session):
    """[(entry, its line)] of every notice kept for the chat, oldest first, taken from the file at once."""
    path = path_for(session)
    if path is None:
        return []
    taken = f"{path}.{os.getpid()}.taken"
    try:
        os.rename(path, taken)  # one hook takes them, even when two run at once
    except OSError:
        return []
    found = []
    try:
        with open(taken, encoding="utf-8") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("text"), str) and entry["text"]:
                    found.append((entry, line if line.endswith("\n") else line + "\n"))
    finally:
        os.unlink(taken)
    return found


def joined(entries):
    return "\n\n".join(entry["text"] for entry, _ in entries)


def take(session):
    """Every notice kept for the chat, oldest first, joined; and none of them is handed over twice."""
    entries = take_entries(session)
    reminders = [entry["text"] for entry, _ in entries if entry.get("mark") == BUG_REMINDER]
    if not reminders:
        return joined(entries)
    from . import bug_reminder
    try:
        reminder = bug_reminder.line_at_delivery()
    except Exception:  # noqa: BLE001  the entries are taken already, so an older line is better than none
        reminder = reminders[-1]
    others = joined([(entry, line) for entry, line in entries if entry.get("mark") != BUG_REMINDER])
    return "\n\n".join(text for text in (others, reminder) if text)


def take_marked(session, mark):
    """The chat's notices that carry mark, joined. The others are kept for its next start or prompt."""
    entries = take_entries(session)
    rest = [line for entry, line in entries if entry.get("mark") != mark]
    if rest:
        append(path_for(session), rest)
    return joined([(entry, line) for entry, line in entries if entry.get("mark") == mark])

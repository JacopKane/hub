"""hub's record of a private chat, and the questions the other modules ask of it.

A chat is private while its record, <state>/private_chats/<session id>.json, has the state "running". The record
holds {id, state, claude_dir, pid, start}, which are the chat's id, its state, the Claude folder it writes to, and
the pid and start time of its process, as sessions.process_info gives them. Only the record decides. A chat with
no record, or with a record in any other state, is a normal chat and hub stores it as always.

The functions in the middle are pure and take plain values. Only read, read_all and the three at the end touch files.
"""
import os
import re
import sys
import traceback

from . import files

FOLDER = "private_chats"
STARTING, RUNNING, DELETED = "starting", "running", "deleted"
# A session id names one file in the folder, so it may hold only these characters.
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")


def is_safe_id(session):
    return isinstance(session, str) and SAFE_ID.fullmatch(session) is not None


def record_path(session):
    """The path of the chat's record, or None when the id could not name a file in the folder."""
    return files.state_path(os.path.join(FOLDER, session + ".json")) if is_safe_id(session) else None


def is_running(record, session):
    """Whether a record marks this chat private now."""
    return isinstance(record, dict) and record.get("id") == session and record.get("state") == RUNNING


def names_process(record, pid, start):
    """Whether a running record names this process, by its pid and its start time."""
    return isinstance(record, dict) and record.get("state") == RUNNING and record.get("pid") == pid \
        and record.get("start") == start


def id_naming_process(records, pid, start):
    """The id of the one running record that names this process, or None."""
    return next((record["id"] for record in records if names_process(record, pid, start)), None)


def error_entry(head, private):
    """The errors.log entry of the error being handled, under its head of time and step. In a private chat only
    its type, on the head's line where the doctor reads it, since the trace can hold the chat's words. The
    dispatcher uses it, and so does a part that runs in a private chat and logs its own error."""
    if private:
        return f"{head} {getattr(sys.exc_info()[0], '__name__', '')}\n"
    return f"{head}\n{traceback.format_exc()}\n"


def read(session):
    """The chat's record, or None when it has none. A record that cannot be read counts as none."""
    path = record_path(session)
    if path is None:
        return None
    try:
        return files.read_json(path)
    except (OSError, ValueError):
        return None


def read_all():
    """Every record that can be read and that is filed under its own id."""
    try:
        names = os.listdir(files.state_path(FOLDER))
    except OSError:
        return []
    sessions = [name[:-len(".json")] for name in names if name.endswith(".json")]
    return [record for record in map(read, sessions) if isinstance(record, dict) and record.get("id") in sessions]


def is_private(session):
    """Whether hub keeps nothing of this chat. This is the one place that decides it. A later sign that the
    launcher gives the chat, such as a variable in its environment, would be checked here beside the record."""
    return is_running(read(session), session)


def private_id_of_process(pid, start):
    """The id of the private chat whose process this is, or None. The cli uses it when a command in a chat's own
    shell has no session id and hub finds the chat by walking up its parent processes."""
    return id_naming_process(read_all(), pid, start)


def running_ids():
    """The ids of every chat that is private now, read once for a whole list of chats."""
    return {record["id"] for record in read_all() if is_running(record, record["id"])}


def in_calling_chat():
    """Whether the chat that runs this step is private. Its session id decides. In the chat's own shell, which has
    no id, its parent processes decide. Every step that asks this of the calling chat asks it here."""
    if not running_ids():
        return False
    from . import board

    return is_private(os.environ.get("CLAUDE_CODE_SESSION_ID") or board.own_session())

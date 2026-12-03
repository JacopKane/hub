"""Phone names: the chat's own name and its Remote Control connection, for the mod's /rename.

claude.ai and the Claude app can show a chat under a device label. Running
/rename with the chat's own name fixes that, and the mod does it once per
connection. hub cannot see the title on claude.ai.

Claude Code keeps sessions/<pid>.json for each running chat. No docs describe
bridgeSessionId (the connection) and nameSource in it, so only this file reads
them. Anything unexpected in the file answers None, and then nothing is sent.

After /resume to a conversation without a name, that file keeps the name of the
conversation before it. So the name counts only when the conversation's own
transcript holds it as its last title.
"""
import hashlib
import json
import os

from . import links, sessions

FILE_CHARACTERS = 64 * 1024
NAME_CHARACTERS = 200
TAIL_BYTES = 256 * 1024  # Claude Code writes the title again at almost every turn, so the end holds it
PARENTS = 4  # the chat's process, or up to three processes between it and this one
NAMED_BY_THE_USER = {"kind": "interactive", "entrypoint": "cli", "nameSource": "user"}


def session_file():
    """The session file of the nearest parent process that has one, or None."""
    pid = os.getppid()
    for _ in range(PARENTS):
        path = os.path.join(links.claude_dir(), "sessions", f"{pid}.json")
        if os.path.isfile(path):
            return path
        pid = (sessions.process_info(pid) or {}).get("ppid", 0)
        if pid <= 1:
            return None
    return None


def read_file(path):
    """What Claude Code wrote, or {}. A stray bracket after the object, as seen in a real file, is passed over."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read(FILE_CHARACTERS + 1)
        found = json.JSONDecoder().raw_decode(text)[0] if len(text) <= FILE_CHARACTERS else {}
    except (OSError, ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def is_text(value):
    return isinstance(value, str) and value.strip() != ""


def phone_name(found):
    """{session, name, connection} of a connected chat that the user named, or None."""
    session, name, bridge = (found.get(key) for key in ("sessionId", "name", "bridgeSessionId"))
    if any(found.get(key) != value for key, value in NAMED_BY_THE_USER.items()):
        return None
    # A /rename sent while a dialog is open waits. With the /resume picker, it would then name
    # the conversation that the user picks.
    if found.get("status") == "waiting":
        return None
    if not (is_text(session) and is_text(bridge) and is_text(name)):
        return None
    if len(name) > NAME_CHARACTERS or not name.isprintable():
        return None
    # Each conversation has its own name, so a switch on the same connection gets a key of its own.
    connection = hashlib.sha256(f"{session} {bridge}".encode(errors="replace")).hexdigest()[:16]
    return {"session": session, "name": name, "connection": connection}


def is_there(path):
    """Whether the path exists. Raises OSError when hub cannot look."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def transcripts(session):
    """The conversation's transcripts, one per project folder. Raises OSError when hub cannot look."""
    projects = os.path.join(links.claude_dir(), "projects")
    folders = os.listdir(projects) if is_there(projects) else []
    paths = [os.path.join(projects, folder, session + ".jsonl") for folder in folders]
    return [path for path in paths if is_there(path)]


def title_record(line, session):
    """The title record in this transcript line, or None. A message that quotes one is another type of record."""
    if b'"custom-title"' not in line:
        return None
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        return None
    is_title = isinstance(record, dict) and record.get("type") == "custom-title" and record.get("sessionId") == session
    return record if is_title else None


def last_title(path, session):
    """The last title in the transcript's last TAIL_BYTES, or None. A first line that can be cut does not count."""
    try:
        with open(path, "rb") as handle:
            start = max(0, os.path.getsize(path) - TAIL_BYTES)
            handle.seek(start)
            lines = handle.read().split(b"\n")[1 if start else 0:]
    except OSError:
        return None
    records = (title_record(line, session) for line in reversed(lines))
    return next((record.get("customTitle") for record in records if record), None)


def holds_name(session, name):
    """Whether the conversation has this name itself. A new chat has no transcript before its first prompt."""
    try:
        return all(last_title(path, session) == name for path in transcripts(session))
    except (OSError, ValueError):  # ValueError is a session id that no file can have
        return False


def own():
    """This chat's phone name. The mod compares its session with the one Claude Code gives it.

    Every screen read calls this, and the coordinator's idle chat reads every 2 seconds. So the
    transcript comes last, and only for a connected chat that the user named.
    """
    path = session_file()
    found = phone_name(read_file(path)) if path else None
    return found if found and holds_name(found["session"], found["name"]) else None

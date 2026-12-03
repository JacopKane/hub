"""Phone names: the chat's own name and its Remote Control connection, for the mod's /rename.

claude.ai and the Claude app can show a chat under a device label. Running
/rename with the chat's own name fixes that, and the mod does it once per
connection. hub cannot see the title on claude.ai.

Claude Code keeps sessions/<pid>.json for each running chat. No docs describe
bridgeSessionId (the connection) and nameSource in it, so only this file reads
them. Anything unexpected in the file answers None, and then nothing is sent.
"""
import hashlib
import json
import os

from . import links, sessions

FILE_CHARACTERS = 64 * 1024
NAME_CHARACTERS = 200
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
    if not (is_text(session) and is_text(bridge) and is_text(name)):
        return None
    if len(name) > NAME_CHARACTERS or not name.isprintable():
        return None
    # Each conversation has its own name, so a switch on the same connection gets a key of its own.
    connection = hashlib.sha256(f"{session} {bridge}".encode(errors="replace")).hexdigest()[:16]
    return {"session": session, "name": name, "connection": connection}


def own():
    """This chat's phone name. The mod compares its session with the one Claude Code gives it."""
    path = session_file()
    return phone_name(read_file(path)) if path else None

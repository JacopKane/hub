"""The pass with which a chat that speaks for the user may run key remove once.

The hook leaves it just before the command starts, and the command takes it. It
holds the path of the chat's transcript and the time, and no words of the user.
"""
import os
import time

from hub import files, sessions

FOLDER = "key-remove"
PASS_SECONDS = 600  # the command can wait this long for the user's yes in a permission prompt


def pass_path(session):
    session = sessions.SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(FOLDER, session + ".json")) if session else None


def leave(session, transcript):
    path = pass_path(session)
    if path:
        files.write_json(path, {"transcript": transcript, "time": time.time()})


def take(session):
    """The transcript's path from the chat's pass, which is then gone, or None."""
    path = pass_path(session)
    if not path:
        return None
    try:
        found = files.read_json(path)
        os.unlink(path)  # of two commands at once, only the one that deletes it has the pass
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or not isinstance(found.get("transcript"), str):
        return None
    fresh = 0 <= time.time() - found.get("time", 0) <= PASS_SECONDS
    return found["transcript"] if fresh else None

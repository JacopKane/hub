"""The chats' stored answers to "may I restart you?" or "may I shut you down?".

restart writes each answer to <state>/restart/answers/<session>.json and uses
the answers up when a run starts. How long one counts is up to the reader.
restart takes one for 15 minutes, and the idle check lets a hold stand longer
(lib/hub/idle_chats.py).
"""
import os

from hub import files, sessions

FOLDER = os.path.join("restart", "answers")


def path_for(session):
    session = sessions.SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(FOLDER, session + ".json")) if session else None


def stored(read=files.read_json):
    """{session: answer} of every ready and hold on disk, however old."""
    folder = files.state_path(FOLDER)
    names = [name for name in sorted(os.listdir(folder)) if name.endswith(".json")] if os.path.isdir(folder) else []
    found = {name[:-5]: read(os.path.join(folder, name)) for name in names}
    return {session: data for session, data in found.items()
            if isinstance(data, dict) and data.get("answer") in ("ready", "hold")}


def read_if_good(path):
    try:
        return files.read_json(path)
    except (OSError, ValueError):
        return None


def hold_times():
    """{session: time} of every stored hold. A broken file counts as no hold, so it can not stop the idle check."""
    return {session: data.get("time") for session, data in stored(read_if_good).items() if data["answer"] == "hold"}

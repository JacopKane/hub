"""The chats' stored answers to "may I restart you?" or "may I shut you down?".

restart writes each answer to <state>/restart/answers/<session>.json and uses
the answers up when a run starts. How long one counts is up to the reader.
restart takes one for 15 minutes, and the idle check lets a hold stand longer
(lib/hub/idle_chats.py).

When auto mode refuses a chat's own ready, restart's hook puts the time in
the chat's session record, as ready_refused {kind: time}. That refusal is the
chat's no. It stands until a ready of the same kind goes through after it, or
until the user types in the chat, which asks it again. It does not run out
with time, and a ready given before it no longer counts.

When auto mode refuses the coordinator's own dispose of a chat, the same
hook puts the time in that chat's record as close_refused. While it stands,
neither dispose nor a shutdown closes the chat, even after its ready. It
stands until the user types in the chat, and it does not run out with time.
"""
import os
import time

from hub import files, sessions

FOLDER = os.path.join("restart", "answers")
PENDING = os.path.join("restart", "pending")  # the calling chat a run waits to stop, and when its turn last ended


def path_for(session):
    session = sessions.SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(FOLDER, session + ".json")) if session else None


def waits_to_stop(session):
    """Whether a restart that still runs waits to stop this chat, as the chat that called it. The run leaves the
    mark when it starts and takes it away once the chat is down."""
    session = sessions.SAFE_ID.sub("", str(session or ""))
    mark = read_if_good(files.state_path(os.path.join(PENDING, session + ".json"))) if session else None
    return isinstance(mark, dict) and same_run(mark.get("pid"), mark.get("start"))


def same_run(pid, started=None):
    """Whether the run with this pid still runs. A zombie has exited, though no parent has reaped it yet. With the
    start time the run wrote, a process that got its pid later is not the run."""
    if not isinstance(pid, int) or isinstance(pid, bool) or not sessions.pid_runs(pid) or sessions.is_zombie(pid):
        return False
    info = sessions.process_info(pid) if started else None
    return not (info and info["start"] != started)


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


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def refusal_time(record, kind):
    """When auto mode last refused the chat's ready of this kind, or None. A time more than a second ahead can come
    only from a wrong clock or a hand-made file, and it is read as one second from now."""
    refusals = (record or {}).get("ready_refused")
    refused = number(refusals.get(kind)) if isinstance(refusals, dict) else None
    return None if refused is None else min(refused, time.time() + 1)


def ready_time(answered, kind):
    """The time of a ready of this kind in an answer, or None."""
    if not isinstance(answered, dict) or answered.get("answer") != "ready" or answered.get("for", "restart") != kind:
        return None
    return number(answered.get("time"))


def beaten(record, kind, answered):
    """Whether the answer is a ready of this kind that a later refusal of the same kind took back."""
    refused, ready = refusal_time(record, kind), ready_time(answered, kind)
    return refused is not None and ready is not None and ready < refused


def refused_at(record, kind, answered=None):
    """The time of the chat's refused ready of this kind while the refusal stands, else None. It stands until the
    user types in the chat or a ready of this kind goes through after it. answered is the chat's stored answer."""
    refused = refusal_time(record, kind)
    if refused is None or (number(record.get("user_prompted")) or 0) >= refused:
        return None
    ready = ready_time(answered, kind)
    return None if ready is not None and ready >= refused else refused


def asked_again(record, kind, answered=None):
    """Whether the user typed in the chat after its ready of this kind was refused, with no ready since."""
    refused, ready = refusal_time(record, kind), ready_time(answered, kind)
    return refused is not None and (number(record.get("user_prompted")) or 0) >= refused and \
        (ready is None or ready < refused)


def close_refused_at(record):
    """The time auto mode refused a dispose of the chat while that refusal stands, else None. It stands until the
    user types in the chat."""
    refused = number((record or {}).get("close_refused"))
    if refused is None:
        return None
    refused = min(refused, time.time() + 1)
    return None if (number(record.get("user_prompted")) or 0) >= refused else refused


def standing_refusals():
    """{session: time} of the newest refusal that stands in each chat's record, of any kind."""
    answers = stored(read_if_good)
    found = {}
    for record in sessions.records():
        kinds = record.get("ready_refused") if isinstance(record.get("ready_refused"), dict) else {}
        times = [each for each in (refused_at(record, kind, answers.get(record["session"])) for kind in kinds)
                 if each is not None]
        if times:
            found[record["session"]] = max(times)
    return found


def stay_times():
    """{session: time} of every stored hold, every refused ready and every refused close that stands, the newest
    when a chat has more than one. Each keeps a chat open, so the idle check reads them as one."""
    found = hold_times()
    closes = {record["session"]: refused for record in sessions.records()
              if (refused := close_refused_at(record)) is not None}
    for session, refused in [*standing_refusals().items(), *closes.items()]:
        held = number(found.get(session))
        found[session] = refused if held is None else max(held, refused)
    return found

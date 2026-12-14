"""Chat colors: the prompt bar color each running chat gets, for the mod's /color.

/color saves an agent-color row in the chat's history file, and the last row of
the chat's own session is its color. "default" is a color too, since the user
chose it. A chat that has any such row is left alone for good, so hub never has
to know who set it.

A chat without a row claims the color that the fewest running chats have, and
among those the one used longest ago. A resumed chat keeps its own color, so two
chats can still match when its color went to another chat meanwhile. The claim
stands in chat-colors.json until the row is there or the chat ends. Claims are
made under one lock, so two chats that start together differ. The lock goes with
the process that holds it.

A history can be over 1 GB, and a row can lie anywhere in it. So the record also
holds which bytes of each file hub has read. A look reads what is new, then goes
further back, up to a limit in bytes and in time. A chat gets no color before its
own file is read to the start. Another chat with a row further back than its
limit counts as plain, so two chats can then share a color.
"""
import hashlib
import os
import time

from . import closed_chats, files, phone_names

# In the order hub gives them. https://code.claude.com/docs/en/commands lists the names.
NAMES = ("blue", "green", "orange", "purple", "cyan", "pink", "yellow", "red")
KEPT_PLAIN = "default"  # a claim for a tab whose color the user reset, so hub sends nothing
RECORD = "chat-colors.json"
LOCK = "chat-colors.lock"
LOCK_SECONDS = 1  # the mod waits 5 seconds for the whole screen
MARKER = b'"agent-color"'
ROW_BYTES = 1024  # a saved row is about 100 bytes, so a longer line is no row
CHUNK_BYTES = 1024 * 1024
LOOK_SECONDS = 0.5  # for all the histories one claim reads, so a slow disk never uses up the mod's 5 seconds
OWN_BYTES = 256 * 1024 * 1024  # one look at the chat's own file
OTHER_BYTES = 8 * 1024 * 1024  # the end of another chat's file
IN_A_TERMINAL = {"kind": "interactive", "entrypoint": "cli"}


# the row in a history file

def row_color(handle, at, session):
    """The color of the row around a marker at this byte, or None when the line is no color row of this session."""
    begin = max(0, at - ROW_BYTES)
    handle.seek(begin)
    window = handle.read(at - begin + ROW_BYTES)
    left = window.rfind(b"\n", 0, at - begin)
    if left == -1 and begin > 0:
        return None
    record = closed_chats.parsed_record(window[left + 1:].split(b"\n")[0]) or {}
    color = record.get("agentColor")
    if record.get("type") != "agent-color" or record.get("sessionId") != session or not phone_names.is_text(color):
        return None
    return color


def last_color(handle, start, end, session, deadline):
    """(the newest color whose marker begins in these bytes or None, the byte the search got back to).

    It stops at the deadline, but never before one chunk, so every look gets further."""
    while end > start:
        begin = max(start, end - CHUNK_BYTES)
        handle.seek(begin)
        data = handle.read(end - begin + len(MARKER) - 1)
        at = data.rfind(MARKER)
        while at != -1:
            color = row_color(handle, begin + at, session)
            if color:
                return color, begin
            at = data.rfind(MARKER, 0, at)
        end = begin
        if time.monotonic() >= deadline:
            break
    return None, end


def look_in(path, session, known, deadline, is_own):
    """What hub knows of one file after a look: the bytes from..to are read, and the color is the last one in them."""
    with open(path, "rb") as handle:
        status = os.fstat(handle.fileno())
        size = status.st_size
        if known is None or known["to"] > size:
            known = {"from": size, "to": size, "color": None}
        # Once more over the end of the last look, where Claude Code may have been writing a row.
        new = max(0, known["to"] - ROW_BYTES, size - (OWN_BYTES if is_own else OTHER_BYTES))
        color, reached = last_color(handle, new, size, session, deadline)
        is_gap = reached > known["to"]  # unread bytes are left between the two looks, and a newer row may be in them
        oldest = reached if is_gap else known["from"]
        color = color or (None if is_gap and is_own else known["color"])
        floor = max(0, oldest - OWN_BYTES if is_own else size - OTHER_BYTES)
        if color is None and reached == new and oldest > floor:
            color, oldest = last_color(handle, floor, oldest, session, deadline)
    return {"from": oldest, "to": size, "color": color, "written": status.st_mtime_ns}


# the record

def is_whole_file(known):
    return isinstance(known, dict) and all(type(known.get(key)) is int and known[key] >= 0
                                           for key in ("from", "to", "written")) \
        and (known.get("color") is None or phone_names.is_text(known["color"]))


def is_whole(entry):
    return isinstance(entry, dict) and isinstance(entry.get("files"), dict) \
        and all(map(is_whole_file, entry["files"].values())) \
        and entry.get("claim") in (None, KEPT_PLAIN, *NAMES) and type(entry.get("pid")) in (int, type(None))


def read_record():
    """({session: entry}, the colors by last use), without damaged parts. The histories tell hub again what is lost."""
    try:
        record = files.read_json(files.state_path(RECORD))
    except (OSError, ValueError, RecursionError):
        record = None
    record = record if isinstance(record, dict) else {}
    chats, used = record.get("chats"), record.get("used")
    return ({session: entry for session, entry in chats.items() if is_whole(entry)} if isinstance(chats, dict) else {},
            used_last([], used if isinstance(used, list) else []))


def used_last(used, colors):
    """The colors hub has seen, each once, with these as the newest."""
    newest = [color for color in colors if color in NAMES]
    return list(dict.fromkeys(reversed([*used, *newest])))[::-1]


def file_key(path):
    """A short key for a history file, so the record names no folder."""
    return hashlib.sha256(path.encode(errors="replace")).hexdigest()[:16]


def is_read(entry):
    """Whether hub has read the chat's whole history, so no row of the user's can be missing."""
    return all(known["from"] == 0 for known in entry["files"].values())


def look(session, entry, deadline, is_own=False):
    """The chat's entry after a look in its history. Raises OSError or ValueError when hub cannot look."""
    entry = entry or {"files": {}, "claim": None, "pid": None}
    paths = {file_key(path): path for path in phone_names.transcripts(session)}
    return dict(entry, files={key: look_in(path, session, entry["files"].get(key), deadline, is_own)
                              for key, path in paths.items()})


def saved_color(entry):
    """The color in the history that was written last, or None."""
    found = [(known["written"], known["color"]) for known in entry["files"].values() if known["color"]]
    return max(found)[1] if found else None


def color_of(entry):
    return saved_color(entry) or entry["claim"]


# the claim

def is_done(entry):
    """Whether hub has read as much of another chat's history as it needs."""
    return entry is not None and all(known["color"] or known["from"] == 0 or known["to"] - known["from"] >= OTHER_BYTES
                                     for known in entry["files"].values())


def look_at_others(sessions, chats, deadline):
    """The entries of other chats after a look, the unread ones first. After the deadline the rest stay as they were.

    A chat that hub cannot look at keeps what hub knew of it, and never holds up the others."""
    found = {session: chats[session] for session in sessions if session in chats}
    for count, session in enumerate(sorted(sessions, key=lambda session: (is_done(chats.get(session)), session))):
        if count and time.monotonic() >= deadline:
            break
        try:
            found[session] = look(session, chats.get(session), deadline)
        except (OSError, ValueError):
            known = found.get(session) or {"files": {}, "claim": None, "pid": None}
            found[session] = known if is_done(known) else dict(known, files={})
    return found


def tab_color(others, pid):
    """The color of the conversation this process had before, as after /clear, so the tab keeps it. Else None."""
    color = next((color_of(entry) for entry in others.values() if entry["pid"] == pid), None)
    return color if color is None or color in NAMES else KEPT_PLAIN


def free_color(others, used):
    """The color the fewest running chats wear. Among those, one nobody had yet, else the one used longest ago.

    So a closed chat that comes back finds its color taken only once the others are used up."""
    worn = [color_of(entry) for entry in others]
    return min(NAMES, key=lambda name: (worn.count(name), used.index(name) if name in used else -1))


def claim(session, pid):
    """This chat's color, or None when it has one or hub has not read enough yet. Runs under the lock.

    A look that runs out of time saves how far it got, and the next one goes on from there."""
    deadline = time.monotonic() + LOOK_SECONDS
    chats, used_before = read_record()
    mine = dict(look(session, chats.get(session), deadline, is_own=True), pid=pid)
    is_settled = bool(saved_color(mine)) or mine["claim"] is not None
    running = phone_names.open_chats()
    # A running tab that changed its conversation keeps the old entry until the new conversation has its own color.
    others = {other: entry for other, entry in chats.items() if other != session and (
        other in running or entry["pid"] in running.values() and not (is_settled and entry["pid"] == pid))}
    ended = [color_of(entry) for other, entry in chats.items() if other != session and other not in others]
    used = used_last(used_before, ended)
    if saved_color(mine):
        mine["claim"] = None
    elif not is_settled and is_read(mine):
        wanted = {*running, *others} - {session}
        others = look_at_others(wanted, chats, deadline)
        if all(is_done(others.get(other)) for other in wanted):
            mine["claim"] = tab_color(others, pid) or free_color(others.values(), used)
            others = {other: entry for other, entry in others.items() if entry["pid"] != pid}
    fresh = {**others, session: mine}
    used = used_last(used, [color_of(mine)])
    if (fresh, used) != (chats, used_before):
        files.write_json(files.state_path(RECORD), {"chats": fresh, "used": used})
    return mine["claim"] if mine["claim"] in NAMES and is_read(mine) else None


def own():
    """{session, color} for this chat, or None when there is nothing to send.

    Every screen read calls this, and the coordinator's idle chat reads every 2 seconds. So a chat whose
    color is known ends at the small record, without the lock.
    """
    path = phone_names.session_file()
    found = phone_names.read_file(path) if path else {}
    session = found.get("sessionId")
    if any(found.get(key) != value for key, value in IN_A_TERMINAL.items()) or not phone_names.is_text(session) \
            or found.get("status") == "waiting":
        return None
    try:
        known = read_record()[0].get(session)
        if known and saved_color(known):
            return None
        with files.locked(LOCK, wait=LOCK_SECONDS):
            color = claim(session, int(os.path.splitext(os.path.basename(path))[0]))
    except (OSError, ValueError):  # a file hub cannot read or write, or a lock that stays held
        return None
    return {"session": session, "color": color} if color else None

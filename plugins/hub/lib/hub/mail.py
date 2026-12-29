"""Hub mail: notes that chats, scripts and the coordinator leave for a chat or for the user.

Each note is one JSON file in the state folder's mail/ folder, written with
an exclusive create and changed with an atomic replace, so no lock is held.
A note holds id, time, from, script (whether a script outside a chat sent
it), to, title, body, read_at, read_by and noticed_at (when its receiver
last got a notice or a reminder. When the chat listing failed as the note
went out, it is set a day back, so the next reminder check sends the notice).
"to" is a chat's name, "coordinator" or "user".

The rules (who reads a note, what is unread, expired, stale or due a
reminder) are pure functions of a note and a time. The functions below them
read and write files, the chat listing and the chat notices. The board reads
unread_counts() and coordinator_running(), so this module never imports the
board.
"""
import json
import os
import secrets
import time

from . import chat_notices, files, sessions

PART = "mail"
FOLDER = "mail"
DAY = 24 * 3600
BODY_LIMIT = 8000
TITLE_LIMIT = 80
NAME_LIMIT = 40
KEEP_DAYS = 7
STALE_DAYS = 3
USER = "user"
COORDINATOR = "coordinator"
TEXT_DIR = os.path.join(files.PARTS_DIR, PART, "text")


def now():
    """The time, or hub's fixed test clock when HUB_NOW is set."""
    value = os.environ.get("HUB_NOW")
    try:
        return float(value) if value else time.time()
    except ValueError:
        return time.time()


def text(file_name, **values):
    """A line from the part's text folder, with the step filled in and the values put in."""
    with open(os.path.join(TEXT_DIR, file_name + ".md"), encoding="utf-8") as handle:
        line = files.fill_step(handle.read().strip())
    return line.format(**values) if values else line


# flags: a dispatch.Flags in a hook, or the resolved records from resolve.current() elsewhere

def runs(flags, flag_id):
    if hasattr(flags, "runs"):
        return flags.runs(flag_id)
    return bool((flags.get(flag_id) or {}).get("runs"))


def value(flags, flag_id, default=None):
    if hasattr(flags, "value"):
        found = flags.value(flag_id)
    else:
        record = flags.get(flag_id) or {}
        found = record.get("value") if record.get("runs") else None
    return default if found is None else found


def coordinator_name(flags):
    return value(flags, "coordinator.name") or "HUB"


def number(flags, flag_id, default):
    found = value(flags, flag_id, default)
    return found if isinstance(found, (int, float)) and not isinstance(found, bool) and found >= 0 else default


# the rules

def is_unread(note):
    return note.get("read_at") is None


def is_expired(note, at, keep_days=KEEP_DAYS):
    return not is_unread(note) and at - note["read_at"] > keep_days * DAY


def is_stale(note, at, stale_days=STALE_DAYS):
    return is_unread(note) and at - note.get("time", at) > stale_days * DAY


def reminder_due(note, at):
    """Unread, and a day has passed since its last notice, or since it was left when it had none."""
    return is_unread(note) and at - (note.get("noticed_at") or note.get("time", at)) >= DAY


def reader_name(note, coordinator):
    """The name of the chat that marks the note read: the coordinator for the coordinator's and the user's notes."""
    return coordinator if note.get("to") in (USER, COORDINATOR) else note.get("to")


def addressed_to(note, name, coordinator, is_coordinator_chat, yields=False):
    """Whether a chat with this name counts the note as its own. User notes are listed apart.

    A background chat with the coordinator's name yields while a coordinator runs in a terminal."""
    to = note.get("to")
    if to == USER or (yields and sessions.same_name(name, coordinator)):
        return False
    if to == COORDINATOR:
        return is_coordinator_chat or sessions.same_name(name, coordinator)
    return sessions.same_name(name, to)


def clean(raw, limit):
    return files.one_line(raw)[:limit].strip()


def target(raw):
    """Who a note is for: user, coordinator or a chat's name, as one short line."""
    cleaned = clean(raw, TITLE_LIMIT)
    return cleaned.lower() if cleaned.lower() in (USER, COORDINATOR) else cleaned


def is_reserved(name, coordinator):
    return any(sessions.same_name(name, taken) for taken in (USER, COORDINATOR, coordinator))


def new_note(sender, script, to, title, body, at):
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(at))
    return {"id": f"{stamp}-{secrets.token_hex(2)}", "time": at, "from": sender, "script": script, "to": to,
            "title": clean(title, TITLE_LIMIT), "body": body, "read_at": None, "read_by": None, "noticed_at": None}


def date_of(at):
    return time.strftime("%Y-%m-%d", time.localtime(at))


def time_of(at):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


# the store

def folder():
    return files.state_path(FOLDER)


def path_for(note_id):
    safe = sessions.SAFE_ID.sub("", str(note_id or ""))
    return os.path.join(folder(), safe + ".json") if safe else None


# The type each field of a note must have. A note with a field of another type is skipped, because the code that
# reads notes relies on these types.
TEXT_FIELDS = ("id", "from", "to", "title", "body")
TIME_FIELDS = ("read_at", "noticed_at")  # None while the note waits


def is_time(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_note(data):
    return isinstance(data, dict) and all(isinstance(data.get(field), str) for field in TEXT_FIELDS) and \
        is_time(data.get("time")) and all(data.get(field) is None or is_time(data[field]) for field in TIME_FIELDS) and \
        isinstance(data.get("read_by"), (str, type(None))) and isinstance(data.get("script"), (bool, type(None)))


def load_notes():
    """Every readable note, oldest first. A damaged file is skipped."""
    try:
        names = sorted(name for name in os.listdir(folder()) if name.endswith(".json"))
    except FileNotFoundError:
        return []
    found = []
    for name in names:
        try:
            data = files.read_json(os.path.join(folder(), name))
        except (OSError, ValueError):
            continue
        if is_note(data):
            found.append(data)
    return sorted(found, key=lambda note: (note["time"], note["id"]))


def find(note_id):
    path = path_for(note_id)
    try:
        data = files.read_json(path) if path else None
    except (OSError, ValueError):
        return None
    return data if is_note(data) else None


def create(note):
    """Store a new note. Its id is fresh, so the exclusive create never meets another note. The bytes are made
    before the file, so text that has no UTF-8 form leaves no empty note behind."""
    content = (json.dumps(note, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    path = path_for(note["id"])
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(content)
    return note


def save(note):
    files.write_json(path_for(note["id"]), note)
    return note


def delete_expired(notes, at, keep_days):
    """Delete the read notes past keep_days. Returns the notes that stay."""
    for note in notes:
        if is_expired(note, at, keep_days):
            try:
                os.unlink(path_for(note["id"]))
            except FileNotFoundError:
                pass
    return [note for note in notes if not is_expired(note, at, keep_days)]


# chats

def running_chats(rows):
    """Every live interactive chat with a name, as sessions.live_chats gives them."""
    return [chat for row in rows or [] if isinstance(row, dict) and isinstance(row.get("name"), str)
            and row["name"].strip() for chat in sessions.live_chats(row["name"], [row])]


def reachable_chats(name, flags, rows):
    """Every live chat with this name, in a terminal or in the background, once per session.

    Both run the hooks that hand a notice over, so mail counts both. With the coordinator's name, a chat in a
    terminal wins, so no background chat takes a note from it."""
    live = {}
    for row in rows or []:
        if isinstance(row, dict) and row.get("kind", "interactive") in ("interactive", "background") \
                and sessions.same_name(row.get("name"), name):
            chat = sessions.live_chat(row)
            if chat:
                live.setdefault(chat["session"], chat)
    terminal = {chat["session"] for chat in sessions.live_chats(name, rows)}
    if terminal and sessions.same_name(name, coordinator_name(flags)):
        return [chat for session, chat in live.items() if session in terminal]
    return list(live.values())


def in_background(session, rows):
    """Whether the listing shows this chat only in the background, where nobody may see what it shows."""
    kinds = {row.get("kind") for row in rows or [] if isinstance(row, dict) and row.get("sessionId") == session}
    return kinds == {"background"}


def coordinator_running(flags, rows=None):
    """Whether the coordinator part runs and a live chat has the coordinator's name."""
    if not runs(flags, "coordinator"):
        return False
    return bool(sessions.live_chats(coordinator_name(flags), sessions.listing() if rows is None else rows))


def coordinator_sessions(flags, rows):
    """The sessions of the live coordinator chats in a terminal, where the user sees what they show."""
    if not runs(flags, "coordinator"):
        return set()
    return {chat["session"] for chat in sessions.live_chats(coordinator_name(flags), rows)}


def known_names(rows):
    """The names of the chats hub knows: its session records, the chat listing and the chats that left notes."""
    names = [data.get("title") for data in sessions.records()]
    names += [row.get("name") for row in rows or [] if isinstance(row, dict)]
    names += [note.get("from") for note in load_notes() if not note.get("script")]
    kept = {}
    for name in names:
        if isinstance(name, str) and name.strip():
            kept.setdefault(sessions.normalized(name), name.strip())
    return sorted(kept.values(), key=str.lower)


def receivers(note, flags, rows):
    """[(session, notice name)] of the running chats that get a notice of the note.

    A note for the user goes to chats in a terminal only, since the chat that opens it marks it read, and nobody
    may see what a background chat shows."""
    coordinator = coordinator_name(flags)
    if note["to"] == USER:
        chats = sessions.live_chats(coordinator, rows) if coordinator_running(flags, rows) else []
        if chats:
            return [(chat["session"], "notice_coordinator") for chat in chats]
        return [(chat["session"], "notice_no_coordinator") for chat in running_chats(rows)]
    name = coordinator if note["to"] == COORDINATOR else note["to"]
    return [(chat["session"], "notice") for chat in reachable_chats(name, flags, rows)]


def notice_values(note):
    return {"sender": note["from"], "title": files.in_quotes(note["title"]), "id": note["id"]}


def noticed(note, at):
    """Keep when a notice of the note went out. The note is read again first, since its reader may have opened it
    or hub may have deleted it meanwhile, and the copy in hand would undo that."""
    stored = find(note["id"])
    return save(dict(stored, noticed_at=at)) if stored and is_unread(stored) else stored or note


def deliver(note, flags, rows, at):
    """Leave each running receiver a notice of a new note. Returns the note, with noticed_at set when one went out,
    or set a day back when the chat listing failed, so the next reminder check sends the notice."""
    if not runs(flags, f"{PART}.deliver"):
        return note
    mark = chat_notices.AT_STOP if runs(flags, f"{PART}.at_stop") else None
    if rows is None:  # no chat listing: the next check that reminds sends it, not one a day from now
        return noticed(note, at - DAY)
    left = [chat_notices.leave(session, text(name, **notice_values(note)), mark=mark)
            for session, name in receivers(note, flags, rows)]
    return noticed(note, at) if any(left) else note


def remind(flags, at, notes=None, rows=None):
    """Leave a reminder for each unread note a day past its last notice, in each running receiver."""
    if not runs(flags, PART) or not runs(flags, f"{PART}.deliver"):
        return
    due = [note for note in (load_notes() if notes is None else notes) if reminder_due(note, at)]
    if not due:
        return
    rows = sessions.listing() if rows is None else rows
    for note in due:
        note = find(note["id"])
        if note is None or not is_unread(note):  # read or deleted while the listing ran
            continue
        line = text("reminder", **notice_values(note), date=date_of(note["time"]))
        left = [chat_notices.leave(session, line) for session, _ in receivers(note, flags, rows)]
        if any(left):
            noticed(note, at)


# what the board and the start count read

def unread_counts(flags=None, at=None):
    """{"user": n, "chats": {name: n}, "stale": {name: n}} of unread notes, or zeros. It never raises.

    The coordinator's notes count under its name. The user's notes are not in stale.
    """
    empty = {"user": 0, "chats": {}, "stale": {}}
    try:
        if flags is None:
            from . import resolve  # only the board's callers need the resolved flags
            flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
        if not runs(flags, PART):
            return empty
        at = now() if at is None else at
        stale_days = number(flags, f"{PART}.stale_days", STALE_DAYS)
        coordinator = coordinator_name(flags)
        counts = {"user": 0, "chats": {}, "stale": {}}
        for note in load_notes():
            if not is_unread(note):
                continue
            if note["to"] == USER:
                counts["user"] += 1
                continue
            name = reader_name(note, coordinator)
            counts["chats"][name] = counts["chats"].get(name, 0) + 1
            if is_stale(note, at, stale_days):
                counts["stale"][name] = counts["stale"].get(name, 0) + 1
        return counts
    except Exception:  # noqa: BLE001  a count is a hint, so a broken note never breaks the board
        return empty


def stale_notes(flags, at):
    stale_days = number(flags, f"{PART}.stale_days", STALE_DAYS)
    return [note for note in load_notes() if is_stale(note, at, stale_days)]

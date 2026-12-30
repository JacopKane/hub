"""One board model for every surface: the band, /hub board, and later the pane and the web page.

The chat_board part writes one state file per chat, in
<state>/board/chats/<session id>.json, only when the chat's state changes.
load() reads those files, hub's session records, the chat listing, the task
ledgers and the doctor's last result, and returns the cards, the task
columns, the counters and the Board strip. It never runs a model and runs
`claude agents --json` only when no listing was kept at all.

A chat is offline when its recorded process ended, or a new process took its
pid. A chat hub holds no record of follows the newest listing row. An
offline card leaves the board a day after it went offline, or sooner once
its session ended and hub holds neither its record nor a listing row for it.
Its rows stay, under "chat ended", until someone ends them.
The newest listing is the newer of the copy of the chat's own ListAgents
result and the sessions cache, so a listing the chat already has costs
nothing.

The pages row under the prompt reads <state>/board/pages/<page id>.json, one
file per claude.ai page a chat published, written by `board page add` and
kept for two days.

The clock is HUB_NOW when it is set, so tests pass a fixed time.
"""
import collections
import contextlib
import functools
import hashlib
import json
import os
import re
import shlex
import socket
import time
import unicodedata

from . import alarms, clock, closed_chats, files, mail, needs_you, private_chats, schedule, sessions

FOLDER = "board"
CHATS = os.path.join(FOLDER, "chats")
TASKS = os.path.join(FOLDER, "tasks")
LISTING = os.path.join(FOLDER, "listing.json")
STRIP = os.path.join(FOLDER, "strip.jsonl")
WAITS = os.path.join(FOLDER, "waits.json")  # the rows that wait for others, so a wait an older hub dropped shows
TITLES = os.path.join(FOLDER, "titles.json")  # the titles found in ended chats' transcripts
PAGES = os.path.join(FOLDER, "pages")  # one file per claude.ai page a chat published, for the pages row
NO_ROOM = os.path.join(FOLDER, "pages-no-room.json")  # when the pages row last had no room under the prompt
PAGE_DAYS = 2  # how long a page stays on the pages row
PAGE_ADDRESS = re.compile(r"https://(?:www\.)?claude\.ai/(?:code/)?artifact/([A-Za-z0-9_-]+)")
PAGE_ADDRESS_CHARS = 2048
PAGE_NAME_CHARS = 128  # a file name holds at most 255 bytes
DOCTOR_LAST = "doctor-last.json"
CHECKS_HOURS = 24  # how long the doctor's last result counts, since the user may have fixed the problem after it
ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons.json")

STATES = ["needs_you", "busy", "idle", "offline"]  # the card order, which is the counter order
TASK_STATES = ["needs_you", "working", "queued", "later", "done"]  # the task columns a row can show under
ENDED = ("done", "dropped", "answered")  # the states that end a row. The others are open
STORED = TASK_STATES + ["dropped", "answered"]  # every state a ledger row can hold
COLUMNS = TASK_STATES + ["closed"]  # the task columns. A done row that the old timer closed goes under closed
ICON_OF = {"closed": "closed", "needs_you": "needs_you", "busy": "busy", "idle": "waiting", "offline": "offline", "working": "busy",
           "queued": "waiting", "later": "time", "done": "done", "dropped": "done", "answered": "done", "failed": "failed",
           "unread": "unread", "time": "time", "ended": "offline"}
WORDS = {"needs_you": "needs you", "busy": "busy", "idle": "idle", "offline": "offline", "working": "working",
         "queued": "queued", "later": "later", "done": "done", "dropped": "dropped", "answered": "answered",
         "closed": "closed", "unread": "unread", "ended": "chat ended"}
LISTING_STATES = {"busy": "busy", "running": "busy", "working": "busy", "idle": "idle", "waiting": "needs_you",
                  "needs_input": "needs_you", "blocked": "needs_you"}
DONE_HOURS = 24
# The notifications that mean a prompt in the chat waits for the user, which the chat board and the sweep share.
WAITING = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog", "agent_needs_input"}
WAITING_KEYS = ("question", "header", "options", "kind", "asked", "until", "answer", "pick", "by")
LEDGER_DAYS = 7
COPIES_KEPT = 3  # the newest copies of a broken ledger always stay
COPIES_DAYS = 30
ORDERS_FLAG = "coordinator.lost_orders"
ORDERS_STORE = "coordinator_orders.json"  # the lost-orders store (parts/coordinator/orders_cli.py)
TASKS_LOCK = "board-tasks.lock"  # every read-then-write of a task ledger holds it
TASKS_LOCK_WAIT = 2  # seconds a ledger write waits for the lock before it gives up
CLOSED_MARKER = os.path.join(files.PARTS_DIR, "chat_board", "text", "closed_marker.md")
CHECKED_MARKER = os.path.join(files.PARTS_DIR, "chat_board", "text", "checked_marker.md")
ANSWER_EARLY = os.path.join(files.PARTS_DIR, "coordinator", "text", "answer_early.md")
ANSWER_EARLY_LOOK = os.path.join(files.PARTS_DIR, "coordinator", "text", "answer_early_look.md")
ANSWER_FORWARD = os.path.join(files.PARTS_DIR, "coordinator", "text", "answer_forward.md")
ANSWER_HUB_PICK = os.path.join(files.PARTS_DIR, "coordinator", "text", "answer_hub_pick.md")
QUESTIONS_FLAG = "coordinator.task_sweep.periodic.every_hours"  # the signals of how soon questions get answered
QUESTION_EVENT = "question"
LATE_TIMES = 3  # an answer with no due day is late after this many every_hours
ANSWER_LATER = os.path.join(files.PARTS_DIR, "coordinator", "text", "answer_later.md")
SCHEDULE_WAITS = os.path.join(files.PARTS_DIR, "coordinator", "text", "schedule_waits.md")
SCHEDULE_RANGE_WAITS = os.path.join(files.PARTS_DIR, "coordinator", "text", "schedule_bounds_waits.md")
ALARM_COUNT = os.path.join(files.PARTS_DIR, "coordinator", "text", "alarm_count.md")
BAND_MORE = os.path.join(files.PARTS_DIR, "chat_board", "text", "band_more.md")
COORDINATOR_FLAG = "coordinator.name"
SCHEDULE_FLAG = "coordinator.schedule"
OFFLINE_HOURS = 24  # hours an offline card stays on the board
STRIP_HOURS = 24
STRIP_LINES = 5
REMOTE_TASKS = "tasks show only for chats on this machine"
# /hub prints at most 15 body lines (surfaces.md, the /hub zones). A card takes 3.
BODY_LINES = 15
CARD_LINES = 3
ENDED_SHOWN = 5  # /hub board shows this many ended chats, and --all shows every one
EMPTY = "No chats yet. A Claude Code chat shows here after its first prompt."
NAME_CELLS = 40  # a chat or machine name is cut to this many terminal cells
TEXT_CHARS = 120  # a question, a task or a strip reason is cut to this many characters
WAIT_CHARS = 60  # what a row waits for outside the board is cut to this many characters
LONG_CHARS = 600  # a waiting row's question or its answer is cut to this many characters
PACED_TEXT = "schedule_band_paced"  # the summary row's text table in the coordinator's texts
PACED_TITLE_CHARS = 40  # the band's self-paced summary row cuts a job's title to this many characters
PACED_WHY_CHARS = 60  # and its reason for the gap, which another chat wrote, to this many
HIDDEN = ("Cc", "Cf", "Cs")  # control, format and surrogate characters, such as escapes and direction overrides


def now():
    value = os.environ.get("HUB_NOW")
    try:
        return float(value) if value else time.time()
    except ValueError:
        return time.time()


def machine():
    """This machine's name, cut like every name read back from a card, so the two still match when it is long."""
    return clean(socket.gethostname().split(".")[0], cell_limit=NAME_CELLS) or "this machine"


# text from chats, hook input and the listing is data: one plain line, cut when it is too long

def cells(text):
    """How many terminal cells text takes: wide characters take two, combining marks none."""
    return sum(0 if unicodedata.combining(character) else
               2 if unicodedata.east_asian_width(character) in ("W", "F") else 1 for character in text)


def cut_cells(text, limit):
    if cells(text) <= limit:
        return text
    kept, used = [], 0
    for character in text:
        width = cells(character)
        if used + width > limit - 1:
            break
        kept.append(character)
        used += width
    return "".join(kept) + "…"


def clean(value, chars=TEXT_CHARS, cell_limit=None):
    """Make one line of plain text. Hidden characters go, each run of spaces or line breaks becomes one space, and
    long text is cut."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    text = "".join(character for character in text
                   if character.isspace() or unicodedata.category(character) not in HIDDEN)
    text = " ".join(text.split())
    if chars is not None and len(text) > chars:
        text = text[:chars - 1] + "…"
    return cut_cells(text, cell_limit) if cell_limit else text


in_quotes = files.in_quotes


def pad(text, width):
    return text + " " * max(0, width - cells(text))


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_pid(value):
    """Whether value is a real process id, a whole number above 0. A pid of 0, -1 or true would reach every process."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def read(path):
    """A state file's JSON, or None when it is missing, gone, a folder, half written or not JSON."""
    try:
        return files.read_json(path)
    except (OSError, ValueError):
        return None


def write(path, data):
    """Write a board file. A link in its place is removed first, so hub never writes through it."""
    if os.path.islink(path):
        os.unlink(path)
    files.write_json(path, data)


def record_of(session):
    try:
        data = sessions.record(session)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def icons():
    with open(ICONS, encoding="utf-8") as handle:
        return {icon["id"]: icon for icon in json.load(handle)["icons"]}


def safe(session):
    return sessions.SAFE_ID.sub("", str(session or ""))


def card_path(session):
    """The card file, or None when the session id has no letter or digit left."""
    return files.state_path(os.path.join(CHATS, safe(session) + ".json")) if safe(session) else None


def ledger_path(session):
    return files.state_path(os.path.join(TASKS, safe(session) + ".json")) if safe(session) else None


def read_folder(folder):
    path = files.state_path(folder)
    try:
        names = sorted(os.listdir(path))
    except FileNotFoundError:
        return []
    found = []
    for name in names:
        if name.endswith(".json"):
            data = read(os.path.join(path, name))  # a file can go between the list and the read
            if isinstance(data, dict):
                found.append((name[:-5], data))
    return found


# times

def since(seconds):
    """A time since: 12m, 3h, 4d, and after a week a date such as 6 Nov."""
    if seconds is None:
        return ""
    seconds = max(0, seconds)
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    if seconds < 7 * 86400:
        return f"{int(seconds // 86400)}d"
    moment = time.localtime(now() - seconds)
    return f"{moment.tm_mday} {time.strftime('%b', moment)}"


# the pages row

def page_address(text):
    """The page id of a claude.ai page address, or None for anything else, such as another host, a port, a query or
    a capital letter in the host."""
    if not isinstance(text, str) or len(text) > PAGE_ADDRESS_CHARS:
        return None
    found = PAGE_ADDRESS.fullmatch(text)
    return found.group(1) if found else None


def page_path(page):
    """The page's file. A page id longer than a file name may be is named by its hash."""
    name = safe(page)
    if len(name) > PAGE_NAME_CHARS:
        name = "long-" + hashlib.sha256(name.encode()).hexdigest()
    return files.state_path(os.path.join(PAGES, name + ".json"))


def band_pages(at):
    """The pages of the last two days for the row under the prompt, newest first. A file whose address is not a
    claude.ai page, or that has no time, is left out, and the title and chat are cleaned again on the way out."""
    found = []
    for _, record in read_folder(PAGES):
        page = page_address(record.get("url"))
        stamp = record.get("at")
        if page is None or not is_number(stamp) or at - stamp > PAGE_DAYS * 86400:
            continue
        found.append({"url": record["url"], "title": clean(record.get("title"), cell_limit=NAME_CELLS) or page,
                      "chat": clean(record.get("chat"), cell_limit=NAME_CELLS), "age": int(max(0, at - stamp))})
    return sorted(found, key=lambda entry: entry["age"])


# the strip

def add_strip(mark, text, why="", chat=None, at=None):
    files.append_text(files.state_path(STRIP), json.dumps(
        {"time": now() if at is None else at, "mark": mark, "text": text, "why": why, "chat": chat}) + "\n")


def kept_strip(at):
    """The strip lines of the last 24 hours. A broken line is skipped, and the others are kept."""
    try:
        with open(files.state_path(STRIP), encoding="utf-8", errors="replace") as handle:
            raw = handle.read().splitlines()
    except OSError:
        return []
    lines = []
    for text in raw:
        try:
            line = json.loads(text)
        except ValueError:
            continue
        if isinstance(line, dict) and is_number(line.get("time")) and at - line["time"] < STRIP_HOURS * 3600:
            lines.append({"time": line["time"], "mark": clean(line.get("mark"), 1) or "~",
                          "text": clean(line.get("text")), "why": clean(line.get("why")),
                          "chat": clean(line.get("chat"), cell_limit=NAME_CELLS) or None})
    return lines


# the listing

def kept_listing():
    """The newest listing hub kept, or None. It starts no process."""
    copies = [read(files.state_path(LISTING)), read(files.state_path(sessions.LISTING))]
    copies = [copy for copy in copies if isinstance(copy, dict) and isinstance(copy.get("rows"), list)
              and is_number(copy.get("time"))]
    return max(copies, key=lambda copy: copy["time"]) if copies else None


def listing_rows():
    """The newest listing rows, or [] when none was kept and the chat listing failed."""
    newest = kept_listing()
    if newest:
        return [row for row in newest["rows"] if isinstance(row, dict)], newest["time"]
    try:
        rows = sessions.listing()
    except (OSError, ValueError):  # a broken listing cache
        rows = None
    return [row for row in rows or [] if isinstance(row, dict)], time.time()


def keep_listing(rows):
    rows = sessions.without_private_chats(sessions.without_app_probes(rows))
    write(files.state_path(LISTING), {"time": time.time(), "rows": rows})


# tasks

def file_time(path):
    try:
        return os.path.getmtime(path)
    except (OSError, TypeError):
        return None


def option_of(option):
    """One option of a waiting row, with every field checked, since the file may be broken or old."""
    if not isinstance(option, dict) or clean(option.get("label")) == "":
        return None
    kept = {"label": clean(option["label"], 80), "leads": clean(option.get("leads"))}
    return dict(kept, preview=option["preview"]) if isinstance(option.get("preview"), str) and option["preview"] else kept


def waiting_parts(task):
    """What a waiting row keeps besides its text: the question, header, options, kind and asked time, and once it
    ended the answer, the picked option and who recorded it. typed marks an answer the user typed, and hub_pick
    one the coordinator picked on its own."""
    options = [option_of(option) for option in task.get("options")] if isinstance(task.get("options"), list) else []
    texts = {key: clean(task.get(key), LONG_CHARS) for key in ("question", "answer", "by")
             if isinstance(task.get(key), str)}
    short = {key: clean(task.get(key), 80) for key in ("header", "pick") if isinstance(task.get(key), str)}
    times = {key: task[key] for key in ("asked", "until") if is_number(task.get(key))}
    kind = {"kind": task["kind"]} if task.get("kind") in ("decision", "approval") else {}
    typed = {"typed": True} if task.get("typed") is True else {}
    hub_pick = {"hub_pick": True} if task.get("hub_pick") is True else {}
    found = [option for option in options if option]
    return {**{key: value for key, value in {**texts, **short}.items() if value}, **times, **kind, **typed, **hub_pick,
            **({"options": found} if found else {})}


def link_of(link):
    """One row another row waits for, or None when a field is broken."""
    whole = isinstance(link, dict) and isinstance(link.get("session"), str) and isinstance(link.get("text"), str)
    return {"session": safe(link["session"]), "text": clean(link["text"])} if whole else None


def after_parts(task):
    """What the row waits for: the rows before it (steps), one wait outside the board, when its first wait was set
    and when each kind was cleared. A field that can not be read marks the whole broken, so the row never reads as
    free."""
    if "after" not in task:
        return {}
    after = task["after"] if isinstance(task["after"], dict) else {}
    steps, outside, cleared = after.get("steps"), after.get("outside"), after.get("cleared", {})
    links = [link_of(link) for link in steps] if isinstance(steps, list) else [None]
    outside_read = isinstance(outside, dict) and clean(outside.get("text")) != "" and is_number(outside.get("since"))
    cleared_read = isinstance(cleared, dict) and all(is_number(moment) for moment in cleared.values())
    broken = after.get("broken") is True or None in links or not cleared_read or not (outside is None or outside_read)
    return {"after": {
        "steps": [link for link in links if link], "cleared": cleared if cleared_read else {},
        **({"outside": {"text": clean(outside["text"], WAIT_CHARS), "since": outside["since"]}} if outside_read else {}),
        **({"set": after["set"]} if is_number(after.get("set")) else {}),
        **({"in_turn": True} if after.get("in_turn") is True else {}), **({"broken": True} if broken else {})}}


def day_of(value):
    """The day a text such as "2026-12-28" names, written again as "YYYY-MM-DD", so "2027-1-4" reads as
    "2027-01-04". It is "" for anything else, a number or a list included."""
    try:
        return time.strftime("%Y-%m-%d", time.strptime(value.strip(), "%Y-%m-%d"))
    except (TypeError, AttributeError, ValueError):
        return ""


def task_of(task, ledger_time):
    """One plain row of a ledger. An unknown state reads as queued. A waiting row keeps its question and options,
    an ended row the state it had before (was), a row the old timer closed why it closed, any row what the user
    sees once it is done (sees) and the local day it is due (due), kept only in the "YYYY-MM-DD" form a write
    stores, an open row the mark that somebody waits for it (waited), any row the place where its answer would show
    (source), a row the reply watch settled at its source what settled it there (settled), and a row a date watch
    linked the id of the calendar event it made for it (event)."""
    state = task.get("state") if task.get("state") in STORED else "queued"
    row = {"text": clean(task["text"]), "state": state,
           "time": task["time"] if is_number(task.get("time")) else ledger_time,
           "from": clean(task.get("from"), 20) or "hub"}
    was = {"was": task["was"]} if task.get("was") in STORED and task.get("was") not in ENDED else {}
    closed = clean(task.get("closed"), 40) if state == "done" and isinstance(task.get("closed"), str) else ""
    marks = {"closed": closed, "told": task.get("told") is True} if closed else {}
    sees = clean(task.get("sees")) if isinstance(task.get("sees"), str) else ""
    due = task.get("due") if day_of(task.get("due")) == task.get("due") else ""
    source = clean(task.get("source"), WAIT_CHARS) if isinstance(task.get("source"), str) else ""
    settled = clean(task.get("settled")) if isinstance(task.get("settled"), str) else ""
    event = clean(task.get("event"), EVENT_CHARS) if isinstance(task.get("event"), str) else ""
    return {**row, **waiting_parts(task), **was, **marks, **after_parts(task), **({"sees": sees} if sees else {}),
            **({"due": due} if due else {}), **checked_part(task, state),
            **({"waited": True} if task.get("waited") is True and state not in ENDED else {}),
            **({"source": source} if source else {}), **({"settled": settled} if settled else {}),
            **({"event": event} if event else {})}


def checked_part(task, state):
    """When the chat last checked the open row without moving it, and why, as {"checked": {"at", "why"}}, or {}."""
    checked = task.get("checked")
    whole = state not in ENDED and isinstance(checked, dict) and is_number(checked.get("at"))
    return {"checked": {"at": checked["at"], "why": clean(checked.get("why"))}} if whole else {}


def tasks_of(data, ledger_time):
    """The rows of a ledger file's data. A task with no text is dropped, and each text is one plain line."""
    tasks = data.get("tasks") if isinstance(data, dict) else None
    return [task_of(task, ledger_time) for task in (tasks if isinstance(tasks, list) else [])
            if isinstance(task, dict) and clean(task.get("text")) != ""]


def ledger_time_of(data, path):
    """When the chat last changed its ledger: the time a write by the close kept, else the ledger's own time, else
    the file's."""
    data = data if isinstance(data, dict) else {}
    return next((data[key] for key in ("changed", "time") if is_number(data.get(key))), file_time(path))


def ledger_file(session):
    """The chat's ledger as (when the chat last changed it, its tasks), with now when neither the ledger nor its
    file has a time. A task with no valid time takes the ledger's time."""
    path = ledger_path(session)
    data = read(path) if path else None
    ledger_time = ledger_time_of(data, path)
    ledger_time = now() if ledger_time is None else ledger_time
    return ledger_time, tasks_of(data, ledger_time)


def ledger(session):
    """The chat's tasks, with a mark on each row that waits for another."""
    return task_ledgers().get(safe(session), (None, []))[1]


def noted_waits():
    """{session: [[row, asked]]} of the rows that were seen with a wait, or {} when the file is missing or broken."""
    data = read(files.state_path(WAITS))
    return {session: [note for note in notes if isinstance(note, list)] for session, notes in data.items()
            if isinstance(notes, list)} if isinstance(data, dict) else {}


def wait_note(task):
    """What tells a row from a later one of the same name, in fields that an older hub keeps."""
    return [task["text"], task.get("asked")]


def lost_waits(tasks, notes):
    """The id() of each row that had a wait an older hub dropped. When that hub asks a question again, the asked time
    changes too, so a note that fits none of the tasks counts for the row of that name."""
    if not notes:
        return set()
    noted, carried = {repr(note) for note in notes}, {id(task): repr(wait_note(task)) for task in tasks}
    fitting = set(carried.values())
    loose = {repr(note[0]) for note in notes if note and repr(note) not in fitting}
    return {id(task) for task in tasks
            if "after" not in task and (carried[id(task)] in noted or repr(task["text"]) in loose)}


def waits_unsettled(task):
    """Whether the row's waits still count. They do while it is open, and after a yes that came before its turn."""
    return is_open(task) or (task["state"] == "answered" and needs_you.reads_as_approval(task)
                             and not task.get("after", {}).get("in_turn"))


def keep_waits(changed):
    """Note which rows of the changed ledgers wait, {session: rows}, under the ledgers' lock. A note that fails to
    write costs only the hint that a wait got lost."""
    noted = noted_waits()
    kept = {}
    for session, tasks in changed.items():
        lost = lost_waits(tasks, noted.get(session, []))
        kept[session] = [wait_note(task) for task in tasks if waits_unsettled(task)
                         and ("after" in task or id(task) in lost)]
    every = {session: notes for session, notes in {**noted, **kept}.items() if notes}
    try:
        if every != noted:
            write(files.state_path(WAITS), every)
    except OSError:
        pass


def note_waits():
    """Note which rows wait, for each coordinator prompt. When nothing waits it takes no lock and writes nothing. A
    busy lock or an unreadable folder leaves the notes as they are."""
    def stored():
        return {session: ledger_file(session)[1] for session, _ in read_folder(TASKS)}
    try:
        if noted_waits() or any("after" in task for tasks in stored().values() for task in tasks):
            with tasks_locked():
                keep_waits({**{session: [] for session in noted_waits()}, **stored()})
    except OSError:  # TimeoutError is one too
        pass


def without_marks(task):
    """The row as its ledger stores it. An early yes that a read showed as still open is stored as the answer it is,
    and a lost wait as a broken one, so it stays lost until a command sets or clears it."""
    waits = task.get("waits")
    if not waits:
        return task
    kept = {key: value for key, value in task.items() if key != "waits"}
    state = {"state": "answered"} if waits.get("early") and task["state"] == "needs_you" else {}
    lost = {"after": {"steps": [], "broken": True}} if waits.get("lost") and "after" not in task else {}
    return {**kept, **state, **lost}


def write_ledger(session, tasks, changed=None):
    """Write the chat's ledger with the chat's name, so its rows keep a name after the chat ended. A write that is
    not the chat's own, such as the close, passes changed, the time the chat last changed it, so the close does not
    count as a change. Returns where a broken ledger file went, or None."""
    tasks = [without_marks(task) for task in tasks]
    keep_waits({safe(session): tasks})
    name = live_name(session) or ledger_name(read(ledger_path(session)) if ledger_path(session) else None)
    data = {"session": safe(session), "time": now(), "tasks": tasks, **({"name": name} if name else {})}
    aside = put_aside(ledger_path(session))
    write(ledger_path(session), data if changed is None else dict(data, changed=changed))
    return aside


def put_aside(path):
    """Keep a ledger or other state file that holds no JSON object under another name, since the next write would
    replace it. Returns that name, or None when the file is fine, empty or missing."""
    aside = files.set_aside_damaged(path, lambda data: isinstance(data, dict), now())
    if aside:
        drop_old_copies(path)
    return aside


def drop_old_copies(path):
    """Delete the set aside copies of a file that are older than 30 days, but never one of the newest three."""
    oldest = now() - COPIES_DAYS * 86400
    for copy in files.set_aside_copies(path)[:-COPIES_KEPT]:
        if int(copy.rpartition("-")[2]) < oldest:
            with contextlib.suppress(OSError):
                os.unlink(copy)


def ledger_name(data):
    """The chat's name a ledger file's data kept, or ""."""
    name = data.get("name") if isinstance(data, dict) else None
    return clean(name, cell_limit=NAME_CELLS) if isinstance(name, str) else ""


def transcript_title(session):
    """The title in the chat's transcript, or "" when it has none or no transcript is found."""
    projects = closed_chats.projects_folder()
    for folder in closed_chats.listed(projects):
        chat = closed_chats.named_chat(projects, folder, safe(session) + ".jsonl")
        if chat:
            return clean(chat["name"], cell_limit=NAME_CELLS)
    return ""


def found_titles():
    """{session: title} of the transcript titles earlier loads found. A chat that ended keeps its title, so each
    transcript is read once and not on every load."""
    data = read(files.state_path(TITLES))
    return {session: title for session, title in data.items() if isinstance(title, str) and title} \
        if isinstance(data, dict) else {}


def keep_titles(titles, sessions_kept):
    """Store the found titles of the chats that still have a ledger. A store that fails costs only speed."""
    try:
        write(files.state_path(TITLES), {session: title for session, title in titles.items()
                                         if session in sessions_kept})
    except OSError:
        pass


def ended_name(session, data, titles=None):
    """The name of a chat that ended, from its ledger's data: the name the ledger kept, else its transcript's
    title, else the first 8 characters of its id. titles holds the titles found before, and a newly found one
    is added to it."""
    titles = found_titles() if titles is None else titles
    if ledger_name(data):
        return ledger_name(data)
    if safe(session) not in titles:
        title = transcript_title(session)
        if not title:
            return safe(session)[:8]
        titles[safe(session)] = title
    return titles[safe(session)]


def tasks_locked():
    """Hold the task ledgers' lock around a read and the write that follows it, so two writers never lose each
    other's change. A writer that waits longer than TASKS_LOCK_WAIT gets TimeoutError."""
    return files.locked(TASKS_LOCK, wait=TASKS_LOCK_WAIT)


def end_row(task, state, at, **marks):
    """End the row in the given state at that time, and keep its old state in was. Ending a row clears its last
    check."""
    task.pop("checked", None)
    task.update(state=state, time=at, was=task["state"], **marks)


EVENT_CHARS = 200  # a calendar event's id, as the date watch's record may give it
USER_SOURCE = "user"  # a source that only the user can answer, which nothing reads


def waits_outside(task):
    """Whether the row is queued or later and still waits for something outside the board."""
    return task["state"] in ("queued", "later") and bool((task.get("after") or {}).get("outside"))


def to_read(task):
    """Whether the reply watch reads the row's source. That holds for a question with a source, and for a queued or
    later row with one that still waits for something outside the board. A row that waits only for other rows is
    never read, since an answer never frees a step. --source user gives nothing to read."""
    source = task.get("source") or ""
    waits = task["state"] == "needs_you" or waits_outside(task)
    return waits and bool(source) and source.strip().lower() != USER_SOURCE


def of_chat(session, chat):
    """Whether the chat whose ledger this is has that name, cut as the board cuts a job's target (scheduled_rows)."""
    return sessions.same_name(chat_name(session), clean(chat, 80, NAME_CELLS))


def listed(session, task, dated_chat=None):
    """Whether the watch reads the row's source. A row with a calendar event hub made for it is listed only to the
    date watch of the chat that made the event, the one job that may change it. dated_chat is the chat of the date
    watch that asks, or None for any other watch."""
    return to_read(task) and (not task.get("event") or (dated_chat is not None and of_chat(session, dated_chat)))


def source_rows(dated_chat=None):
    """The rows whose source the watch reads, as (chat name, row, source, the row's event or "")."""
    return [(chat_name(session), task["text"], task["source"], task.get("event") or "")
            for session, (_, tasks) in sorted(task_ledgers().items()) for task in tasks
            if listed(session, task, dated_chat)]


def settle_at_source(answers, at, dated_chat=None, links=()):
    """Settle each listed row that the watch found settled at its source, with what settled it, and link the date
    watch's new events to their rows, in one write. Returns (skipped, kept_waiting, unlinked).

    An answer settles a row only when its chat and its text name a row that source_rows lists to this watch. A
    question is dropped. A queued or later row only loses its wait outside the board and stays open, since only its
    chat ends its own work, and the steps after it wait until that chat does. A row with an event is settled only
    when the answer says the event was removed or updated and read back, and then loses its event in the same write.
    Otherwise it keeps waiting and is returned in kept_waiting, as (chat, row, event). A row this step already
    settled for the same words counts as done again. Every other answer is returned, in order, as skipped.

    links are (row, event id) pairs of the date watch of dated_chat. Each sets the event on that chat's row of that
    name whose source the watch reads, unless the row already has another event, which it keeps. The links that
    found no such row are returned as unlinked. Raises TimeoutError when another writer holds the task ledgers'
    lock."""
    from . import roadmap  # only a record with answers or links clears a wait
    skipped, kept_waiting, unlinked = [], [], []
    with tasks_locked():
        ledgers = {session: tasks for session, (_, tasks) in task_ledgers().items()}
        names = {session: chat_name(session) for session in ledgers}
        changed = set()
        for found in answers:
            rows = [(session, task) for session, tasks in ledgers.items()
                    if sessions.same_name(names[session], found["chat"]) for task in tasks
                    if task["text"] == found["row"]]
            waiting = [(session, task) for session, task in rows if listed(session, task, dated_chat)]
            for session, task in waiting:
                if task.get("event") and not (found.get("event") and found.get("read_back")):
                    kept = (names[session], task["text"], task["event"])
                    kept_waiting += [kept] * (kept not in kept_waiting)
                    continue
                task.pop("event", None)
                if task["state"] == "needs_you":
                    end_row(task, "dropped", at, settled=found["said"])
                else:
                    chat_rows = ledgers[session]
                    index = next(index for index, stored in enumerate(chat_rows) if stored is task)
                    chat_rows[index] = dict(roadmap.with_after(task, [], False, "", True, at), settled=found["said"])
                changed.add(session)
            if not waiting and not any(task.get("settled") == found["said"] for _, task in rows):
                skipped.append(found)
        for row, event in links:
            rows = [(session, task) for session, tasks in ledgers.items() if dated_chat is not None
                    and of_chat(session, dated_chat) for task in tasks if task["text"] == row and to_read(task)
                    and task.get("event", event) == event]
            for session, task in rows:
                task["event"] = event
                changed.add(session)
            unlinked += [(row, event)] * (not rows)
        for session in sorted(changed):
            write_ledger(session, ledgers[session])
    return skipped, kept_waiting, unlinked


def is_open(task):
    """Whether the row still waits for its chat or the user: any state but done, dropped and answered."""
    return task.get("state") not in ENDED


def ordered(tasks):
    """Ended rows first, then the working task, the rows that wait on the user, the queue and the later rows: the
    chat's line from past to next."""
    order = {"working": 1, "needs_you": 2, "queued": 3, "later": 4}
    return sorted(tasks, key=lambda task: 0 if not is_open(task) else order.get(task.get("state"), 5))


def has_open_task(data):
    return any(is_open(task) for task in tasks_of(data, now()))


def waited_sessions(ledgers):
    """The chats that have a row an open row waits for."""
    return {link["session"] for _, tasks in ledgers.values() for task in tasks if is_open(task)
            for link in task.get("after", {}).get("steps", [])}


def old_ledgers(cards, at, ledgers):
    """The chats whose ledger can go. Each one left the board, its ledger is over a week old, and it has no open
    row and no row that an open row waits for."""
    waited = waited_sessions(ledgers)
    return [session for session, data in read_folder(TASKS)
            if session not in cards and is_number(data.get("time")) and at - data["time"] > LEDGER_DAYS * 86400
            and not has_open_task(data) and session not in waited
            and not any(is_open(task) for task in ledgers.get(session, (None, []))[1])]


def prune_ledgers(cards, at, ledgers):
    """Remove the ledger of a chat that left the board more than a week ago. A ledger with an open row always
    stays, since no row ends on its own, and so does one with a row that an open row waits for. Only a load that
    finds such a ledger takes the ledgers' lock. It then reads the ledgers again and decides from that read, because
    another chat may have reopened a row or added a wait in the meantime. A busy lock leaves the prune to the next
    load."""
    if not old_ledgers(cards, at, ledgers):
        return
    try:
        with files.locked(TASKS_LOCK, wait=0):
            for session in old_ledgers(cards, at, task_ledgers()):
                try:
                    os.unlink(ledger_path(session))
                except FileNotFoundError:
                    pass
    except OSError:  # TimeoutError is one too
        pass


def card_files():
    """{session: card} from the card files, keyed by the file name as the ledgers are. Listing rows are left out,
    since they carry no time."""
    here = machine()
    return {session: card_from_file(session, card, here) for session, card in read_folder(CHATS)}


def task_ledgers():
    """{session: (ledger time, tasks)} for every task ledger, with a mark on each row that waits for another."""
    return with_waits({session: ledger_file(session) for session, _ in read_folder(TASKS)})


def speaks_for_user(name):
    """Whether the chat of that name is the coordinator, whose record of a yes counts as the user's."""
    from . import resolve  # only an approval that another step waits for pays for resolving the flags
    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
    return sessions.same_name(name, mail.value(flags, COORDINATOR_FLAG) or closed_chats.COORDINATOR_NAME)


def with_waits(ledgers):
    """The ledgers with a mark, waits, on each row that waits for another (roadmap.marked). No mark is ever stored.
    When the marking fails, every row with a wait reads as lost, so no step gets free and every other row stays."""
    noted = noted_waits()
    if not noted and not any("after" in task for _, tasks in ledgers.values() for task in tasks):
        return ledgers
    try:
        from . import roadmap  # a board without waits never loads it, and an error in it stays in here
        return roadmap.marked(ledgers, noted, speaks_for_user)
    except Exception:  # noqa: BLE001  the roadmap never costs the board its rows
        lost = {found for session, (_, tasks) in ledgers.items() for found in lost_waits(tasks, noted.get(session, []))}
        return {session: (moment, [dict(task, waits={"state": "look", "lost": True, "why": [["links_lost", ""]]})
                                   if is_open(task) and ("after" in task or id(task) in lost)
                                   else task for task in tasks]) for session, (moment, tasks) in ledgers.items()}


def look_reason(task, words_for_user=True):
    """Why a marked row needs a look, or "" when it does not. words_for_user calls the user "you"."""
    if (task.get("waits") or {}).get("state") != "look":
        return ""
    try:
        from . import roadmap
        return roadmap.reasons_text(task, words_for_user)
    except Exception:  # noqa: BLE001  the roadmap never costs the board its rows
        return ""


@functools.lru_cache(maxsize=1)
def closed_marker():
    with open(CLOSED_MARKER, encoding="utf-8") as handle:
        return handle.read().strip()


@functools.lru_cache(maxsize=None)
def part_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


# what else waits on the user, the proposed jobs and the blocked alarms

def schedule_events(flags=None):
    """The schedule's jobs, or none while the schedule is off. A broken job file is left out, as the schedule itself
    leaves it out, and a setup that can not be read gives none. flags are the resolved flags, read here when they
    are None."""
    try:
        if flags is None:
            from . import resolve  # only a caller without the flags pays for resolving them
            flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
        if not mail.runs(flags, SCHEDULE_FLAG):
            return []
        return schedule.read_events()
    except Exception:  # noqa: BLE001  the schedule's files and the setup never break the board
        return []


def schedule_rows(flags=None, events=None):
    """The jobs and ranges a chat proposed that wait for the user's Add or Skip in the coordinator's dialog, as
    read-only waiting rows, oldest first. Each one names the job by its title and the chat it would run in.

    Only that click ends such a row, so no `board task` verb changes it. None show while the schedule is off,
    because then no dialog could end them. events are schedule_events(flags), read here when they are None.
    """
    events = schedule_events(flags) if events is None else events
    rows = []
    for event in events:
        proposed_range = event.get("proposed_bounds")
        if event.get("proposed") is True:
            text, asked = SCHEDULE_WAITS, event.get("created")
        elif isinstance(proposed_range, dict):
            text, asked = SCHEDULE_RANGE_WAITS, proposed_range.get("at")
        else:
            continue
        title = clean(event["title"])
        created = {key: asked for key in ("time", "asked") if is_number(asked)}
        rows.append({"text": part_text(text).format(job=title), "name": title, "state": "needs_you",
                     "from": "schedule", "job": event["id"], "chat": clean(event["target"], 80, NAME_CELLS),
                     **created})
    return rows


def paced_job(event):
    """One self-paced job as the band's summary row needs it, with its title, chat and reason cleaned to one line
    each, or None when the job is proposed, paused or not self-paced. Raises ValueError, TypeError or OverflowError
    when a field is broken."""
    if event.get("proposed") or event.get("paused") or not schedule.is_paced(event):
        return None
    next_at, period = event.get("next_at"), event.get("period")
    if not is_number(next_at) or not is_number(period) or period <= 0:
        raise ValueError("a self-paced job needs a next time and a gap")
    return {"job": event["id"], "title": clean(event["title"], PACED_TITLE_CHARS),
            "chat": clean(event["target"], 80, NAME_CELLS), "next_at": next_at,
            "next": schedule.slot_text(next_at), "every": schedule.gap_text(int(period)),
            "why": clean(event.get("period_why"), PACED_WHY_CHARS) or "-"}


def paced_jobs(events):
    """The approved self-paced jobs that are not paused, soonest first. A job with a broken field is left out, so
    it never breaks the band."""
    found = []
    for event in events:
        try:
            job = paced_job(event)
        except (ValueError, TypeError, OverflowError, OSError):
            continue
        if job is not None:
            found.append(job)
    return sorted(found, key=lambda job: job["next_at"])


def blocked_alarms():
    """How many blocked alarms the band's alarm row shows now, so without those put off with Later. 0 when the alarm
    file can not be read, since the alarm row then shows its own error about the file."""
    try:
        return sum(1 for alarm in alarms.open_alarms() if alarm["level"] == "blocked")
    except Exception:  # noqa: BLE001  a count is a hint, so a broken alarm file never breaks the board
        return 0


def alarm_count_line(data):
    """The one line that counts the blocked alarms, or None when there are none."""
    count = data.get("alarms_blocked") or 0
    return part_text(ALARM_COUNT).format(count=count) if count > 0 else None


def record_answer(tasks, task, words, by, at, pick=None, typed=False, hub_pick=False):
    """The chat's rows with that waiting row answered, and the answered row. The row keeps the user's words, the
    picked option and who recorded it, and the state it had before, so reopen brings it back. typed marks words
    the user typed, which the name in by can not say, and hub_pick an answer the coordinator picked on its own. An answer given after all the row's waits ended is marked
    in_turn."""
    picked = {"pick": clean(pick, 80)} if pick else {}
    # an early answer may have left a pick, the typed mark or the hub_pick mark
    asked = {key: value for key, value in task.items() if key not in ("pick", "typed", "hub_pick")}
    answered = {**asked, "state": "answered", "time": at, "was": task["state"], "answer": clean(words, LONG_CHARS),
                "by": clean(by, LONG_CHARS), **picked, **({"typed": True} if typed else {}),
                **({"hub_pick": True} if hub_pick else {})}
    if "after" in task:
        in_turn = {"in_turn": True} if (task.get("waits") or {}).get("state") == "free" else {}
        answered["after"] = {**{key: value for key, value in task["after"].items() if key != "in_turn"}, **in_turn}
    return [answered if row is task else row for row in tasks], answered


def without_hidden(value):
    """The text with hidden characters gone. Line breaks and length stay, unlike clean."""
    return "".join(character for character in str(value)
                   if character.isspace() or unicodedata.category(character) not in HIDDEN).strip()


def answer_forward(session, task, at, words):
    """The line that says where to send an answered row's answer, with reopen as the undo. It carries the user's
    words whole, line breaks included, since the row keeps only a short copy. A yes that came before its turn gets
    a line that says not to send it on, with the way out when its turn does not come by itself. A chat picks its own
    name, so the suggested commands quote both names for the shell."""
    chat = chat_name(session)
    in_shell = {"name_in_shell": shlex.quote(task["text"]), "chat_in_shell": shlex.quote(chat)}
    if (task.get("waits") or {}).get("state") in ("waits", "look") and needs_you.reads_as_approval(task):
        reason = look_reason(task, words_for_user=False)
        look = " " + files.fill_step(part_text(ANSWER_EARLY_LOOK)).format(**in_shell) if reason else ""
        return part_text(ANSWER_EARLY).format(
            who="The user" if task.get("typed") else f'The chat "{in_quotes(task["by"])}"', name=task["text"],
            chat=in_quotes(chat), waits=waits_text(task) + (f", and {reason}" if reason else ""), look=look)
    with open(ANSWER_HUB_PICK if task.get("hub_pick") is True else ANSWER_FORWARD, encoding="utf-8") as handle:
        template = files.fill_step(handle.read().strip())
    return template.format(name=task["text"], chat=in_quotes(chat), by=task["by"], time=mail.time_of(at),
                           words=without_hidden(words), **in_shell)


def waits_text(task):
    """What a marked row still waits for, as "row" (chat), and the outside wait."""
    waits, outside = task.get("waits") or {}, task.get("after", {}).get("outside")
    names = [f'"{in_quotes(link["text"])}" ({in_quotes(chat_name(link["session"]))})' for link in waits.get("left", [])]
    lost = ["steps hub lost the links to"] if waits.get("lost") else []
    return ", ".join(names + lost + ([in_quotes(outside["text"])] if outside else []))


def take_answer(tasks, session, task, words, by, at, pick=None, typed=False, hub_pick=False):
    """The chat's rows after the user's words on a waiting row, and the line for the coordinator. "later" is no
    answer, so it puts the row off for as long as Later hides an alarm, and the row still waits."""
    if pick or not needs_you.says_later(task, words):
        rows, answered = record_answer(tasks, task, words, by, at, pick, typed, hub_pick)
        return rows, answer_forward(session, answered, at, words)
    until = at + alarms.LATER_HOURS * 3600
    chat = chat_name(session)
    line = files.fill_step(part_text(ANSWER_LATER)).format(
        name=in_quotes(task["text"]), chat=in_quotes(chat), words=in_quotes(clean(words)), time=mail.time_of(until),
        name_word=shlex.quote(task["text"]), chat_word=shlex.quote(chat))
    return [dict(row, until=until) if row is task else row for row in tasks], line


def question_signal(step, task, at, every_hours, later=False):
    """What one step on a row tells the tuner about how soon questions get answered, or None. task is the row as it
    was before the step. later says the answer only put the row off. An answer is soon before one every_hours, and
    late after the end of its due day, or with no due day after LATE_TIMES every_hours."""
    if step == "reopen":
        return "hub_pick_undone" if task.get("hub_pick") is True else None
    if task.get("state") != "needs_you":
        return None
    if step == "drop":
        return "dropped"
    if step == "defer" or (step == "answer" and later):
        return "put_off_again" if is_number(task.get("until")) else None
    if step != "answer" or not is_number(task.get("asked")):
        return None
    waited, due = at - task["asked"], task.get("due")
    late = at >= time.mktime(time.strptime(due, "%Y-%m-%d")) + 86400 if day_of(due) == due else \
        waited > LATE_TIMES * every_hours * 3600
    return "answered_late" if late else "answered_soon" if waited < every_hours * 3600 else None


def log_question_signals(found):
    """Add each signal name to the log, under the every_hours flag. A failure costs the step nothing."""
    from . import signals
    with contextlib.suppress(OSError, ValueError, TypeError):
        for signal in [name for name in found if name]:
            signals.log(QUESTIONS_FLAG, QUESTION_EVENT, signal)


def question_hours():
    """The periodic sweep's every_hours, 4 when hub can not read it."""
    from . import resolve
    try:
        value = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"][QUESTIONS_FLAG]["value"]
    except (KeyError, TypeError, ValueError, OSError):
        return 4
    return value if is_number(value) and value > 0 else 4


def task_mark(task):
    """The key of a task's glyph and column. A dropped or answered row shows as done, and a row the old timer
    closed as closed, never done."""
    return "closed" if task.get("closed") else "done" if task.get("state") in ENDED else task.get("state")


def task_label(task):
    """A task's text as every view prints it. A task that closed on its own says it is closed, not done."""
    return closed_marker().format(task=task["text"]) if task.get("closed") else task["text"]


# the model

def remove_card(session):
    path = card_path(session) if isinstance(session, str) else None
    try:
        if path:
            os.unlink(path)
    except FileNotFoundError:
        pass


def card_for_row(row, here):
    session = clean(row.get("sessionId"), 80)
    where = clean(row.get("machine"), cell_limit=NAME_CELLS) or here
    state = LISTING_STATES.get(clean(row.get("status"), 20).lower(), "idle")
    if not is_pid(row.get("pid")) or (where == here and not sessions.pid_runs(row["pid"])):
        state = "offline"
    return {"session": session, "name": clean(row.get("name"), cell_limit=NAME_CELLS) or session or "chat",
            "machine": where, "state": state, "since": None, "question": None, "from": "listing"}


def card_from_file(session, card, here):
    """A card from its state file, with every field checked, since the file may be broken or old."""
    if isinstance(card.get("session"), str) and safe(card["session"]):
        session = card["session"]
    question = clean(card.get("question")) if isinstance(card.get("question"), str) else ""
    return {"session": session, "name": clean(card.get("name"), cell_limit=NAME_CELLS) or session,
            "machine": clean(card.get("machine"), cell_limit=NAME_CELLS) or here,
            "state": card.get("state") if card.get("state") in STATES else "idle",
            "since": card["since"] if is_number(card.get("since")) else None,
            "question": question or None, "cwd": card.get("cwd") if isinstance(card.get("cwd"), str) else None}


def unread_of(name, counts):
    """The unread notes for the chat named name, from mail.unread_counts()."""
    return sum(count for to, count in counts["chats"].items() if sessions.same_name(to, name))


def unread_for_user(counts, names):
    """The user's unread notes, plus the stale notes for a name no card shows, since no chat will read those."""
    return counts["user"] + sum(count for to, count in counts["stale"].items()
                                if not any(sessions.same_name(to, name) for name in names))


def load(at=None, notice=True, unread=None, flags=None):
    """The board as data. With notice, a chat that just went offline gets its strip line once.

    unread is mail.unread_counts(), which load reads itself when it is None. Each card gets its
    chat's unread notes, and counters["unread"] the user's (unread_for_user). schedule holds the
    jobs that wait for the user's Add (schedule_rows, which reads flags when they are None), and they
    join the waiting column. alarms_blocked counts the blocked alarms on the band's alarm row."""
    at = now() if at is None else at
    unread = mail.unread_counts(at=at) if unread is None else unread
    here = machine()
    rows, listing_time = listing_rows()
    by_session = {clean(row.get("sessionId"), 80): row for row in rows
                  if row.get("kind", "interactive") == "interactive" and clean(row.get("sessionId"), 80)}
    cards = {}
    for file_session, card in read_folder(CHATS):
        card = card_from_file(file_session, card, here)
        session = card["session"]
        record = record_of(session)
        row = by_session.get(session)
        if record is not None:  # only a chat of this machine has a record, also after the host name changed
            card = dict(card, machine=here)
        alive = chat_runs(record, row, here) is not False  # when hub can not tell, the card keeps its own state
        if card.get("state") == "offline" and (
                (record is None and row is None) or
                (card.get("since") is not None and at - card["since"] >= OFFLINE_HOURS * 3600)):
            with contextlib.suppress(OSError):  # on a read-only state folder the file stays until a load can remove it
                remove_card(file_session)
            continue
        if not alive and card.get("state") != "offline":
            card = dict(card, state="offline", since=at, question=None)
            # the strip line sits inside the try, so it is added only after the card is stored offline
            try:
                if card_path(session):
                    write(card_path(session), card)
                if notice:
                    add_strip("◌", f"{card.get('name')} went offline", chat=card.get("name"), at=at)
            except OSError:  # on a read-only state folder the board still shows the card offline
                pass
        cards[session] = dict(card, **{"from": "hook"})
    for session, row in by_session.items():
        if session and session not in cards:
            cards[session] = card_for_row(row, here)
    ledgers = task_ledgers()
    prune_ledgers(cards, at, ledgers)
    for session, card in cards.items():
        tasks = [] if card["machine"] != here else ordered(ledgers.get(safe(session), (None, []))[1])
        if card["state"] == "needs_you":
            tasks = [dict(task, state="needs_you") if task.get("state") == "working" else task for task in tasks]
        card["tasks"] = tasks
        card["age"] = None if card.get("since") is None else at - card["since"]
        card["unread"] = unread_of(card["name"], unread)
    ordered_cards = sorted(cards.values(), key=lambda card: (
        STATES.index(card["state"]), card["age"] if card["age"] is not None else float("inf"), card["name"]))
    counters = {state: sum(1 for card in ordered_cards if card["state"] == state) for state in STATES}
    counters["failed"] = failed_checks()
    counters["unread"] = unread_for_user(unread, [card["name"] for card in ordered_cards])
    strip = [{"mark": "!", "text": f"{card['name']} asks", "why": now_text(card, words=False), "time": card["age"],
              "buttons": ["open"], "chat": card["name"]} for card in ordered_cards if card["state"] == "needs_you"]
    strip += [dict(line, time=at - line.get("time", at), buttons=[]) for line in reversed(kept_strip(at))]
    events = schedule_events(flags)
    jobs = schedule_rows(flags, events)
    columns = []
    for state in COLUMNS:
        tasks = [dict(task, chat=card["name"]) for card in ordered_cards for task in card["tasks"]
                 if task_mark(task) == state and not ended_long_ago(task, at)]
        tasks += jobs if state == "needs_you" else []
        columns.append({"state": state, "tasks": [column_entry(task) for task in tasks]})
    for card in ordered_cards:
        card["shown_tasks"] = [task for task in card["tasks"]
                               if not ended_long_ago(task, at)]
    return {"time": at, "machine": here, "cards": ordered_cards, "counters": counters, "strip": strip[:STRIP_LINES],
            "columns": columns, "ended": ended_chats(cards, at, here, ledgers), "schedule": jobs,
            "paced": paced_jobs(events), "alarms_blocked": blocked_alarms(),
            "listing_age": max(0, time.time() - listing_time), **orders_entry(flags, at)}


def orders_entry(flags, at):
    """{"orders": {waiting, oldest, read_at, line}} from the lost-orders store while its switch is on, else {}. It
    reads the store the read keeps, and not the check, so it is right even when the check never runs."""
    try:
        if flags is None:
            from . import resolve  # only a caller without the flags pays for resolving them
            flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
        if not mail.runs(flags, ORDERS_FLAG):
            return {}
        store = read(files.state_path(ORDERS_STORE))
    except Exception:  # noqa: BLE001  a broken setup or store never costs the board
        return {}
    store = store if isinstance(store, dict) else {}
    messages = store.get("messages") if isinstance(store.get("messages"), dict) else {}
    times = [entry.get("time") for entry in messages.values() if isinstance(entry, dict) and is_number(entry.get("time"))]
    oldest = min(times) if times else None
    read_at = (store.get("read") or {}).get("ended") if isinstance(store.get("read"), dict) else None
    line = (f"{len(messages)} messages with no result, oldest {since(at - oldest)}" if messages
            else "no message without a result")
    return {"orders": {"waiting": len(messages), "oldest": oldest, "read_at": read_at if is_number(read_at) else None,
                       "line": line}}


def chat_runs(record, row, here):
    """Whether a chat's process runs, from hub's record of it, else from its listing row, else None."""
    if record is not None:
        return is_pid(record.get("pid")) and sessions.is_alive(record)
    return card_for_row(row, here)["state"] != "offline" if row is not None else None


def chats_ended(found):
    """Which of the sessions are chats that ended. It reads state files only, and starts no chat listing."""
    cards, rows, here = card_files(), (kept_listing() or {"rows": []})["rows"], machine()
    by_session = {clean(row.get("sessionId"), 80): row for row in rows if isinstance(row, dict)}

    def ended(session):
        runs = chat_runs(record_of(session), by_session.get(session), here)
        return runs is False or (runs is None and cards.get(session, {"state": "offline"})["state"] == "offline")
    return {session for session in found if ended(session)}


def ended_chats(cards, at, here, marked):
    """The chats whose ledger has rows but which have no card, because they exited or their offline card left.
    A chat shows while it has an open row or a row that ended less than a day ago, so no row leaves unseen.
    Each one has its name, its rows and the rows the board shows, sorted by name."""
    on_board = {safe(session) for session in cards}
    ledgers = [(session, data) for session, data in read_folder(TASKS) if session in marked]
    titles = found_titles()
    known = len(titles)
    found = []
    asked = cleanup_asked(at)
    for session, data in ledgers:
        if session in on_board:
            continue
        tasks = [dict(task, cleanup=True) if task["text"] in asked.get(session, ()) and is_open(task) else task
                 for task in ordered(marked[session][1])]
        shown = [task for task in tasks if not ended_long_ago(task, at)]
        if shown:
            found.append({"session": session, "name": ended_name(session, data, titles), "machine": here,
                          "state": "ended", "tasks": tasks, "shown_tasks": shown})
    if len(titles) > known:
        keep_titles(titles, {safe(session) for session, _ in ledgers})
    return sorted(found, key=lambda chat: (chat["name"].lower(), chat["session"]))


def cleanup_asked(at):
    """{session: {row, ...}} of the ended chats' roadmap steps that the coordinator's cleanup asked the user about
    and that wait for their next question, from the roadmap part's state file."""
    last = read(files.state_path("coordinator_roadmap.json"))
    cleanup = last.get("cleanup") if isinstance(last, dict) and isinstance(last.get("cleanup"), dict) else {}
    return {session: {row for row in entry["rows"] if isinstance(row, str)} for session, entry in cleanup.items()
            if isinstance(entry, dict) and isinstance(entry.get("until"), (int, float)) and entry["until"] > at
            and isinstance(entry.get("rows"), list)}


def ended_long_ago(task, at):
    """Whether the row ended more than DONE_HOURS ago, so the board no longer shows it."""
    return not is_open(task) and at - task.get("time", at) > DONE_HOURS * 3600


def column_entry(task):
    """A task in a column. A task that closed on its own also carries why, a waiting row its question and options,
    a dropped or answered row its state and answer, a proposed job's row the job's id, a row with a source that
    source and, once the reply watch settled it, what settled it, and a row with a calendar event hub made for it
    that event's id."""
    entry = {"text": task["text"], "chat": task["chat"], "from": task.get("from", "hub")}
    entry.update({"job": task["job"]} if "job" in task else {})
    kept = {key: task[key] for key in WAITING_KEYS if key in task}
    ended = {"state": task["state"]} if task.get("state") in ("dropped", "answered") else {}
    found = {key: task[key] for key in ("source", "settled", "event") if task.get(key)}
    return {**entry, **kept, **ended, **({"closed": task["closed"]} if task.get("closed") else {}), **found}


def last_checks():
    """(failed, end): the failed checks of the doctor's last run and when they stop counting, in epoch seconds.
    (0, None) when none failed, the doctor never ran, its result is too old or its file is broken."""
    last = read(files.state_path(DOCTOR_LAST))
    failed, ran_at = (last.get("failed"), last.get("time")) if isinstance(last, dict) else (None, None)
    if not isinstance(failed, int) or isinstance(failed, bool) or failed <= 0 or not isinstance(ran_at, (int, float)):
        return 0, None
    now_seconds = clock.epoch()
    if not now_seconds - CHECKS_HOURS * 3600 < ran_at <= now_seconds:
        return 0, None
    return failed, ran_at + CHECKS_HOURS * 3600


def failed_checks():
    return last_checks()[0]


def own_session():
    """The session of the chat this process runs in, from its parent processes, or None.

    The mod and a chat's commands run as children of the chat's process, which
    hub's session record names.
    """
    records = [record for _, record in read_folder(sessions.FOLDER)
               if isinstance(record.get("session"), str) and is_pid(record.get("pid"))]
    private = private_chats.read_all()
    pid = os.getppid()
    for _ in range(32):
        info = sessions.process_info(pid) if private else None
        # A private chat has no session record, so its own record is checked first. A command in its shell then
        # never resolves to the chat that started it.
        private_id = private_chats.id_naming_process(private, pid, info["start"]) if info else None
        if private_id:
            return private_id
        for record in records:
            if record["pid"] == pid and sessions.alive(pid, record.get("start")):
                return record["session"]
        info = info or sessions.process_info(pid)
        if not info or info["ppid"] <= 1:
            return None
        pid = info["ppid"]
    return None


SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def calling_chat():
    """The session of the chat that runs the step: Claude Code's variable in a tool call, else its parent process.

    An agent's tool call carries its main chat's session, so the id never names the agent."""
    found = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    return found if SESSION_ID.fullmatch(found) else own_session()


# the band

def count_text(count):
    return str(count) if count < 100 else "99+"


def band_zone(data, viewer=None):
    """The band's chats zone, for the chat `viewer`, which never sees itself.

    The mod shows "full" when it fits, else as many "entries" as fit plus +N,
    else "folded", where a chat that needs the user keeps its name and the rest
    fold to counters. Each entry is one chat with its width in cells and whether
    it asks, so +N never hides a chat that asks. The chats that ask come first,
    in the card order. The question is the first other chat that needs the user,
    with its line's width in cells, so the mod need not count them itself.
    Returns None when no other chat is on the board.
    """
    others = [card for card in data["cards"] if card["session"] != viewer]
    if not others:
        return None
    table = icons()
    entries = []
    for card in others:
        entry = f"{glyph(card['state'], table=table)} {card['name']}"
        tasks = card.get("shown_tasks", [])
        if card["state"] == "busy" and tasks:
            entry += f" {sum(1 for task in tasks if task.get('state') == 'done' and not task.get('closed'))}/{len(tasks)}"
        entries.append({"text": entry, "cells": cells(entry), "asks": card["state"] == "needs_you"})
    folded =[f"{glyph('needs_you', table=table)} {card['name']}" for card in others if card["state"] == "needs_you"]
    for state in ("busy", "idle", "offline"):
        count = sum(1 for card in others if card["state"] == state)
        if count:
            folded.append(f"{glyph(state, table=table)}{count_text(count)}")
    full, folded = "  ".join(entry["text"] for entry in entries), " ".join(folded)
    asking = next((card for card in others if card["state"] == "needs_you"), None)
    line = None if asking is None else \
        f"{glyph('needs_you', table=table)} {asking['name']} asks  {now_text(asking, words=False)}"
    question = None if asking is None else {
        "chat": asking["name"], "session": asking["session"], "line": line, "cells": cells(line)}
    return {"full": full, "full_cells": cells(full), "folded": folded, "folded_cells": cells(folded),
            "entries": entries, "question": question}


# the band's task rows

BAND_TASK_ROWS = 4  # the band shows this many task rows, then a line that counts the open rows that did not fit
BAND_TASK_ORDER = ("needs_you", "working", "queued", "done")
# The parts of that line, in band_more.md, one per open state, in the band's order
MORE_PARTS = (("needs_you", "waits_one", "waits_many"), ("working", "running", "running"),
              ("queued", "queued", "queued"))
BAND_WORDS = {"needs_you": "waits on you", "working": "running", "queued": "queued", "done": "done"}


def next_task(card):
    """The chat's first queued task, which comes after the one it works on."""
    return next((task["text"] for task in card.get("shown_tasks", []) if task.get("state") == "queued"), None)


def band_task_line(task, card, table):
    """One todo line, such as "● fix the login test · SETUP · running · next: run the tests". A question that needs a
    look before its turn says why."""
    following = next_task(card) if task["state"] in ("working", "needs_you") else None
    words = [f"{glyph(task_mark(task), table=table)} {task_label(task)}", card["name"]]
    words += [] if task.get("closed") else [BAND_WORDS[task["state"]]]
    words += [reason for reason in [look_reason(task) if task["state"] == "needs_you" else ""] if reason]
    return " · ".join(words + ([f"next: {following}"] if following else []))


def band_tasks(data):
    """The band's task rows from every chat on the board.

    The tasks that wait on the user come first, then the running ones, the queue and the done ones. Later rows
    never show, and neither does a waiting row put off to a later time until that time. A chat that ended adds
    only its waiting rows, after the live chats' ones, and names no next task. The jobs that wait for the user's
    Add come after those, each under the chat it would run in. Blocked alarms stay on the alarm row. At most
    BAND_TASK_ROWS rows, plus the count of the open rows that did not fit, so a done row never counts, and the line
    that names them by state (band_more_line). The self-paced jobs then share one summary row (paced_row), which
    that count leaves out. None when nothing has a row.
    """
    table = icons()
    at = data.get("time") if is_number(data.get("time")) else now()
    shown = [(card, [task for task in card.get("shown_tasks", []) if not needs_you.put_off(task, at)])
             for card in data["cards"]]
    found = [(task, card) for state in BAND_TASK_ORDER for card, tasks in shown
             for task in tasks if task.get("state") == state]
    waiting = sum(1 for task, _ in found if task.get("state") == "needs_you")
    ended = [(task, dict(chat, shown_tasks=[])) for chat in data.get("ended", [])
             for task in chat["shown_tasks"] if task.get("state") == "needs_you" and not needs_you.put_off(task, at)]
    jobs = [(task, {"name": task["chat"], "shown_tasks": []}) for task in data.get("schedule", [])]
    found = found[:waiting] + ended + jobs + found[waiting:]
    summary = paced_row(data.get("paced") or [])
    if not found and summary is None:
        return None
    lines = [(band_task_line(task, card, table), task["state"]) for task, card in found[:BAND_TASK_ROWS]]
    lines += [] if summary is None else [(summary, "queued")]
    rows = [{"line": line, "cells": cells(line), "state": state} for line, state in lines]
    hidden = collections.Counter(task["state"] for task, _ in found[BAND_TASK_ROWS:] if is_open(task))
    return {"rows": rows, "more": sum(hidden.values()), "more_line": band_more_line(hidden)}


def band_more_line(hidden):
    """The band's line for the open rows that did not fit, such as "+2 wait on you, +20 queued · /hub board tasks",
    from their count per state. Each state with rows adds a part, and None when no row is hidden. The text is read
    unguarded, as part_text reads it, so a broken table fails loudly and never hides the rows that wait on the
    user."""
    words = dict(line.split("=", 1) for line in part_text(BAND_MORE).splitlines())
    parts = [words[one if hidden.get(state) == 1 else many].format(count=hidden[state])
             for state, one, many in MORE_PARTS if hidden.get(state)]
    return ", ".join(parts) + " · " + words["where"] if parts else None


def paced_row(paced):
    """One line for all the self-paced jobs, which counts them and names the soonest one, its chat, its next time,
    its gap and the reason for it. None when no such job runs, or when the text can not be read."""
    if not paced:
        return None
    soonest = paced[0]
    try:
        return schedule.table_text(PACED_TEXT, "one" if len(paced) == 1 else "many", count=len(paced),
                                   title=soonest["title"], target=soonest["chat"], next=soonest["next"],
                                   every=soonest["every"], why=soonest["why"])
    except (OSError, KeyError, ValueError, IndexError):
        return None


# words and glyphs

def glyph(key, plain=False, table=None):
    icon = (table or icons())[ICON_OF.get(key, key)]
    return icon["plain"] if plain else icon["glyph"]


def counter_line(counters, plain=False):
    table = icons()
    keys = ["needs_you", "unread", "failed", "busy", "idle", "offline"]
    shown = [(key, counters.get(key, 0)) for key in keys if counters.get(key, 0)]
    if plain:
        return ", ".join(f"{WORDS.get(key, glyph(key, True, table))} {count}" for key, count in shown)
    return " ".join(f"{glyph(key, table=table)}{count_text(count)}" for key, count in shown)


def unread_mark(count, plain=False, table=None):
    """A card's unread notes after its name, such as " ✉1", or nothing at 0."""
    if not count:
        return ""
    return f" {WORDS['unread']} {count}" if plain else f" {glyph('unread', table=table)}{count_text(count)}"


def now_text(card, words=True):
    """The now row: the waiting question, else the working task, else the last one."""
    tasks = card.get("tasks", [])
    if card["state"] == "needs_you":
        question = card.get("question") or "for your yes"
        question = question[:1].lower() + question[1:]
        return ("asks " if words else "") + question
    if card["state"] == "busy":
        working = next((task["text"] for task in tasks if task.get("state") == "working"), None)
        return "now " + (working or "working")
    if card["state"] == "idle":
        last = next((task_label(task) for task in reversed(tasks) if task.get("state") in ("done", "working")), None)
        return "last " + last if last else "idle"
    return "offline"


def task_row(card, plain=False):
    if card["machine"] != machine():
        return REMOTE_TASKS
    tasks = card.get("shown_tasks", card.get("tasks", []))
    if not tasks:
        return "no tasks yet"
    table = icons()
    return "  ".join(f"{glyph(task_mark(task), plain, table)} {task_label(task)}" for task in tasks)


def render(data, plain=False, every=False):
    """/hub board as text: header, strip, title line, cards and next line.

    The cards fill at most BODY_LINES lines. One more line then counts the rest
    and names the command that shows them. every=True shows every card.
    """
    table = icons()
    dot = " - " if plain else " · "
    clock = "for " if plain else table["time"]["glyph"] + " "
    lines = [dot.join(part for part in ("hub", data["machine"], counter_line(data["counters"], plain)) if part)]
    for index, line in enumerate(data["strip"]):
        mark = {"!": "needs_you", "◌": "offline"}.get(line["mark"], line["mark"])
        mark = WORDS.get(mark, mark) if plain else line["mark"]
        time_text = f"  {clock}{since(line['time'])}" if line.get("time") is not None else ""
        lines.append(f"{'CHANGES  ' if index == 0 else '         '}{mark} {line['text']}  {line['why']}{time_text}"
                     .rstrip())
    cards = data["cards"]
    counts = data["counters"]
    summary = ", ".join(f"{counts[state]} {WORDS[state]}" for state in ("needs_you", "busy") if counts[state])
    lines.append(f"chats{dot}{len(cards)} chats" + (f", {summary}" if summary else ""))
    if not cards:
        lines.append(EMPTY)
    shown = len(cards) if every else BODY_LINES // CARD_LINES
    lefts = []
    for card in cards[:shown]:
        name = card["name"] + (f"{dot}{card['machine']}" if card["machine"] != data["machine"] else "")
        lefts.append(f"{glyph(card['state'], plain, table)} {name}{unread_mark(card.get('unread', 0), plain, table)}")
    width = max([cells(left) for left in lefts] + [0]) + 2
    for card, left in zip(cards, lefts):
        title = f"{pad(left, width)}{WORDS[card['state']]:<11}"
        if card.get("age") is not None:
            title += f"{clock}{since(card['age'])}"
        lines += [title.rstrip(), "  " + now_text(card), "  " + task_row(card, plain)]
    if len(cards) > shown:
        lines.append(f"{len(cards) - shown} more chats. /hub board --all shows every chat.")
    lines += [f"{glyph('needs_you', plain, table)} {job['text']}{dot}{job['chat']}" for job in data.get("schedule", [])]
    lines += render_ended(data.get("ended", []), plain, every, dot, table)
    lines += [line for line in [alarm_count_line(data)] if line]
    lines.append(f"next: /hub board tasks{dot}/hub board show <chat>")
    return "\n".join(lines) + "\n"


def render_ended(chats, plain, every, dot, table):
    """The "chat ended" part of /hub board: each chat that ended with its rows, at most ENDED_SHOWN of them."""
    if not chats:
        return []
    shown = len(chats) if every else ENDED_SHOWN
    lines = [f"{WORDS['ended']}{dot}{len(chats)} chats"]
    for chat in chats[:shown]:
        lines += [("" if plain else glyph("ended", table=table) + " ") + chat["name"], "  " + task_row(chat, plain)]
    if len(chats) > shown:
        lines.append(f"{len(chats) - shown} more chats. /hub board --all shows every chat.")
    return lines


def render_tasks(data, plain=False):
    table = icons()
    lines = []
    for column in data["columns"]:
        lines.append(f"{glyph(column['state'], plain, table)} {WORDS[column['state']]} {len(column['tasks'])}")
        lines += [f"  {task_label(task):<19} {task['chat']}" for task in column["tasks"]]
    rows = [(task, chat) for chat in data.get("ended", []) for task in chat["shown_tasks"]]
    if rows:
        lines.append(f"{glyph('ended', plain, table)} {WORDS['ended']} {len(rows)}")
        lines += [f"  {glyph(task_mark(task), plain, table)} {task_label(task):<19} {chat['name']}"
                  for task, chat in rows]
    lines += [line for line in [alarm_count_line(data)] if line]
    return "\n".join(lines) + "\n"


# the table that ends the coordinator's replies

TABLE_HEAD = ["| | Now |", "|---|---|"]
TABLE_EMPTY = "Nothing waits on you"
NO_DUE = "9999-12-31"  # sorts a row with no due day after every row with one


def held_up(ledgers):
    """{(session, name): [(session, step)]}: for each row, the queued steps that wait for it. A step that runs, a
    later row and another question are left out, as the free steps' line leaves questions out. A waiting row named
    here holds up work, so it goes to the user as a dialog at once."""
    held = {}
    for session, tasks in ledgers.items():
        for task in tasks:
            if task["state"] == "queued":
                for link in (task.get("waits") or {}).get("left", []):
                    held.setdefault((link["session"], link["text"]), []).append((session, task["text"]))
    return held


def table_cell(text):
    """A cell's text, made so it cannot break the table. Each | is escaped, with any backslash before it doubled so
    the escape still counts, and each line break or run of spaces becomes one space."""
    return " ".join(re.sub(r"(\\*)\|", lambda match: match.group(1) * 2 + "\\|", str(text)).split())


def is_question(task, at):
    """Whether the row is a question that waits on the user now. A working row that shows as waiting because its
    chat has a prompt open is not one, and neither is a row put off until later."""
    return task.get("state") == "needs_you" and bool(task.get("question")) and not needs_you.put_off(task, at)


def recommended_label(task):
    """The option the table shows: an approval's yes, else the one whose label says recommended, else the first."""
    options = task.get("options") or []
    labels = [option["label"] for option in options]
    yes = needs_you.yes_options(options) if task.get("kind") == "approval" else []
    marked = [label for label in labels if needs_you.RECOMMENDED.search(needs_you.plain(label))]
    return next(iter(yes + marked + labels), None)


def option_named(task, label):
    return next((option for option in task.get("options") or [] if option["label"] == label), {})


def due_word(task):
    """" (Fri)" for a row due on a Friday, or ""."""
    return f" ({time.strftime('%a', time.strptime(task['due'], '%Y-%m-%d'))})" if task.get("due") else ""


def question_lines(task, steps, arrow):
    """A waiting row's three lines: its name with its due day, what it asks, and what its recommended answer does,
    with each step it holds up."""
    label = recommended_label(task)
    leads = option_named(task, label).get("leads")
    answer = f'"{label}"' + (f" {leads}" if leads else "") + "".join(f', then "{step}" runs' for step in steps)
    return [f"**{task['text']}**{due_word(task)}", arrow + task["question"], *([arrow + answer] if label else [])]


def state_line(tasks, waits):
    """What the chat does now, such as "running: sand the door". A chat that waits on the user names only its running
    task, and any other chat its first running or queued row, else its last done one. None when it has none."""
    def found(state):
        return [task for task in tasks if (task.get("state") == state or state == "working" and
                                           task.get("state") == "needs_you" and not task.get("question"))
                and not task.get("closed")]
    states = ("working",) if waits else ("working", "queued", "done")
    shown = [(state, found(state)) for state in states if found(state)]
    if not shown:
        return None
    state, rows = shown[0]
    return f"{BAND_WORDS[state]}: {(rows[-1] if state == 'done' else rows[0])['text']}"


def table_topics(data, at):
    """Each chat the table shows, with its name, whether it ended, its waiting rows, the jobs that wait for Add
    under it and its state line, in the band's order: the chats on the board, the ended ones, then any other chat a
    job would run in. A chat with no waiting row, no job and no state line is left out, such as one whose rows were
    all answered or dropped."""
    chats = [(chat, False) for chat in data["cards"]] + [(chat, True) for chat in data.get("ended", [])]
    topics = [{"name": chat["name"], "session": safe(chat["session"]), "ended": ended,
               "rows": [task for task in chat.get("shown_tasks", []) if is_question(task, at)],
               "tasks": chat.get("shown_tasks", []), "jobs": [], "position": position}
              for position, (chat, ended) in enumerate(chats)]
    for job in data.get("schedule", []):
        home = next((topic for topic in topics if sessions.same_name(topic["name"], job["chat"])), None)
        if home is None:
            home = {"name": job["chat"], "session": "", "ended": False, "rows": [], "tasks": [], "jobs": [],
                    "position": len(topics)}
            topics.append(home)
        home["jobs"].append(job)
    shown = [dict(topic, state=state_line(topic["tasks"], topic["rows"] or topic["jobs"])) for topic in topics]
    return [topic for topic in shown if topic["rows"] or topic["jobs"] or topic["state"]]


def table_order(topics, held, at):
    """The topics with their waiting rows sorted, the rows that hold up work first, then the soonest due day, then
    the oldest. The topics that wait on the user come first, sorted by their first row's first two keys, and each
    keeps its place in the band's order on a tie."""
    def row_key(topic, task):
        return ((topic["session"], task["text"]) not in held, task.get("due") or NO_DUE,
                needs_you.waiting_since(task, at))
    sorted_topics = [dict(topic, rows=sorted(topic["rows"], key=lambda task: row_key(topic, task)))
                     for topic in topics]
    waiting = [topic for topic in sorted_topics if topic["rows"] or topic["jobs"]]
    first_key = {id(topic): row_key(topic, topic["rows"][0])[:2] if topic["rows"] else (True, NO_DUE)
                 for topic in waiting}
    return sorted(waiting, key=lambda topic: (first_key[id(topic)], topic["position"])) + \
        [topic for topic in sorted_topics if not (topic["rows"] or topic["jobs"])]


def topic_lines(topic, held, arrow):
    """The second cells of one chat's lines: its name, chat ended, each waiting row, each job and its state."""
    steps = {task["text"]: [step for _, step in held.get((topic["session"], task["text"]), [])]
             for task in topic["rows"]}
    return [f"**{topic['name']}**", *(["chat ended"] if topic["ended"] else []),
            *[line for task in topic["rows"] for line in question_lines(task, steps[task["text"]], arrow)],
            *[job["text"] for job in topic["jobs"]], *([topic["state"]] if topic["state"] else [])]


def offer_text(topic, task):
    """An offer's text under the table, whole and with its line breaks, in a code block no backtick in it can end,
    or None when the row is no offer."""
    option = option_named(task, recommended_label(task))
    preview = option.get("preview") or next((option["preview"] for option in task.get("options") or []
                                             if option.get("preview")), None)
    if task.get("kind") != "approval" or not preview:
        return None
    text = without_hidden(preview)
    fence = "`" * max([3] + [len(run) + 1 for run in re.findall(r"`+", text)])
    return f"{topic['name']}'s text for {task['text']}, word for word:\n\n{fence}\n{text}\n{fence}"


def render_table(data, plain=False):
    """The board as the markdown table that ends the coordinator's replies to the user. Each line's first cell is
    left empty for the topic's badge, which the coordinator adds, since the board does not know topics. Under the
    table comes each offer's text whole. With plain, the lines under a row's name start with "->" instead of
    "↳"."""
    at = data.get("time") if is_number(data.get("time")) else now()
    arrow = "-> " if plain else "↳ "
    ledgers = {safe(chat["session"]): chat.get("tasks", []) for chat in data["cards"] + data.get("ended", [])}
    held = held_up(ledgers)
    topics = table_order(table_topics(data, at), held, at)
    if not topics:
        return TABLE_EMPTY + "\n"
    lines = TABLE_HEAD + [f"| | {table_cell(cell)} |" for topic in topics for cell in topic_lines(topic, held, arrow)]
    offers = [text for topic in topics for task in topic["rows"] for text in [offer_text(topic, task)] if text]
    return "\n\n".join(["\n".join(lines), *offers]) + "\n"


def live_name(session):
    """The chat's title, else the name on its board card, or "" when hub holds neither."""
    record = record_of(session) or {}
    card = read(card_path(session)) if card_path(session) else None
    name = record.get("title") or (card.get("name") if isinstance(card, dict) else None)
    return clean(name, cell_limit=NAME_CELLS)


def chat_name(session):
    """The chat's name: its title or card name, else for a chat that ended the name ended_name gives it, else
    "a chat"."""
    path = ledger_path(session)
    data = read(path) if path else None
    return live_name(session) or (ended_name(session, data) if isinstance(data, dict) else "") or "a chat"


def render_show(data, name, plain=False):
    """One chat and its rows, also a chat that ended, or None when no chat of that name or session is found."""
    card = next((card for card in data["cards"] + data.get("ended", []) if sessions.same_name(card["name"], name)
                 or card["session"] == name), None)
    if card is None:
        return None
    table = icons()
    lines = [f"{glyph(card['state'], plain, table)} {card['name']}  {WORDS[card['state']]}"]
    lines += [] if card["state"] == "ended" else ["  " + now_text(card)]
    lines += [f"  {glyph(task_mark(task), plain, table)} {shown_label(task)}" for task in card["tasks"]]
    return "\n".join(lines) + "\n"


def shown_label(task):
    """A row's label in one chat's view, which also says when the chat checked the row and it has not moved since."""
    checked = task.get("checked")
    if not checked or checked["at"] < task["time"]:
        return task_label(task)
    return part_text(CHECKED_MARKER).format(task=task_label(task), why=checked["why"])


def plain_wanted(argv_plain=False):
    if argv_plain or os.environ.get("TERM") == "dumb":
        return True
    locale = os.environ.get("LC_ALL") or os.environ.get("LC_CTYPE") or os.environ.get("LANG") or ""
    return bool(locale) and "utf-8" not in locale.lower() and "utf8" not in locale.lower()

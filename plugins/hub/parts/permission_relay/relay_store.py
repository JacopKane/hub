"""The permission relay's records, shared by its hook handler and its command.

A record is one file <state>/relay/waiting/<id>.json for one permission
prompt in one chat, or for the auto mode blocks of one tool in one chat. A
new block of that tool raises the record's count and replaces its preview
with the newest call, whatever the input or the agent. It keeps a cleaned
one-line preview and a hash of the tool input, never the input itself. The
relay folder and its waiting folder are 0700 and every file in them is 0600.

A block waits for the user only once its chat has stopped on it. "stopped_at"
is when the chat's turn ended with no agent of it at work, and it goes when
the chat works again. "refusals" has each blocked call, whose "went_on" says
that its thread took another step after it. A call that auto mode gave no
verdict on never opens a dialog, since Claude Code tells the chat to send it
again. A call that never ran before its chat stopped, and that opens no
dialog, gets one line in the coordinator (untold).

holds.json lists the chats and tools the user kept blocked. A hold lasts
while that chat runs as the same process, or until the user types /hub
relay. Blocks under a hold are still recorded and counted, but the
coordinator shows no dialog for them.

Each record is signed with an HMAC key that hub keeps in <state>/relay/key.
A file that is not a regular file, whose name is not its id, or whose
signature does not match is removed and never shown. A chat can read that
key, because no guard keeps tool calls out of the relay folder. So the
signature stops stray and damaged files, not a chat that sets out to forge a
record. A record whose chat ended, or whose chat is now another process, is
removed too.

All changes happen under one lock in the relay folder. At most 20 records
are kept for one chat and 200 in all, and the oldest go first.
"""
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import time
import unicodedata

from hub import files, sessions

PART = "permission_relay"
FOLDER = "relay"
WAITING = os.path.join(FOLDER, "waiting")
LOCK = os.path.join(FOLDER, "lock")
KEY = os.path.join(FOLDER, "key")
OWNER = os.path.join(FOLDER, "owner.json")
MARKS = os.path.join(FOLDER, "marks.json")
HOLDS = os.path.join(FOLDER, "holds.json")
PROMPT, BLOCK = "prompt", "block"
PER_CHAT, IN_ALL = 20, 200
PREVIEW_LIMIT = 2000
BLOCK_SECONDS = 3600
PROMPT_SECONDS = 12 * 3600
LATER_SECONDS = 30 * 60
PER_BLOCK = 10
# How long a chat must have stopped on a block before its dialog shows. A stop hook or a message that waits
# can start the chat again at once, and its first call takes a while.
SETTLE_SECONDS = 30
# The reasons of a denial without a verdict, as Claude Code's hook documentation gives them.
NO_VERDICT = ("Classifier unavailable", "Auto mode could not evaluate this action")
# The background tasks that mean an agent of the chat still works.
AGENT_TASKS = ("subagent", "workflow")
# Calls that start an agent or hand back its report. They are no work after a block.
REPORT_TOOLS = ("Agent", "Task", "SubagentHandback")
# The input fields that say how to run a call and not what it does.
HOW_TO_RUN = ("description", "timeout", "run_in_background")
# The tools those fields belong to. In another tool, such as one that writes an issue, a description is the content.
COMMAND_TOOLS = ("Bash", "Monitor")
ID = re.compile(r"[0-9a-f]{16}\Z")
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]"  # CSI, such as a colour or a cleared screen
                  r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"  # OSC, such as a window title, to BEL or ST
                  r"|\x1b[ -/]*[0-~]?")  # any other escape
SPACES = re.compile(r"\s+")
# The rule auto mode names at the start of its reason, such as "[Self-Modification]".
RULE = re.compile(r"\[[A-Z][A-Za-z-]*(?: [A-Za-z-]+){0,5}\]")


def folder():
    return files.state_path(FOLDER)


def waiting_folder():
    return files.state_path(WAITING)


def private_folders():
    """Make the relay folder and its waiting folder 0700, replacing a link or a file in their place."""
    for path in (folder(), waiting_folder()):
        if os.path.islink(path) or (os.path.lexists(path) and not os.path.isdir(path)):
            os.unlink(path)
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)


@contextlib.contextmanager
def store():
    """Hold the relay's lock, with its folders made private first."""
    private_folders()
    with files.locked(LOCK):
        yield


def now():
    """The time, or hub's fixed test clock when HUB_NOW is set."""
    try:
        return float(os.environ["HUB_NOW"])
    except (KeyError, ValueError):
        return time.time()


def seconds(name, default):
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value >= 0 else default


def block_seconds():
    return seconds("HUB_RELAY_BLOCK_SECONDS", BLOCK_SECONDS)


def prompt_seconds():
    return seconds("HUB_RELAY_PROMPT_SECONDS", PROMPT_SECONDS)


# text

def clean(text, limit=PREVIEW_LIMIT):
    """One line of printable text, at most limit characters, cut with three dots.

    Escape codes go, tabs, line breaks and every other space become one
    space, control and format characters (such as bidi marks and zero-width
    characters) are dropped, and a double quote becomes a single one, so the
    text can not end a quoted part of a dialog.
    """
    text = ANSI.sub("", str(text))
    kept = []
    for character in text:
        category = unicodedata.category(character)
        if character.isspace() or category in ("Zl", "Zp", "Zs"):
            kept.append(" ")
        elif category in ("Cc", "Cf", "Cs", "Co", "Cn"):
            continue
        else:
            kept.append("'" if character == '"' else character)
    text = SPACES.sub(" ", "".join(kept)).strip()
    if limit <= 0:
        return ""
    if len(text) > limit:
        text = text[:max(limit - 3, 0)].rstrip() + "..."
    return text[:limit]


def preview(tool_input):
    """The part of a tool's input a person needs to see: the command, the path, the address, or all of it."""
    if not isinstance(tool_input, dict):
        return clean(json.dumps(tool_input, ensure_ascii=False, sort_keys=True, default=str))
    for name in ("command", "file_path", "notebook_path", "url"):
        if isinstance(tool_input.get(name), str) and tool_input[name].strip():
            return clean(tool_input[name])
    return clean(json.dumps(tool_input, ensure_ascii=False, sort_keys=True, default=str))


def call_hash(tool, tool_input):
    """A hash of the call. A command's leaves out the fields that only say how to run it, so a repeat with another
    description is the same call."""
    if tool in COMMAND_TOOLS and isinstance(tool_input, dict):
        tool_input = {name: value for name, value in tool_input.items() if name not in HOW_TO_RUN}
    return input_hash(tool_input)


def input_hash(tool_input):
    raw = json.dumps(tool_input, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()


# signing

def key():
    """The relay's own signing key, made once. A link or a short file in its place gets a new key."""
    path = files.state_path(KEY)
    try:
        info = os.lstat(path)
        if stat.S_ISREG(info.st_mode):
            with open(path, "rb") as handle:
                data = handle.read()
            if len(data) == 32:
                return data
        os.unlink(path)
    except FileNotFoundError:
        pass
    data = secrets.token_bytes(32)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
    return data


def signature(record, secret):
    body = {name: value for name, value in record.items() if name != "sig"}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True).encode()
    return hmac.new(secret, raw, hashlib.sha256).hexdigest()


def record_path(record_id):
    return os.path.join(waiting_folder(), record_id + ".json")


def read_valid(name, secret):
    """The record in this file of the waiting folder, or None. Never follows a link."""
    path = os.path.join(waiting_folder(), name)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or not name.endswith(".json"):
        return None
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not ID.match(record["id"]) \
            or name != record["id"] + ".json" or not isinstance(record.get("sig"), str) \
            or not hmac.compare_digest(record["sig"], signature(record, secret)):
        return None
    return record


def remove(name):
    with contextlib.suppress(FileNotFoundError, IsADirectoryError, PermissionError):
        os.unlink(os.path.join(waiting_folder(), name))


def chat_is_back(record):
    """Whether the chat that opened the prompt still runs as the same process."""
    data = sessions.record(record.get("session"))
    return bool(data) and sessions.is_alive(data) and data.get("pid") == record.get("pid") \
        and data.get("start") == record.get("start")


def too_old(record, now):
    try:
        age = now - float(record.get("at"))
    except (TypeError, ValueError):
        return True
    is_block = record.get("kind") == BLOCK
    if is_block and any(not (refusal["told"] and refusal["went_on"]) for refusal in record.get("refusals") or []):
        # The hour starts when the chat stops, since its agents can work on for longer.
        is_block = record["stopped_at"] is not None
        age = now - record["stopped_at"] if is_block else age
    return age > (block_seconds() if is_block else prompt_seconds()) or age < -60


def all_records(secret, check_chats=False):
    """Every valid record, oldest first. Files that fail a check are removed. Call it under store()."""
    found = []
    moment = now()
    for name in sorted(os.listdir(waiting_folder())):
        if name.startswith(".hub-"):
            continue  # a write that is under way
        record = read_valid(name, secret)
        if record is None or too_old(record, moment) or (check_chats and not chat_is_back(record)):
            remove(name)
            continue
        found.append(record)
    found.sort(key=lambda record: (record.get("at", 0), record.get("seq", 0)))
    return found


# writing and clearing

def chat_record(hook_input):
    """hub's session record of the chat, made from this hook when the chat has none yet."""
    session = hook_input.get("session_id")
    data = sessions.record(session)
    if data is None:
        data = sessions.note("PermissionRequest", dict(hook_input, agent_id=None))
    return data or {}


def add(kind, hook_input, reason=""):
    """Keep one record for a prompt, or one for the blocks of a tool in a chat.

    The same prompt twice is kept once. Another block of the same tool in the
    same chat raises the count of its record and takes the newest preview.
    """
    session = str(hook_input.get("session_id") or "")
    if not session:
        return None
    tool_input = hook_input.get("tool_input")
    agent = str(hook_input.get("agent_id") or "")
    tool = clean(hook_input.get("tool_name") or "", 200)
    hashed = input_hash(tool_input)
    is_counted = 0 if no_verdict(reason) else 1
    fold = [session, tool, kind] if kind == BLOCK else [session, agent, tool, hashed, kind]
    dedupe = hashlib.sha256("\0".join(fold).encode()).hexdigest()[:16]
    chat = chat_record(hook_input)
    with store():
        secret = key()
        records = all_records(secret)
        same = next((record for record in records if record.get("key") == dedupe), None)
        if same is not None and kind != BLOCK:
            return None
        if same is not None:
            records.remove(same)
            record = dict(same, count=int(same.get("count") or 0) + is_counted)
        else:
            record = {"id": secrets.token_hex(8), "key": dedupe, "kind": kind, "session": session, "count": is_counted}
        record.update(agent=agent, tool=tool, input_hash=hashed, preview=preview(tool_input), pid=chat.get("pid"),
                      start=chat.get("start"), at=now(), seq=time.monotonic_ns())
        if kind == BLOCK:
            rule = RULE.match(str(reason))
            refusal = {"agent": agent, "call": call_hash(tool, tool_input), "preview": record["preview"],
                       "went_on": False, "agent_ended": False, "no_verdict": no_verdict(reason), "told": False,
                       "rule": rule.group() if rule else ""}
            others = []
            for other in record.get("refusals") or []:
                if (other["agent"], other["call"]) == (agent, refusal["call"]):
                    # A retry without a verdict leaves the refusal as it was. A refusal after one is news.
                    if refusal["no_verdict"]:
                        refusal.update(no_verdict=other["no_verdict"], rule=other["rule"])
                    refusal["told"] = other["told"] and refusal["no_verdict"] == other["no_verdict"]
                else:
                    others.append(other)
            record.update(reason=clean(reason), stopped_at=None, refusals=capped(others + [refusal]))
        save(record, secret)
        records.append(record)
        same_chat = [entry for entry in records if entry["session"] == session]
        for old in same_chat[:max(len(same_chat) - PER_CHAT, 0)]:
            remove(old["id"] + ".json")
            records.remove(old)
        for old in records[:max(len(records) - IN_ALL, 0)]:
            remove(old["id"] + ".json")
        return record


def save(record, secret):
    record["sig"] = signature(record, secret)
    files.write_json(record_path(record["id"]), record)


# whether the chat stopped on a block

def no_verdict(reason):
    """Whether auto mode refused the call only because it had no answer about it."""
    return str(reason).strip().startswith(NO_VERDICT)


def capped(refusals):
    """The newest PER_BLOCK refusals. The ones the coordinator was told about go first, then the others that hold up
    no thread, so they never push out one that does."""
    while len(refusals) > PER_BLOCK:
        past = [refusal for refusal in refusals if refusal["went_on"] or refusal["no_verdict"]]
        oldest = next((refusal for refusal in past if refusal["told"]), (past or refusals)[0])
        refusals = [refusal for refusal in refusals if refusal is not oldest]
    return refusals


def change_blocks(session, change):
    """Let change(record) edit each block of the session, and drop one with no refusal left. Call it under store()."""
    secret = key()
    for record in all_records(secret):
        if record["session"] == session and "refusals" in record:
            before = json.dumps(record, sort_keys=True)
            change(record)
            if not record["refusals"]:
                remove(record["id"] + ".json")
            elif json.dumps(record, sort_keys=True) != before:
                save(record, secret)


def call_ran(session, agent, tool, tool_input):
    """A call ran or failed, so its prompt and its refusals go, and its thread went on from its other refusals.

    The main thread takes over the refusals of a subagent that ended.
    """
    hashed, call = input_hash(tool_input), call_hash(tool, tool_input)
    is_report = tool in REPORT_TOOLS or bool(agent) and tool == "SendMessage"

    def change(record):
        record["stopped_at"] = None
        if record["tool"] == tool:
            record["refusals"] = [refusal for refusal in record["refusals"] if refusal["call"] != call]
        for refusal in record["refusals"]:
            is_own = refusal["agent"] == agent or not agent and refusal["agent_ended"]
            refusal["went_on"] = refusal["went_on"] or is_own and not is_report

    with store():
        for record in all_records(key()):
            if record["kind"] == PROMPT and record["session"] == session and record["agent"] == agent \
                    and record["tool"] == tool and record["input_hash"] == hashed:
                remove(record["id"] + ".json")
        change_blocks(session, change)


def turn_started(session):
    with store():
        change_blocks(session, lambda record: record.update(stopped_at=None))


def agent_ended(session, agent):
    def change(record):
        for refusal in record["refusals"]:
            refusal["agent_ended"] = refusal["agent_ended"] or refusal["agent"] == agent
    with store():
        change_blocks(session, change)


def turn_ended(session, background_tasks):
    """The main thread's turn ended. The chat has stopped only when no agent of it still works."""
    tasks = background_tasks if isinstance(background_tasks, list) else []
    if any(isinstance(task, dict) and task.get("type") in AGENT_TASKS for task in tasks):
        return

    def change(record):
        record["stopped_at"] = record["stopped_at"] or now()
        for refusal in record["refusals"]:
            refusal["agent_ended"] = True
    with store():
        change_blocks(session, change)


def has_stopped(record):
    """Whether the chat of this block stopped, and long enough ago that it will not go on by itself."""
    return record["stopped_at"] is not None \
        and now() - record["stopped_at"] >= seconds("HUB_RELAY_SETTLE_SECONDS", SETTLE_SECONDS)


def open_refusal(record):
    """The newest refusal that its thread did nothing after, or None. A call without a verdict is none."""
    return next((refusal for refusal in reversed(record["refusals"])
                 if not refusal["went_on"] and not refusal["no_verdict"]), None)


def untold(record):
    """The refusals the chat stopped without, which open no dialog and which the coordinator was not told."""
    if "refusals" not in record or not has_stopped(record):
        return []
    return [refusal for refusal in record["refusals"]
            if not refusal["told"] and (refusal["went_on"] or refusal["no_verdict"])]


def waits_for_user(record):
    """Whether a dialog may show: a prompt always, and a block once its chat has stopped on it.

    A block that an older hub recorded says nothing about that, so it shows as it did there.
    """
    if record["kind"] != BLOCK:
        return True
    if "refusals" not in record:
        return not no_verdict(record.get("reason") or "")
    return open_refusal(record) is not None and has_stopped(record)


def clear(session, keep=lambda record: False):
    """Remove the session's records for which keep says no."""
    with store():
        for record in all_records(key()):
            if record["session"] == session and not keep(record):
                remove(record["id"] + ".json")


# the coordinator's lock and marks

def read_own(name):
    """What one of the relay's own files holds, or None when it is missing, a link or damaged.

    None means no owner, no mark and no hold, so a damaged file can only make a dialog show again."""
    path = files.state_path(name)
    try:
        return files.read_json(path) if os.path.isfile(path) and not os.path.islink(path) else None
    except ValueError:
        return None


def take_owner(session):
    """Whether this session is the coordinator that holds the relay, taking it when nobody live holds it.

    Call it under store(). The session must have a live hub record.
    """
    data = sessions.record(session)
    if not data or not sessions.is_alive(data):
        return False
    path = files.state_path(OWNER)
    owner = read_own(OWNER)
    if isinstance(owner, dict) and owner.get("session") == session and owner.get("pid") == data.get("pid") \
            and owner.get("start") == data.get("start"):
        return True
    if isinstance(owner, dict) and sessions.alive(owner.get("pid"), owner.get("start")):
        return False
    if os.path.lexists(path) and not os.path.isfile(path) or os.path.islink(path):
        os.unlink(path)
    files.write_json(path, {"session": session, "pid": data.get("pid"), "start": data.get("start")})
    return True


def marks():
    data = read_own(MARKS)
    return {name: value for name, value in data.items() if ID.match(str(name))} \
        if isinstance(data, dict) else {}


def save_marks(data, records):
    ids = {record["id"] for record in records}
    path = files.state_path(MARKS)
    if os.path.islink(path):
        os.unlink(path)
    files.write_json(path, {name: value for name, value in data.items() if name in ids})


# the holds that Keep it blocked leaves

def holds():
    """The holds whose chat still runs as the same process. Call it under store()."""
    data = read_own(HOLDS)
    return [hold for hold in data if isinstance(hold, dict) and chat_is_back(hold)] \
        if isinstance(data, list) else []


def save_holds(data):
    path = files.state_path(HOLDS)
    if os.path.islink(path):
        os.unlink(path)
    files.write_json(path, data)


def same_place(first, second):
    return first.get("session") == second.get("session") and first.get("tool") == second.get("tool")


def hold(record):
    """Keep the blocks of this record's tool in its chat out of the dialogs until that chat ends or /hub relay."""
    kept = [entry for entry in holds() if not same_place(entry, record)]
    save_holds(kept + [{name: record.get(name) for name in ("session", "tool", "pid", "start")}])


def held(record, found):
    return record.get("kind") == BLOCK and any(same_place(entry, record) for entry in found)


def lift_holds():
    """Remove every hold, as /hub relay does. Call it under store()."""
    if os.path.lexists(files.state_path(HOLDS)):
        save_holds([])


def end_holds(session):
    with store():
        if os.path.lexists(files.state_path(HOLDS)):
            save_holds([entry for entry in holds() if entry.get("session") != session])

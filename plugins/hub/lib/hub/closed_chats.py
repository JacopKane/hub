"""Closed named chats: which earlier chat already owns a topic, so the coordinator can bring it back.

Claude Code keeps each conversation as projects/<folder>/<session>.jsonl. The
folder is the chat's working folder with every character other than a letter
or a digit turned into a hyphen. A chat's name is its last custom-title record,
and Claude Code writes that record again at almost every turn, so the end of
the file holds it.

Transcripts hold the user's messages. Only lines that hold one of the byte
markers a caller asks for are parsed, and only names, session ids, times,
folders, sizes, permission modes and models leave this module. Nothing here
prints, logs or returns message text.
"""
import json
import os
import re
import stat

from . import files, links, private_chats, sessions

TAIL_BYTES = 256 * 1024
HEAD_BYTES = 64 * 1024
ROWS = 10
NAME_CHARACTERS = 200
DAYS = 30
COORDINATOR_NAME = "HUB"  # coordinator.name's default
DAY_SECONDS = 86400
TITLE = b'"custom-title"'
CWD = b'"cwd"'
FACTS = [CWD, b'"permissionMode"', b'"model"']
SYNTHETIC_MODEL = "<synthetic>"  # Claude Code's own stand-in answer, which names no model
# A claude launch anywhere in a shell line, also in quotes or backticks, after a cd or by its full path.
# The group holds its words up to the next ; & | or line end.
LAUNCH = re.compile(r"(?:^|[\s'\"\\`/;&|(])claude[ \t]+([^;&|\n]*)")
QUOTES = "'\"`"
NAME_FLAGS = ("-n", "--name")
# Bringing back a chat is no fresh start, and a print run answers once and owns no topic.
NOT_FRESH_FLAGS = ("--resume", "-r", "--continue", "-c", "-p", "--print")
DAYS_FLAG = "coordinator.resume_first.days"


def days_set(flags):
    """How many days back a closed chat counts, from DAYS_FLAG in the resolved flags, else DAYS."""
    days = (flags.get(DAYS_FLAG) or {}).get("value")
    return days if isinstance(days, int) and not isinstance(days, bool) and days > 0 else DAYS


# reading transcripts

def parsed_record(line):
    """The line's record when it is a JSON object, or None. A broken line is None too."""
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return record if isinstance(record, dict) else None


def parsed(lines, markers):
    """The records among lines that hold one of the markers, in file order. Other lines are never parsed."""
    marked = (line for line in lines if any(marker in line for marker in markers))
    return [record for record in map(parsed_record, marked) if record is not None]


def tail_records(path, markers, size=TAIL_BYTES):
    """The records in the file's last size bytes that hold a marker. A first line that can be cut does not count.

    Raises OSError when the file cannot be read."""
    with open(path, "rb") as handle:
        start = max(0, os.fstat(handle.fileno()).st_size - size)
        handle.seek(start)
        lines = handle.read().split(b"\n")
    return parsed(lines[1 if start else 0:], markers)


def head_records(path, markers):
    """The records in the file's first HEAD_BYTES that hold a marker. A last line that can be cut does not count.

    Raises OSError when the file cannot be read."""
    with open(path, "rb") as handle:
        data = handle.read(HEAD_BYTES)
    lines = data.split(b"\n")
    return parsed(lines[:-1] if len(data) == HEAD_BYTES else lines, markers)


# facts from records

def dashed(path):
    """The project folder name Claude Code gives a working folder."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def usable_name(value):
    """The value as a name hub can print, or None. Unprintable characters and lone surrogates are refused."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    return name if name and len(name) <= NAME_CHARACTERS and name.isprintable() else None


def title_of(records, session):
    """The last usable title the conversation gave itself, or None."""
    for record in reversed(records):
        if record.get("type") == "custom-title" and record.get("sessionId") == session:
            name = usable_name(record.get("customTitle"))
            if name:
                return name
    return None


def chat_facts(records, folder):
    """The chat's last working folder that belongs to its project folder, its last permission mode and model.

    Each is None when no record holds a usable one."""
    facts: dict[str, str | None] = {"cwd": None, "mode": None, "model": None}
    for record in records:
        cwd = record.get("cwd")
        if isinstance(cwd, str) and dashed(cwd) == folder:
            facts["cwd"] = cwd
        mode = usable_name(record.get("permissionMode"))
        if mode:
            facts["mode"] = mode
        message = record.get("message")
        if record.get("type") == "assistant" and isinstance(message, dict):
            model = usable_name(message.get("model"))
            if model and model != SYNTHETIC_MODEL:
                facts["model"] = model
    return facts


# matching a call to a chat

def fold(word):
    """The word without a plural s, so "orders" calls ORDER."""
    return word[:-1] if len(word) >= 4 and word.endswith("s") else word


def call_words(text):
    return [fold(word) for word in re.findall(r"[a-z0-9]+", text.lower())]


def names_call(name, words):
    """Whether every word of the name is among the call's words."""
    name_words = call_words(name)
    return bool(name_words) and all(word in words for word in name_words)


def ranked(chats, words, live_names, now, days=DAYS, own_name=None):
    """Up to ROWS chats: the newest of each name, the ones the call names first, then the most recent.

    Chats that run now, the coordinator itself and chats older than days are left out."""
    skipped = [name for name in [*live_names, own_name] if name]
    newest = {}
    for chat in chats:
        if now - chat["active"] > days * DAY_SECONDS:
            continue
        if any(sessions.same_name(chat["name"], name) for name in skipped):
            continue
        key = sessions.normalized(chat["name"])
        if key not in newest or chat["active"] > newest[key]["active"]:
            newest[key] = chat
    words = set(words)
    order = sorted(newest.values(), key=lambda chat: (not names_call(chat["name"], words), -chat["active"]))
    return order[:ROWS]


def fresh_launch(command):
    """The words of the first claude launch in a shell command that starts a new named chat, or None."""
    if not isinstance(command, str):
        return None
    for match in LAUNCH.finditer(command):
        segment = match.group(1)
        tokens = flag_tokens(segment.split())
        if any(token in NOT_FRESH_FLAGS or token.startswith("--resume=") for token in tokens):
            continue
        if any(token in NAME_FLAGS or token.startswith("--name=") for token in tokens):
            return segment
    return None


def flag_tokens(tokens):
    """The words up to the first one that holds a quote, which starts a prompt or ends the quoted text claude sits in.

    A --name= or --resume= word counts even when its value is quoted."""
    for index, token in enumerate(tokens):
        if any(mark in token for mark in QUOTES) and not token.startswith(("--name=", "--resume=")):
            return tokens[:index]
    return tokens


# rows people read

def ago(seconds):
    seconds = max(0, int(seconds))
    for unit, unit_seconds in (("day", DAY_SECONDS), ("hour", 3600)):
        if seconds >= unit_seconds:
            count = seconds // unit_seconds
            return f"{count} {unit}{'' if count == 1 else 's'} ago"
    count = seconds // 60
    return f"{count} minute{'' if count == 1 else 's'} ago"


def size_text(size):
    return f"{size / 1048576:.1f} MB" if size >= 1048576 else f"{max(1, round(size / 1024))} KB"


def row_line(row, now):
    return (f"{row['name']} (session {row['session']}, active {ago(now - row['active'])}, "
            f"folder {row['cwd']}, {size_text(row['size'])})")


# the projects folder

def projects_folder():
    return os.path.join(links.claude_dir(), "projects")


def listed(folder):
    """The folder's entries, or none when it is missing or cannot be read."""
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def named_chat(projects, folder, entry):
    """The chat in projects/<folder>/<entry> as a row, or None when it is no named conversation file or is private
    now."""
    session, extension = os.path.splitext(entry)
    if extension != ".jsonl" or not session or sessions.SAFE_ID.search(session):
        return None
    path = os.path.join(projects, folder, entry)
    try:
        status = os.stat(path)
        if not stat.S_ISREG(status.st_mode):
            return None
        name = title_of(tail_records(path, [TITLE]), session)
    except OSError:
        return None
    if not name or private_chats.is_private(session):  # a running private chat is no closed chat
        return None
    return {"session": session, "name": name, "folder": folder, "path": path,
            "active": status.st_mtime, "size": status.st_size}


def named_chats(projects):
    """Every named conversation directly in a project folder. A subagent's transcript sits deeper and is no chat."""
    found = (named_chat(projects, folder, entry)
             for folder in listed(projects) for entry in listed(os.path.join(projects, folder)))
    return [chat for chat in found if chat]


def working_folder(chat):
    """The chat's working folder: from its last lines, else from its first ones, or None."""
    try:
        cwd = chat_facts(tail_records(chat["path"], [CWD]), chat["folder"])["cwd"]
        return cwd or chat_facts(head_records(chat["path"], [CWD]), chat["folder"])["cwd"]
    except OSError:
        return None


def closed_chats(projects, now, words=(), live_names=(), days=DAYS, own_name=None):
    """The ranked closed named chats with their working folder. A chat with no known folder is left out."""
    ranked_chats = ranked(named_chats(projects), words, live_names, now, days, own_name)
    rows = (dict(chat, cwd=working_folder(chat)) for chat in ranked_chats)
    return [row for row in rows if row["cwd"]]


def chat_by_session(projects, session):
    """The named chat with this session id, with its folder, mode and model, or None.

    When two project folders hold the session, the transcript written last counts. None also when no transcript line
    names its working folder, since it could not resume there."""
    if not isinstance(session, str) or not session or sessions.SAFE_ID.search(session):
        return None
    found = filter(None, (named_chat(projects, folder, session + ".jsonl") for folder in listed(projects)))
    chat = max(found, key=lambda each: each["active"], default=None)
    if chat is None:
        return None
    try:
        facts = chat_facts(tail_records(chat["path"], FACTS), chat["folder"])
        if None in facts.values():
            first = chat_facts(head_records(chat["path"], FACTS), chat["folder"])
            facts = {key: value or first[key] for key, value in facts.items()}
    except OSError:
        return None
    return dict(chat, **facts) if facts["cwd"] else None


def launch_folder(session, projects=None):
    """The folder the chat was started in, from its transcript, or None.

    Claude Code files a transcript under the project folder of the folder the chat started in, and only a
    folder that maps to that project folder counts. So a later cd, such as into a subagents folder, never
    becomes the chat's folder. When two project folders hold the session, the one written last is where the
    chat runs now. None also when no line names the folder or the folder is gone, so a caller can fall back."""
    if not isinstance(session, str) or not session or sessions.SAFE_ID.search(session):
        return None
    projects = projects or projects_folder()
    found = []
    for folder in listed(projects):
        path = os.path.join(projects, folder, session + ".jsonl")
        try:
            status = os.stat(path)
        except OSError:
            continue
        if stat.S_ISREG(status.st_mode):
            found.append((status.st_mtime, folder, path))
    if not found:
        return None
    _written, folder, path = max(found)
    # The last matching cwd line in the transcript's last 256 KB, else the last one in its first 64 KB. Every
    # matching line maps to the same project folder, so which one it is rarely matters. A transcript whose
    # first record alone is over 64 KB and whose tail names no matching cwd gives None.
    cwd = working_folder({"path": path, "folder": folder})
    return cwd if cwd and os.path.isdir(cwd) else None


def in_projects_folder(path, projects=None):
    """Whether the path lies in Claude Code's projects folder, where transcripts live, real paths compared.

    A chat started or resumed there can only reach that folder, so it is never a folder to bring a chat back in."""
    projects = os.path.realpath(projects or projects_folder())
    real = os.path.realpath(path)
    return real == projects or real.startswith(projects + os.sep)


def resume_folder(session, *folders, projects=None):
    """The folder a chat comes back in, which is the folder it started in, else the first of folders, else home.

    A folder inside Claude Code's projects folder is skipped, since a chat there can reach only the transcripts.
    `claude --resume` still finds a transcript that is filed under another project folder."""
    candidates = (launch_folder(session, projects), *folders)
    return next((folder for folder in candidates if folder and not in_projects_folder(folder, projects)),
                files.home())


def live_names(rows):
    """The names of the listing's rows whose process still runs."""
    return [row["name"] for row in rows or []
            if isinstance(row, dict) and isinstance(row.get("name"), str) and row.get("pid")
            and sessions.pid_runs(row.get("pid"))]

"""The task list shows what each chat started or waits on, with its state and cost so far.

It uses the standard library only, so a setup without hub can copy this
file, with prompts.py beside it, and call `tasks.py --store <folder> hook`
from its own hooks.

Each task is one file, <store>/tasks/<id>.json, where the id is the agent id,
the shell's backgroundTaskId or the monitor's taskId. Hook events open and
close tasks:

- An Agent result opens a running agent (background) or a done one
  (foreground). A failed Agent call is a done agent with the outcome failed.
- A Bash result with backgroundTaskId and a Monitor result with taskId open a
  running job. TaskStop closes its task as stopped, since a stopped shell
  sends no notice.
- A task notice in the prompt closes its task. Completed means ok, failed
  means failed and killed means stopped. A later notice always sets the
  outcome.
- A running task that is not on the Stop list of the thread that opened it,
  and whose notice is not in the transcript, closes as gone. A Stop with no
  list closes nothing.
- A question dialog (PreToolUse AskUserQuestion) and a permission prompt
  (PermissionRequest) open a question that needs you. The dialog closes when
  its result comes; a prompt closes when its call runs or its result reaches
  the asking thread's transcript. What is still open when that thread stops,
  or when the user types a new prompt in the main thread, closes as gone.
- A SendMessage with notify_when_idle opens a wait on that chat. Its reply
  or its idle notice in a prompt closes it.
- Stop lists the chat's timers in session_crons. Each is a held timer. One
  that leaves the list closes: a one-shot timer fired, a recurring one was
  deleted. One that closed as gone, as at SessionEnd, opens again when a
  resumed chat lists it.
- Stop also lists the background tasks still in flight, and SubagentStop does
  the same for the tasks that subagent started.
- SessionEnd closes everything still open in that chat as gone.
- One chat can be open in two windows, each its own process. Each task keeps
  the window it opened in. A Stop, a typed prompt or a SessionEnd closes only
  the tasks of its own window and of windows that no longer run. A task from
  before tasks kept a window counts as every window's while only one runs.

Each read also reads the chat transcripts from where the last read stopped,
so a notice or a reply that no prompt hook saw still closes its task. Done tasks leave
the list after seven days. One lock file covers every change.

`tasks.py --store <folder> prune` deletes the files of done tasks older than seven days, in batches of
PRUNE_BATCH, each in its own hold of the lock. Before the first prune it writes one compressed copy of every task
file beside the store, opens it again and checks the count, and it deletes nothing when that fails. Open tasks
never go. hub's reply-end hook starts it once a day. <store>/prune.json keeps the day, the result and the copy.

<store>/index.json keeps each task file's stamp and whether it was open, so
the hooks read only the open tasks and the files changed since. A missing or
broken index means every file is read again.
"""
import argparse
import calendar
import contextlib
import fcntl
import functools
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.parse
import zlib


def sibling(name):
    """A module from this file's own folder, so a copy of the two files works without hub."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"hub_tasks_{name}", os.path.join(os.path.dirname(
        os.path.abspath(__file__)), name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prompts = sibling("prompts")

TEXTS = {
    "empty": "No tasks yet. Agents, background jobs, questions, waits and timers show up here when they start.",
    "empty_brief": "No tasks yet.",
    "estimate": "Costs are API-equivalent estimates, not a bill.",
    "none_done": "Nothing finished today.",
    "missing": "No task is called \"{name}\". /hub tasks lists the names.",
    "brief_needs_you": "Needs you {count}: {rows}",
    "brief_running": "Running {count}: {rows}",
    "brief_counts": "Running {running} · done today {done}",
    "brief_cost": "agents ~${usd} so far today",
    "brief_open": "needs you {needs_you} · waits on a chat {waits} · held {held}",
    "show_started": "{name}, started {time}",
    "show_cost": "~${usd} so far, API-equivalent estimate",
    "show_now": "its last tool call, {age} ago",
    "permission": "Allow {tool}: {what}",
    "show_waits_on": "Waits on",
    "group_needs_you": "NEEDS YOU",
    "group_running": "RUNNING",
    "group_waits": "WAITS ON A CHAT",
    "group_held": "HELD",
    "group_done": "DONE TODAY",
    "copied": "Copied {count} task files to {path} ({size}) before the first prune.",
    "copy_failed": "Could not copy the task files ({reason}), so nothing was pruned. The next prune tries again. "
                   "A copy that is already there but can not be read stops every prune until it is fixed.",
    "pruned": "Pruned {count} done tasks older than seven days. {left} tasks are left.",
}
OPEN_STATES = ("running", "waiting_on_you", "waiting_on_chat", "held")
INDEX = "index.json"  # in the store folder, with each task file's stamp and whether it is open (Store.open_tasks)
SOURCES = {"agent": "agent", "shell": "background shell", "monitor": "monitor", "question": "question",
           "permission": "permission prompt", "message": "message", "timer": "timer"}

KEEP_SECONDS = 7 * 86400  # a done task leaves the list after this, and the daily prune deletes its file
PRUNE_STATE = "prune.json"  # in the store folder: the day of the last prune, what it did, and the first copy
PRUNE_LOCK = "prune.lock"  # held while a hook claims the day's prune, so only one hook starts it
PRUNE_RUN_LOCK = "prune-run.lock"  # held for a whole prune, so two prunes never run at once
COPY = "tasks-before-first-prune.tar.gz"  # in the store folder, beside the tasks folder
PRUNE_BATCH = 200  # task files deleted in one hold of the lock, so a hook that waits for it waits briefly
PRUNE_PAUSE = 0.05  # seconds between two holds, so a waiting hook can take the lock
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
NOTICE = re.compile(r"<task-notification>(?:\s|\\n)*<task-id>([\w-]+)</task-id>(.*?)</task-notification>", re.S)
STATUS = re.compile(r"<status>(\w+)</status>")
MESSAGE = re.compile(r'<cross-session-message from="([^"]*)"(?: from-name="([^"]*)")?')
IDLE = re.compile(r'\[Cross-session idle notice\] "([^"]*)"')
LOOK_BACK = 256 * 1024  # how far before a prompt opened its own tool call may sit in the transcript
NOTICE_OUTCOMES = {"completed": "ok", "failed": "failed", "killed": "stopped"}
GLYPHS = {
    "waiting_on_you": "?", "running": "▶", "waiting_on_chat": "…", "held": "‖",
    "ok": "✓", "failed": "✗", "stopped": "■", "gone": "?",
}
SEEN_KEPT = 64  # one reply can fill several lines in a row, so the last few reply keys are enough

# $ per million tokens: input, output, cache read, from https://platform.claude.com/docs/en/about-claude/pricing.
# A cache write costs input x1.25 for five minutes and x2 for an hour, and a write with no split counts as an
# hour. Each row is a family and the first version at that price. A model takes the row of its family with
# the highest version at or below its own, so Opus 4.1 costs like Opus 4, Opus 5.6 like Opus 5.5, and an
# alias or a model newer than the table like the newest one of its family.
PRICES = (
    ("opus", (4,), (15, 75, 1.50)),
    ("opus", (4, 5), (5, 25, 0.50)),
    ("opus", (5, 5), (4, 20, 0.20)),
    ("sonnet", (4,), (3, 15, 0.30)),
    ("sonnet", (5,), (2, 10, 0.20)),
    ("sonnet", (5, 5), (2, 10, 0.10)),
    ("haiku", (4, 5), (1, 5, 0.10)),
    ("haiku", (5, 5), (0.10, 0.50, 0.01)),
    ("fable", (5,), (10, 50, 1)),
    ("fable", (5, 1), (10, 50, 0.25)),
    ("fable", (5, 2), (8, 40, 0.20)),
    ("mythos", (5,), (10, 50, 1)),
    ("mythos", (5, 1), (10, 50, 0.25)),
    ("mythos", (5, 2), (8, 40, 0.20)),
)
FAMILIES = {family for family, _version, _price in PRICES}
# The family, then each version number up to the first word or date: claude-opus-4-1-20250805 is opus 4.1.
MODEL_ID = re.compile(r"(?:claude-)?([a-z]+)((?:-\d{1,5}(?![0-9]))*)")


def now():
    """Seconds since 1970. HUB_NOW fixes it, so tests pass a fixed time."""
    try:
        return float(os.environ["HUB_NOW"])
    except (KeyError, ValueError):
        return time.time()


def family_and_version(model):
    """("opus", (5, 5)) for claude-opus-5-5, claude-opus-5-5[1m] or claude-opus-5-5-20261001. A date or a word
    after the version is not part of it."""
    match = MODEL_ID.match(str(model or ""))
    if not match:
        return None, ()
    return match.group(1), tuple(int(number) for number in match.group(2).split("-")[1:])


def price_of(model):
    """The price row of the model's family with the highest version at or below the model's. An alias such as
    opus takes the newest row. None when no row fits, such as for a preview with no version."""
    family, version = family_and_version(model)
    alias = re.sub(r"\[.*?\]$", "", str(model or "")) in FAMILIES
    if not version and not alias:
        return None
    rows = [(row_version, price) for row_family, row_version, price in PRICES
            if row_family == family and (alias or row_version <= version)]
    return max(rows)[1] if rows else None


def reply_cost(model, usage):
    """The API-equivalent dollars of one reply, or 0 for a model the table does not know."""
    price = price_of(model)
    if price is None or not isinstance(usage, dict):
        return 0.0
    paid_in, paid_out, paid_read = price
    split = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    hour = number(split.get("ephemeral_1h_input_tokens"))
    five = number(split.get("ephemeral_5m_input_tokens"))
    unsplit = max(number(usage.get("cache_creation_input_tokens")) - hour - five, 0)
    return (number(usage.get("cache_read_input_tokens")) * paid_read
            + five * paid_in * 1.25 + (hour + unsplit) * paid_in * 2
            + number(usage.get("input_tokens")) * paid_in + number(usage.get("output_tokens")) * paid_out) / 1e6


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def text(value, limit=200):
    """One plain line: no control characters, at most limit characters."""
    if not isinstance(value, str):
        return ""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())[:limit]


# A title never holds a typed command, since a key typed into it, as in KEY=value ./job.sh, would show in every
# chat that runs /hub tasks. It holds only the program's name, or a URL's host. A name counts only when every word
# before it is plain: a quote, a backslash, a $ or a backtick ends the reading, since the shell may join or split
# the words after it in ways this reader does not follow. A missing name is safe, and a wrong one may be a value.
COMMAND_PARTS = re.compile(r"(?P<space>[ \t]+)|(?P<comment>#[^\n]*)"
                           r"|(?P<separator>\(\(|[<>]\(|&?[<>]+[&|]?|[;&|\n]+|[()])"
                           r"|(?P<word>[^ \t();<>|&\n'\"\\$`]+)|(?P<odd>.)", re.S)
SEPARATOR_SIGNS = set("();<>|&\n")
SETTING = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^][]*\])?\+?=")  # A=1, A+=1 and A[0]=1
# Only this much of a command is read, so a huge command costs no more than a short one.
COMMAND_HEAD = 4096
# Bash ends a comment at a line break even after a backslash, so the reading stops at such a comment.
COMMENT_BEFORE_LINE_BREAK = re.compile(r"#[^\n]*\\\n")
# The line that opens a heredoc. The lines after it may be the heredoc's text, so they are never read.
HEREDOC_LINE = re.compile(r"(?<!<)<<(?!<)[^\n]*")
# A program's name never holds these, but a setting, a URL, a glob, a phrase or an option does.
ODD_NAME = re.compile(r"[=:@<>(){}\[\]*?`\s]|^-")
# The shell may expand a word with these into several words, so the word after it is not sure to be the program.
EXPANDING_SIGNS = re.compile(r"[*?\[\]{}]")
# Words that open a block or come before a command, such as `do` or `!`. The command after them still counts.
SHELL_KEYWORDS = {"while", "until", "if", "elif", "then", "do", "else", "fi", "done", "esac", "!", "{", "}"}
# Commands that only set up the ones after them, or the head of a for loop. Their whole command is skipped.
SET_UP_COMMANDS = {"cd", "pushd", "popd", "export", "unset", "set", "source", ".", "alias", "for", "select",
                   "[", "[[", "test", "true", "false", ":"}
# Commands that run the next one: the options that take a value, and the plain words before that command.
WRAPPERS = {"sudo": ({"-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt", "-C", "--close-from", "-U",
                      "--other-user", "-r", "--role", "-t", "--type", "-T", "--command-timeout", "-D", "--chdir",
                      "-R", "--chroot", "-a", "--auth-type", "-c", "--login-class"}, 0),
            "env": ({"-u", "--unset", "-C", "--chdir", "-P", "-S", "--split-string", "-L", "-U"}, 0),
            "nohup": (set(), 0), "timeout": ({"-s", "--signal", "-k", "--kill-after"}, 1),
            "caffeinate": ({"-w", "-t"}, 0), "nice": ({"-n", "--adjustment"}, 0), "time": ({"-o", "-f"}, 0),
            "exec": ({"-a"}, 0), "command": (set(), 0)}


def program_name(command, limit=60):
    """The base name of the first program a shell command runs: water-plan.sh for
    `cd garden && WATER_KEY=value ./water-plan.sh`. "" when no plain word names one before the reading stops, or
    when the name holds a sign no program name has, since a guess there could give part of a value. Only the
    first COMMAND_HEAD characters are read."""
    if not isinstance(command, str):
        return ""
    head, cut = readable_head(command)
    try:
        name = named_program(simple_commands(plain_words(head, cut)))
    except ValueError:
        return ""
    return "" if ODD_NAME.search(name) or not name.isprintable() else text(name, limit)


def readable_head(command):
    """The part of the command that is read, and whether its last word may be cut short. It ends at a comment
    that ends in a backslash line break, and after the line that opens the first heredoc."""
    head, cut = command[:COMMAND_HEAD].replace("\r\n", "\n"), len(command) > COMMAND_HEAD
    comment = COMMENT_BEFORE_LINE_BREAK.search(head)
    if comment:
        head, cut = head[:comment.start()], True
    head = re.sub(r"\\\n", "", head)  # a backslash line break joins two lines
    heredoc = HEREDOC_LINE.search(head)
    if heredoc and heredoc.end() < len(head):
        return head[:heredoc.end()], False  # the line ends inside the head, so its last word is whole
    return head, cut


def plain_words(head, cut):
    """The words and separators of the head, up to the first sign that makes the rest uncertain: a quote, a
    backslash, a $ or a backtick, a `((`, a `<(` or `>(`, whose `)` ends no command, or a `(` right after a word,
    as in KEYS=(a b) or f(), or a regex after =~ that holds ]]. The word that touches that sign is left out, and so is the last word of a cut head.
    Comments are left out too, and so is the number of a redirection, as the 2 of 2>/dev/null."""
    held = None  # a word whose end is not known yet
    for part in COMMAND_PARTS.finditer(head):
        kind, value = part.lastgroup, part.group()
        if kind == "word":
            held = value
            continue
        if kind == "odd" or value in ("((", "<(", ">(") or (held is not None and value.startswith("(")):
            return
        if held == "=~" and "]]" in regex_operand(head, part.start()):
            return
        if held is not None and not (held.isdigit() and value[0] in "<>"):
            yield held
        held = None
        if kind == "separator":
            yield value
    if held is not None and not cut:
        yield held


def regex_operand(head, start):
    """The word after =~ in a [[ ]] test, read from start as bash reads it. A | belongs to the word, and so does all
    text inside its brackets, spaces, # and ]] too, so a ]] there does not end the test, as in [[ x =~ (]]) ]]. The
    reading ends at a quote, a backslash, a $ or a backtick, where plain_words stops anyway."""
    begin = len(head) - len(head[start:].lstrip(" \t"))
    depth, index = 0, begin
    while index < len(head):
        sign = head[index]
        if sign in "'\"\\$`" or (depth == 0 and sign in " \t\n;&<>)"):
            break
        depth += {"(": 1, ")": -1}.get(sign, 0)
        index += 1
    return head[begin:index]


def named_program(commands):
    """The first program a simple command names. "" once a command with a heredoc names none, since the lines
    after it may be the heredoc's text."""
    for words, heredoc in commands:
        name = first_program(words)
        if name or heredoc:
            return name
    return ""


def simple_commands(words):
    """Each word list between ;, &&, |, brackets and new lines, without redirections and their targets, and
    whether it reads a heredoc. The words inside [[ ]] are left out, since its brackets and && belong to the test."""
    current, target_next, heredoc, in_test = [], False, False, False
    for word in words:
        separator = set(word) <= SEPARATOR_SIGNS
        if in_test:
            in_test = word != "]]"
        elif target_next:
            target_next = False
        elif word == "[[":
            current.append(word)
            in_test = True
        elif word == "(" and not set(current) <= SHELL_KEYWORDS:
            raise ValueError("a ( after a word opens no subshell, as in f () or KEYS= (a b)")
        elif separator and ("<" in word or ">" in word):
            target_next, heredoc = True, heredoc or ("<<" in word and "<<<" not in word)
        elif separator:
            yield current, heredoc
            current, heredoc = [], False
        else:
            current.append(word)
    yield current, heredoc


def first_program(words):
    """The base name of the program one simple command runs, past settings, keywords and wrappers, or "".
    Keywords count only at the command's start, since after a setting bash runs them as a program."""
    index, at_start = 0, True
    while index < len(words):
        word, index = words[index], index + 1
        if at_start and word in SHELL_KEYWORDS:
            continue
        if at_start and word == "case":
            raise ValueError("a case pattern may hold a value, and its ) ends no command")
        at_start = False
        if SETTING.match(word):
            continue
        if word in SET_UP_COMMANDS:
            return ""
        if word in WRAPPERS:
            index = past_options(words, index, *WRAPPERS[word])
            continue
        return word.rstrip("/").rsplit("/", 1)[-1]
    return ""


def past_options(words, index, takes_value, words_before_command):
    """Where the words go on after a wrapper's options and the plain words it takes, such as the 30 of timeout 30.
    A ValueError when one of those words may expand into several, as {a,b} does."""
    start = index
    while index < len(words) and words[index].startswith("-") and words[index] != "--":
        index += option_width(words[index], takes_value)
    if index < len(words) and words[index] == "--":
        index += 1
    end = index + words_before_command
    if any(EXPANDING_SIGNS.search(word) for word in words[start:end]):
        raise ValueError("a wrapper's word may expand into several, so the program after it is not certain")
    return end


def option_width(option, takes_value):
    """How many words an option uses: 2 when its value is the next word, else 1. In a cluster of short options,
    as in -iu, the first letter that takes a value takes the rest of the word, or the next word when it is last."""
    if option.startswith("--") or len(option) < 3:
        return 2 if option in takes_value else 1
    letter = next((place for place, sign in enumerate(option[1:], 1) if f"-{sign}" in takes_value), None)
    return 2 if letter == len(option) - 1 else 1


PLAIN_HOST = re.compile(r"[a-z0-9.-]+|[0-9a-f.:]*:[0-9a-f.:]*")  # a name or an IPv6 address


def host_of(url, limit=120):
    """The host of a URL, without a user, password, path or query. "" when the URL holds a space or a control
    character, or its host is not plain, since the parser may then take part of a value as the host."""
    if not isinstance(url, str) or not url.isprintable() or " " in url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return ""
    return text(host, limit) if PLAIN_HOST.fullmatch(host) and "\\" not in parts.netloc else ""


# What a permission prompt asks about, by the first field that names something: never a whole command or URL.
PROMPT_FIELDS = (("description", text), ("command", program_name), ("file_path", text), ("url", host_of),
                 ("pattern", text))


# The store


class Store:
    def __init__(self, folder):
        self.folder = folder
        self.tasks_dir = os.path.join(folder, "tasks")
        self.sessions_dir = os.path.join(folder, "sessions")

    @contextlib.contextmanager
    def locked(self):
        os.makedirs(self.tasks_dir, mode=0o700, exist_ok=True)
        os.makedirs(self.sessions_dir, mode=0o700, exist_ok=True)
        with open(os.path.join(self.folder, "lock"), "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def task_path(self, task_id):
        return os.path.join(self.tasks_dir, task_id + ".json") if SAFE_ID.fullmatch(task_id or "") else None

    def session_path(self, session):
        return os.path.join(self.sessions_dir, session + ".json") if SAFE_ID.fullmatch(session or "") else None

    def get(self, task_id):
        path = self.task_path(task_id)
        return read_json(path) if path else None

    def put(self, task):
        path = self.task_path(task.get("id"))
        if path:
            write_json(path, task)

    def all(self):
        found = []
        for name in sorted(listdir(self.tasks_dir)):
            task = read_json(os.path.join(self.tasks_dir, name)) if name.endswith(".json") else None
            if isinstance(task, dict) and SAFE_ID.fullmatch(str(task.get("id", ""))):
                found.append(task)
        return found

    def open_tasks(self):
        """The open tasks, in the order all() gives them. A busy week leaves thousands of done tasks, and reading
        each one on every prompt and reply end took seconds. So the index keeps each file's stamp and whether it
        was open, and a done task whose file has the same stamp is not read again. A file that any copy of hub
        wrote since has a new stamp, so it is read and its row is written again."""
        known = read_json(self.index_path)
        known = known if isinstance(known, dict) else {}
        rows = [self.index_row(entry, known.get(entry.name))
                for entry in sorted(scan(self.tasks_dir), key=lambda entry: entry.name) if entry.name.endswith(".json")]
        rows = [row for row in rows if row is not None]
        index = {name: stamp for name, stamp, _task in rows}
        if index != known:
            with contextlib.suppress(OSError):  # the index only saves reads, so the tasks found still count
                write_json(self.index_path, index)
        return [task for _name, _stamp, task in rows if task is not None]

    @property
    def index_path(self):
        return os.path.join(self.folder, INDEX)

    def index_row(self, entry, known):
        """(name, [change time, size, inode, open], the task when it is open) for one task file, or None when
        it is gone. A file the index knows as done, with the same stamp, is not opened."""
        try:
            info = entry.stat()
        except OSError:
            return None
        stamp = [info.st_ctime_ns, info.st_size, info.st_ino]  # change time, which cp -p or touch cannot set back
        if known == [*stamp, False] and known[-1] is False:  # a 0 from a broken index does not count as done
            return entry.name, known, None
        read = read_json(entry.path)
        task = read if isinstance(read, dict) and SAFE_ID.fullmatch(str(read.get("id", ""))) else None
        still_open = task is not None and is_open(task)
        # A file that could not be read counts as open, so the next look reads it again
        return entry.name, [*stamp, still_open or read is None], task if still_open else None

    def sessions(self):
        found = {}
        for name in listdir(self.sessions_dir):
            data = read_json(os.path.join(self.sessions_dir, name)) if name.endswith(".json") else None
            if isinstance(data, dict):
                found[name[:-5]] = data
        return found


def scan(folder):
    try:
        with os.scandir(folder) as entries:
            return list(entries)
    except OSError:
        return []


def listdir(folder):
    try:
        return os.listdir(folder)
    except OSError:
        return []


def read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_json(path, data):
    """Write the whole file or nothing, so a reader never sees half a task."""
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".write-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def remove(path):
    with contextlib.suppress(OSError):
        os.unlink(path)


# Hook events


def on_event(folder, event, hook_input, owner_name="", windows=None):
    """Change the store for one hook event. An event that opens or closes no task writes no task file.
    Reading the open tasks may still save the index.

    windows, when given, returns this hook's window of the chat and the set of the chat's other windows that still
    run, each as one text. It is called at most once, and only when a task opens or a Stop, a typed prompt or a
    SessionEnd may close one. Without it the chat counts as one window."""
    if not isinstance(hook_input, dict):
        return
    store = Store(folder)
    session = hook_input.get("session_id") if isinstance(hook_input.get("session_id"), str) else ""
    thread = hook_input.get("agent_id") or None
    tool = hook_input.get("tool_name")
    response = hook_input.get("tool_response") if isinstance(hook_input.get("tool_response"), dict) else {}
    tool_input = hook_input.get("tool_input") if isinstance(hook_input.get("tool_input"), dict) else {}
    windows = functools.cache(windows or (lambda: (None, set())))

    def owner():
        return {"session": session, "name": text(owner_name, 60), "window": windows()[0]}

    def of_this_window(task):
        return opened_here(task, *windows())
    if event in ("PostToolUse", "PostToolUseFailure") and isinstance(tool, str) and store_exists(store):
        with store.locked():  # the call ran or failed, so its prompt or dialog was answered
            close(store, prompt_key(session, thread, tool, tool_input), "ok", only_open=True)
            if tool == "AskUserQuestion" and isinstance(hook_input.get("tool_use_id"), str):
                close(store, hook_input["tool_use_id"], "ok", only_open=True)
    if event == "PreToolUse" and tool == "AskUserQuestion":
        call = hook_input.get("tool_use_id")
        if isinstance(call, str) and SAFE_ID.fullmatch(call):
            asked = new_task("question", call, "question", call, {}, hook_input)
            questions = tool_input.get("questions")
            first = questions[0] if isinstance(questions, list) and questions else {}
            asked["title"] = text(first.get("question") if isinstance(first, dict) else "", 200) or call
            open_task(store, asked, owner(), hook_input)
    elif event == "PermissionRequest" and isinstance(tool, str) and tool != "AskUserQuestion":
        key = prompt_key(session, thread, tool, tool_input)
        asked = new_task("question", key, "permission", key, {}, hook_input)
        what = next(filter(None, (name_of(tool_input.get(field), 120) for field, name_of in PROMPT_FIELDS)), "")
        asked["title"] = TEXTS["permission"].format(tool=text(tool, 60), what=what) if what else text(tool, 60)
        asked["asked"]["tool"], asked["asked"]["input"] = tool, digest(tool_input)
        open_task(store, asked, owner(), hook_input)
    elif event == "PostToolUse" and tool == "SendMessage":
        call, target = hook_input.get("tool_use_id"), tool_input.get("to")
        if (tool_input.get("notify_when_idle") is True and response.get("success") is True and not thread
                and isinstance(call, str) and SAFE_ID.fullmatch(call) and text(target)):
            wait = new_task("wait", call, "message", call, {}, hook_input)
            wait.update(title=text(tool_input.get("summary"), 200) or text(tool_input.get("message"), 200) or call,
                        waits_on=text(target, 200))
            open_task(store, wait, owner(), hook_input)
    elif event == "PostToolUse" and tool in ("Agent", "Bash", "Monitor"):
        task = opened(tool, tool_input, response, hook_input)
        if task is None:
            return
        task["owner"] = owner()
        with store.locked():
            follow(store, session, hook_input.get("transcript_path"))
            old = store.get(task["id"])
            if old and old.get("state") == "done" and task["state"] == "running":
                return  # a notice or a stop already closed it
            if old:
                for field in ("started", "cost", "now", "now_at"):
                    task[field] = old.get(field, task[field])
            store.put(task)
    elif event == "PostToolUseFailure" and tool == "Agent":
        call = hook_input.get("tool_use_id")
        if not isinstance(call, str) or not SAFE_ID.fullmatch(call):
            return
        task = new_task("agent", call, "agent", call, tool_input, hook_input)
        stopped = hook_input.get("is_interrupt") is True
        task.update(state="done", outcome="stopped" if stopped else "failed", ended=now(),
                    detail=text(hook_input.get("error"), 400), owner=owner())
        with store.locked():
            store.put(task)
    elif event == "PostToolUse" and tool == "TaskStop":
        key = response.get("task_id") or tool_input.get("task_id")
        if store_exists(store) and isinstance(key, str):
            with store.locked():
                close(store, key, "stopped", only_open=True)
    elif event == "UserPromptSubmit":
        prompt = hook_input.get("prompt") if isinstance(hook_input.get("prompt"), str) else ""
        if store_exists(store):
            if prompts.typed(prompt):
                windows()  # before the lock, since it looks at processes
            with store.locked():
                for key, outcome in notices(prompt):
                    close(store, key, outcome)
                close_waits(store, session, prompt)
                if prompts.typed(prompt):  # a typed prompt means no dialog of this window is open
                    close_questions(store, session, None, of_this_window)
    elif event in ("Stop", "SubagentStop"):
        crons = hook_input.get("session_crons") if event == "Stop" else None
        if not store_exists(store) and not (isinstance(crons, list) and crons):
            return
        windows()  # before the lock, since it looks at processes
        with store.locked():
            read_transcripts(store)
            close_questions(store, session, thread, of_this_window)
            listed = hook_input.get("background_tasks")
            if isinstance(listed, list):  # the list names only the tasks of this window
                ids = {item.get("id") for item in listed if isinstance(item, dict)}
                for task in store.open_tasks():
                    if (task.get("state") == "running" and task["owner"].get("session") == session
                            and task.get("opened_by") == thread and task["source"]["key"] not in ids
                            and of_this_window(task)):
                        close(store, task["id"], "gone", only_open=True)
            if isinstance(crons, list):
                follow_timers(store, session, crons, owner(), hook_input, of_this_window)
    elif event == "SessionEnd" and store_exists(store):
        windows()  # before the lock, since it looks at processes
        with store.locked():
            read_transcripts(store)
            for task in store.open_tasks():
                if is_open(task) and task["owner"].get("session") == session and of_this_window(task):
                    close_left(store, task)


def opened_here(task, window, other_windows):
    """Whether this window may close the task: it opened in this window, or in one that no longer runs. A task
    with no window counts as this window's only while no other window of the chat runs."""
    opened_in = (task.get("owner") or {}).get("window")
    if opened_in is None or window is None:
        return not other_windows
    return opened_in not in other_windows


def close_left(store, task):
    """Close an open task of a chat that ended: ok for a question its transcript answers, else gone."""
    if task.get("kind") == "question" and settle(task):
        store.put(task)
    else:
        close(store, task["id"], "gone", only_open=True)


def is_open(task):
    return task.get("state") in OPEN_STATES


def digest(value):
    # As plain ASCII, since half an emoji, as in a cut-off command, has no UTF-8 form.
    return hashlib.sha1(json.dumps(value, sort_keys=True).encode()).hexdigest()


def prompt_key(session, thread, tool, tool_input):
    """The id of a permission prompt: one tool call with this input, in one thread of one chat."""
    return "p" + digest([session, thread or "", tool, tool_input])[:20]


def thread_transcript(hook_input):
    """The transcript of the thread that asks: the chat's own, or the subagent's."""
    transcript, session, agent = (hook_input.get("transcript_path"), hook_input.get("session_id"),
                                  hook_input.get("agent_id"))
    if not isinstance(transcript, str):
        return ""
    if not agent:
        return transcript
    if not (isinstance(session, str) and SAFE_ID.fullmatch(session) and isinstance(agent, str)
            and SAFE_ID.fullmatch(agent)):
        return ""
    return os.path.join(os.path.dirname(transcript), session, "subagents", f"agent-{agent}.jsonl")


def open_task(store, task, owner, hook_input):
    """Write a question or a wait. One that is still open keeps its start; a done one opens again."""
    task["owner"] = owner
    task["state"] = "waiting_on_chat" if task["kind"] == "wait" else "waiting_on_you"
    with store.locked():
        follow(store, owner["session"], hook_input.get("transcript_path"))
        old = store.get(task["id"])
        if old and is_open(old):
            return
        if task["kind"] == "wait":
            read_transcripts(store)  # an older message of that chat must not close this new wait at the next read
        store.put(task)


def close_waits(store, session, prompt):
    """Close the waits of this chat on a chat whose message or idle notice is in the prompt."""
    names = {match.group(1).lower() for match in IDLE.finditer(prompt)}
    for match in MESSAGE.finditer(prompt):
        names |= {name.lower() for name in match.groups() if name}
    if not names:
        return
    for task in store.open_tasks():
        if (task.get("kind") == "wait" and is_open(task) and task["owner"].get("session") == session
                and str(task.get("waits_on", "")).lower() in names):
            close(store, task["id"], "ok", only_open=True)


def close_questions(store, session, thread, of_this_window):
    """Close one thread's open questions in this window: ok when the transcript holds the answer, else gone."""
    for task in store.open_tasks():
        if (task.get("kind") == "question" and is_open(task) and task["owner"].get("session") == session
                and task.get("opened_by") == thread and of_this_window(task)):
            if settle(task):
                store.put(task)
            else:
                close(store, task["id"], "gone", only_open=True)


def settle(task):
    """Mark a question done ok when its call's result reached the asking thread's transcript after it opened."""
    asked = task.get("asked") or {}
    path, offset = asked.get("transcript"), asked.get("offset")
    if not isinstance(path, str) or not path or not isinstance(offset, int):
        return False
    start = max(0, offset - LOOK_BACK) if asked.get("tool") else offset
    try:
        with open(path, "rb") as handle:
            handle.seek(start)
            data = handle.read()
    except OSError:
        return False
    calls, results, position = {task["source"].get("call")} - {"", None}, set(), start
    for raw in data.split(b"\n"):
        line_start, position = position, position + len(raw) + 1
        if b"tool_" not in raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        content = (entry.get("message") or {}).get("content") if isinstance(entry, dict) else None
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            if (part.get("type") == "tool_use" and asked.get("tool") == part.get("name")
                    and digest(part.get("input")) == asked.get("input")):
                calls.add(part.get("id"))
            elif part.get("type") == "tool_result" and line_start >= offset:
                results.add(part.get("tool_use_id"))
    if not calls & results:
        return False
    task.update(state="done", outcome="ok", ended=task.get("ended") or now())
    return True


def follow_timers(store, session, crons, owner, hook_input, of_this_window):
    """Hold one timer per listed cron, and close this window's timers that left the list."""
    listed = {}
    for cron in crons:
        if isinstance(cron, dict) and isinstance(cron.get("id"), str) and SAFE_ID.fullmatch("cron-" + cron["id"]):
            listed["cron-" + cron["id"]] = cron
    for key, cron in listed.items():
        old = store.get(key)
        if old and (is_open(old) or old.get("outcome") != "gone"):
            continue
        timer = new_task("timer", key, "timer", key, {}, hook_input)
        timer.update(state="held", owner=owner, title=text(cron.get("prompt"), 200) or key,
                     detail=text(cron.get("schedule"), 100), recurring=cron.get("recurring") is True)
        store.put(timer)
    for task in store.open_tasks():
        if (task.get("kind") == "timer" and is_open(task) and task["owner"].get("session") == session
                and task["id"] not in listed and of_this_window(task)):
            close(store, task["id"], "stopped" if task.get("recurring") else "ok", only_open=True)


def store_exists(store):
    return os.path.isdir(store.tasks_dir)


def new_task(kind, task_id, source, key, tool_input, hook_input):
    return {
        "id": task_id, "kind": kind, "state": "running", "outcome": None,
        "title": text(tool_input.get("description"), 200) or program_name(tool_input.get("command")) or key,
        "detail": "", "model": None,
        "source": {"type": source, "key": key, "call": text(hook_input.get("tool_use_id"), 100)},
        "owner": {}, "opened_by": hook_input.get("agent_id") or None,
        "transcript": hook_input.get("transcript_path") if isinstance(hook_input.get("transcript_path"), str) else "",
        "started": now(), "ended": None, "cost": None, "now": None, "now_at": None,
    } | (asked_at(hook_input) if kind == "question" else {})


def asked_at(hook_input):
    """Where the asking thread's transcript ended when a question opened."""
    path = thread_transcript(hook_input)
    try:
        offset = os.path.getsize(path) if path else 0
    except OSError:
        offset = 0
    return {"asked": {"transcript": path, "offset": offset}}


def opened(tool, tool_input, response, hook_input):
    """The task an Agent, Bash or Monitor result opens, or None."""
    if tool == "Agent":
        key = response.get("agentId")
        if not isinstance(key, str) or not SAFE_ID.fullmatch(key):
            return None
        task = new_task("agent", key, "agent", key, tool_input, hook_input)
        task["model"] = text(response.get("resolvedModel"), 60) or None
        task["agent_type"] = text(response.get("agentType") or tool_input.get("subagent_type"), 60) or None
        if response.get("status") == "async_launched" or response.get("isAsync") is True:
            return task
        if response.get("status") == "completed":
            task.update(state="done", outcome="ok", ended=now())
            return task
        return None
    key = response.get("backgroundTaskId") if tool == "Bash" else response.get("taskId")
    if not isinstance(key, str) or not SAFE_ID.fullmatch(key):
        return None
    return new_task("job", key, "shell" if tool == "Bash" else "monitor", key, tool_input, hook_input)


def notices(prompt):
    """(task id, outcome) for each task notice with a status in the text. A monitor event has no status."""
    found = []
    for match in NOTICE.finditer(prompt if isinstance(prompt, str) else ""):
        status = STATUS.search(match.group(2))
        if status and status.group(1) in NOTICE_OUTCOMES:
            found.append((match.group(1), NOTICE_OUTCOMES[status.group(1)]))
    return found


def close(store, key, outcome, only_open=False):
    task = store.get(key)
    if not task or (only_open and not is_open(task)):
        return
    task.update(state="done", outcome=outcome)
    task["ended"] = task.get("ended") or now()
    store.put(task)


def follow(store, session, transcript):
    """Start reading a chat's transcript at its present end, the first time the chat opens a task."""
    path = store.session_path(session)
    if not path or os.path.exists(path) or not isinstance(transcript, str):
        return
    try:
        size = os.path.getsize(transcript)
    except OSError:
        size = 0
    write_json(path, {"transcript": transcript, "offset": size})


def new_lines(path, offset):
    """The whole lines after offset, and the offset after the last of them."""
    try:
        with open(path, "rb") as handle:
            handle.seek(offset)
            data = handle.read()
    except OSError:
        return [], offset
    end = data.rfind(b"\n") + 1
    # Not splitlines(), which also cuts at U+2028, and JSON may hold that inside a line.
    return data[:end].decode("utf-8", "replace").split("\n"), offset + end


def read_transcripts(store):
    """Close the tasks whose notice, reply or idle notice reached a transcript after the last read."""
    for session, data in store.sessions().items():
        transcript, offset = data.get("transcript"), data.get("offset")
        if not isinstance(transcript, str) or not isinstance(offset, int):
            continue
        try:
            if os.path.getsize(transcript) < offset:
                offset = 0  # the file was written anew
        except OSError:
            continue
        lines, end = new_lines(transcript, offset)
        for line in lines:
            if "task-notification" not in line and "ross-session" not in line:
                continue
            prompt = " ".join(prompt_texts(line))
            for key, outcome in notices(prompt):
                close(store, key, outcome)
            close_waits(store, session, prompt)
        if end != data.get("offset"):
            write_json(store.session_path(session), dict(data, offset=end))


def prompt_texts(line):
    """The prompt texts in one transcript line: a queued prompt or a user message. Model text is left out."""
    try:
        entry = json.loads(line)
    except ValueError:
        return []
    if not isinstance(entry, dict):
        return []
    found = []
    attachment = entry.get("attachment")
    if entry.get("type") == "attachment" and isinstance(attachment, dict) and isinstance(attachment.get("prompt"), str):
        found.append(attachment["prompt"])
    message = entry.get("message")
    if entry.get("type") == "user" and isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            found.append(content)
        elif isinstance(content, list):
            found += [part["text"] for part in content if isinstance(part, dict) and isinstance(part.get("text"), str)]
    return found


def agent_transcript(task):
    transcript, session = task.get("transcript"), task.get("owner", {}).get("session")
    if not transcript or not session or not SAFE_ID.fullmatch(session):
        return None
    return os.path.join(os.path.dirname(transcript), session, "subagents", f"agent-{task['source']['key']}.jsonl")


def read_agent(task):
    """Add the replies written to an agent's transcript since the last read: their cost and its last tool call."""
    path = agent_transcript(task) if task.get("kind") == "agent" else None
    cost = task.get("cost") or {"usd": 0.0, "read_to": 0, "seen": []}
    if not path:
        return False
    try:
        size = os.path.getsize(path)
    except OSError:
        return False
    if size <= cost["read_to"]:
        return False
    lines, end = new_lines(path, cost["read_to"])
    seen = list(cost.get("seen") or [])
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("type") != "assistant" or not isinstance(entry.get("message"), dict):
            continue
        message = entry["message"]
        for part in message.get("content") if isinstance(message.get("content"), list) else []:
            if isinstance(part, dict) and part.get("type") == "tool_use":
                given = part.get("input") if isinstance(part.get("input"), dict) else {}
                task["now"] = text(given.get("description"), 120) or text(part.get("name"), 60) or None
                task["now_at"] = seconds_of(entry.get("timestamp")) or now()
        reply = [str(entry.get("requestId")), str(message.get("id"))]
        if reply in seen:
            continue
        seen = (seen + [reply])[-SEEN_KEPT:]
        cost["usd"] = cost["usd"] + reply_cost(message.get("model"), message.get("usage"))
        if not task.get("model") and isinstance(message.get("model"), str):
            task["model"] = text(message["model"], 60)
    task["cost"] = dict(cost, read_to=end, seen=seen)
    return True


def seconds_of(stamp):
    """An ISO time such as 2026-11-10T11:00:00.000Z as seconds since 1970, or None."""
    if not isinstance(stamp, str):
        return None
    try:
        return calendar.timegm(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def left_open(store, ended):
    """The ids of the open tasks whose chat ended. ended(session) says so, and each chat is asked about once."""
    found = [(task["id"], (task.get("owner") or {}).get("session")) for task in store.open_tasks() if is_open(task)]
    gone = {session for session in {session for _, session in found} if session and ended(session)}
    return {task_id for task_id, session in found if session in gone}


def refresh(store, ended=None):
    """Read what changed since the last read, and return the tasks left once old done tasks are left out. Their
    files stay for the daily prune, which copies every task file before its first run. A killed chat sends no
    event that closes its tasks, so ended, when given, says whether the chat of a session ended."""
    if not store_exists(store):
        return []
    left = left_open(store, ended) if ended else set()  # before the lock, since it looks at processes
    with store.locked():
        read_transcripts(store)
        for task in store.open_tasks():
            if task["id"] in left and is_open(task):
                close_left(store, task)
        kept, cutoff = [], now() - KEEP_SECONDS
        for task in store.all():
            if old_done(task, cutoff):
                continue
            if read_agent(task) or (task.get("kind") == "question" and is_open(task) and settle(task)):
                store.put(task)
            kept.append(task)
        sessions = {task.get("owner", {}).get("session") for task in kept}
        for session in store.sessions():
            if session not in sessions:
                remove(store.session_path(session))
    return kept


# The daily prune


class CopyFailed(Exception):
    """The copy before the first prune did not hold every task file, with the reason."""


COPY_ERRORS = (OSError, tarfile.TarError, EOFError, zlib.error)  # raised by a copy that can not be read or written


def old_done(task, cutoff):
    """Whether a task is done and ended before the cutoff. A done task with no end time counts as old."""
    return task.get("state") == "done" and number(task.get("ended")) < cutoff


def day_of(moment):
    return time.strftime("%Y-%m-%d", time.localtime(moment))


def prune_state(store):
    state = read_json(os.path.join(store.folder, PRUNE_STATE))
    return state if isinstance(state, dict) else {}


def save_prune_state(store, state):
    write_json(os.path.join(store.folder, PRUNE_STATE), state)
    return state


def claim_prune_day(folder):
    """True for the first call of the day, which then starts the prune. Only this small lock is held, never the
    store's lock, so a hook that calls it does not wait for other chats."""
    store = Store(folder)
    if not os.path.isdir(store.tasks_dir):
        return False
    with open(os.path.join(folder, PRUNE_LOCK), "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            state, today = prune_state(store), day_of(now())
            if state.get("day") == today:
                return False
            save_prune_state(store, dict(state, day=today))
            return True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def task_file_names(store):
    return sorted(name for name in listdir(store.tasks_dir) if name.endswith(".json"))


def copied_files(path):
    """The names of the files in a copy. It reads the copy to its very end, so a damaged byte anywhere fails the gzip
    check instead of cutting the list short."""
    with tarfile.open(path, "r:gz") as archive:
        names = sorted(member.name for member in archive if member.isfile())
        while archive.fileobj.read(1 << 20):
            pass
    return names


def copy_record(final, count, at):
    return {"file": final, "tasks": count, "bytes": os.path.getsize(final), "at": at}


def copy_tasks(store):
    """Write every task file into one compressed copy beside the store, open it again and check that it holds the
    same files. Returns where the copy is, its size and its count. Raises CopyFailed and leaves no copy when any
    step fails, as when a file can not be read or went away while the copy was made. A copy that is already there
    is read to its end again. If it reads well, it is kept and named again. If not, CopyFailed is raised and the copy
    stays as it is, so every prune stops until it is fixed. A copy is never replaced by one with fewer tasks."""
    for name in listdir(store.folder):
        if name.startswith(".copy-"):  # a part copy that a stopped run left
            remove(os.path.join(store.folder, name))
    final = os.path.join(store.folder, COPY)
    if os.path.exists(final):
        try:
            return copy_record(final, len(copied_files(final)), os.path.getmtime(final))
        except COPY_ERRORS as error:
            raise CopyFailed(f"{COPY} exists but can not be read: {error}") from error
    names = task_file_names(store)
    handle, temporary = tempfile.mkstemp(dir=store.folder, prefix=".copy-", suffix=".tar.gz")
    os.close(handle)
    try:
        with tarfile.open(temporary, "w:gz") as archive:
            for name in names:
                archive.add(os.path.join(store.tasks_dir, name), arcname=name, recursive=False)
        copied = copied_files(temporary)
        if copied != names:
            raise CopyFailed(f"the copy holds {len(copied)} of {len(names)} files")
        os.replace(temporary, final)
    except COPY_ERRORS as error:
        remove(temporary)
        reason = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
        where = os.path.basename(error.filename) if isinstance(error, OSError) and error.filename else ""
        raise CopyFailed(f"{reason}: {where}" if where else reason) from error
    except BaseException:
        remove(temporary)
        raise
    return copy_record(final, len(names), now())


def batches(items, size):
    return [items[start:start + size] for start in range(0, len(items), size)]


def prune_batch(store, task_ids, cutoff):
    """Delete the tasks of one batch under the lock. Each file is read again first, since a hook may have written
    it since, and only a task that is still done and old goes. Returns how many went."""
    with store.locked():
        gone = [task_id for task_id in task_ids if old_done(store.get(task_id) or {"state": None}, cutoff)]
        for task_id in gone:
            remove(store.task_path(task_id))
    return len(gone)


def prune(store, batch=PRUNE_BATCH):
    """Delete the done tasks older than KEEP_SECONDS, batch by batch. Before the first prune that deletes anything,
    one copy of every task file is made and checked, and a copy that fails means nothing is deleted. The copy goes
    into the state before the first batch, so a run that stops part way never leads to a second copy. Open
    tasks never go. A second prune waits until the first one ends. Returns the saved state: the day, what was
    pruned, the batches, the tasks left, the copy and whether this run made it."""
    with open(os.path.join(store.folder, PRUNE_RUN_LOCK), "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            return prune_held(store, batch)
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def prune_held(store, batch):
    started = now()
    state = save_prune_state(store, dict(prune_state(store), day=day_of(started), started=started, ended=None,
                                         pruned=0, batches=0, failed=None, copied=False))
    if not isinstance(state.get("copy"), dict):
        try:
            state = save_prune_state(store, dict(state, copy=copy_tasks(store), copied=True))
        except CopyFailed as failed:
            return save_prune_state(store, dict(state, ended=now(), failed=str(failed),
                                                left=len(task_file_names(store))))
    cutoff = started - KEEP_SECONDS
    old = [task["id"] for task in store.all() if old_done(task, cutoff)]
    counts = []
    for task_ids in batches(old, batch):
        counts.append(prune_batch(store, task_ids, cutoff))
        time.sleep(PRUNE_PAUSE)
    return save_prune_state(store, dict(state, ended=now(), pruned=sum(counts),
                                        batches=len([count for count in counts if count]),
                                        left=len(task_file_names(store))))


def size_words(size):
    for unit, step in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if size >= step:
            return f"{size / step:.1f} {unit}"
    return f"{size} bytes"


def prune_words(state):
    """The prune's result as plain lines."""
    if state.get("failed"):
        return TEXTS["copy_failed"].format(reason=state["failed"]) + "\n"
    copy = state.get("copy") or {}
    lines = [TEXTS["copied"].format(count=copy["tasks"], path=copy["file"], size=size_words(copy["bytes"]))] \
        if state.get("copied") else []
    return "\n".join(lines + [TEXTS["pruned"].format(count=state["pruned"], left=state["left"])]) + "\n"


# The view


def today(task):
    ended = task.get("ended")
    return number(ended) > 0 and time.localtime(ended)[:3] == time.localtime(now())[:3]


def model_name(model):
    family, _version = family_and_version(model)
    return family if family in FAMILIES else str(model or "").replace("claude-", "")[:8]


def money(usd):
    return f"{usd:.2f}"


def usd_of(task):
    return (task.get("cost") or {}).get("usd") or 0.0


def age(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def owner_of(task):
    owner = task.get("owner") or {}
    return owner.get("name") or str(owner.get("session") or "")[:8]


def cut(value, width, plain):
    if len(value) <= width:
        return value
    end = "..." if plain else "…"
    return value[:max(0, width - len(end))] + end if width > len(end) else value[:width]


def groups(tasks):
    """The open tasks by state in OPEN_STATES order, oldest first, then today's done tasks, newest first."""
    found = {state: sorted((task for task in tasks if task.get("state") == state), key=lambda task: task["started"])
             for state in OPEN_STATES}
    found["done"] = sorted((task for task in tasks if task.get("state") == "done" and today(task)),
                           key=lambda task: -number(task.get("ended")))
    return found


HEADINGS = (("waiting_on_you", "group_needs_you"), ("running", "group_running"), ("waiting_on_chat", "group_waits"),
            ("held", "group_held"), ("done", "group_done"))
ALWAYS_SHOWN = ("running", "done")


def columns(width, any_cost):
    """The optional columns that fit: the cost goes first, then the model."""
    shown = ["model", "cost"] if any_cost else ["model"]
    while shown and width - fixed_width(shown) < 24:
        shown.pop()
    return shown


OWNER, KIND, STATE, MODEL, COST = 12, 8, 7, 6, 7


def fixed_width(shown):
    return 2 + (OWNER + 2) + (KIND + 2) + (STATE + 2) + sum((MODEL if name == "model" else COST) + 2 for name in shown)


def row(task, width, shown, plain):
    state = task.get("outcome") or task.get("state")
    mark = "" if plain else GLYPHS.get(state, "?") + " "
    status = age(now() - number(task.get("started"))) if is_open(task) else state
    rest = [cut(owner_of(task), OWNER, plain).ljust(OWNER), task.get("kind", "").ljust(KIND), status.ljust(STATE)]
    if "model" in shown:
        rest.append(model_name(task.get("model")).ljust(MODEL))
    if "cost" in shown:
        usd = usd_of(task)
        rest.append(("~$" + money(usd) if usd else "").ljust(COST))
    title_width = max(8, width - fixed_width(shown))
    line = mark + cut(task.get("title") or task["id"], title_width, plain).ljust(title_width) + "  " + "  ".join(rest)
    return line.rstrip()


def heading(label, count, width, plain):
    line = f"{label}  {count}"
    return line if plain else (line + " " + "─" * max(0, width - len(line) - 1))


def render(tasks, width, plain, only_done=False):
    found = groups(tasks)
    if only_done and not found["done"]:
        return TEXTS["none_done"] + "\n"
    if not any(found.values()):
        return TEXTS["empty"] + "\n"
    shown = columns(width, any(usd_of(task) for items in found.values() for task in items))
    lines = []
    for state, label in HEADINGS:
        items = found[state]
        if (only_done and state != "done") or (not items and state not in ALWAYS_SHOWN):
            continue
        lines.append(heading(TEXTS[label], len(items), width, plain))
        lines += [row(task, width, shown, plain) for task in items]
        lines.append("")
    if "cost" in shown:
        lines.append(TEXTS["estimate"])
    return "\n".join(lines).rstrip("\n") + "\n"


def brief_rows(items):
    rows = ", ".join(f"{cut(task.get('title') or task['id'], 40, True)} ({owner_of(task)})" for task in items[:3])
    return rows + (f", +{len(items) - 3}" if len(items) > 3 else "")


def brief(tasks):
    found = groups(tasks)
    if not any(found.values()):
        return TEXTS["empty_brief"] + "\n"
    lines = []
    needs_you, running, done = found["waiting_on_you"], found["running"], found["done"]
    if needs_you:
        lines.append(TEXTS["brief_needs_you"].format(count=len(needs_you), rows=brief_rows(needs_you)))
    if running:
        lines.append(TEXTS["brief_running"].format(count=len(running), rows=brief_rows(running)))
    counts = TEXTS["brief_counts"].format(running=len(running), done=len(done))
    if needs_you or found["waiting_on_chat"] or found["held"]:
        counts += " · " + TEXTS["brief_open"].format(needs_you=len(needs_you), waits=len(found["waiting_on_chat"]),
                                                     held=len(found["held"]))
    usd = sum(usd_of(task) for task in running + done if task.get("kind") == "agent")
    if usd:
        counts += " · " + TEXTS["brief_cost"].format(usd=money(usd))
    lines.append(counts)
    return "\n".join(lines) + "\n"


def find(tasks, name):
    wanted = name.strip().lower()
    for test in (lambda task: (task.get("title") or "").lower() == wanted,
                 lambda task: task["source"]["key"].lower() == wanted,
                 lambda task: (task.get("title") or "").lower().startswith(wanted)):
        found = [task for task in tasks if test(task)]
        if found:
            return max(found, key=lambda task: number(task.get("started")))
    return None


def show(task):
    started = time.strftime("%H:%M", time.localtime(number(task.get("started"))))
    lines = [TEXTS["show_started"].format(name=task.get("title") or task["id"], time=started)]
    state = task.get("state", "")
    if task.get("outcome"):
        state += ", " + task["outcome"]
    if task.get("detail"):
        state += ". " + task["detail"]
    source = task["source"]
    values = [("State", state), ("Owner", owner_of(task)), ("Call", source.get("call")),
              ("Model", task.get("model")), ("Now", None), ("Cost", None),
              (TEXTS["show_waits_on"], task.get("waits_on")),
              ("Source", f"{SOURCES.get(source.get('type'), source.get('type'))} {source.get('key')}")]
    if task.get("now"):
        values[4] = ("Now", f"{task['now']} ({TEXTS['show_now'].format(age=age(now() - number(task.get('now_at'))))})")
    if usd_of(task):
        values[5] = ("Cost", TEXTS["show_cost"].format(usd=money(usd_of(task))))
    lines += [f"{label.ljust(10)}{value}" for label, value in values if value]
    return "\n".join(lines) + "\n"


def plain_wanted(flag):
    if flag or os.environ.get("TERM") == "dumb":
        return True
    locale = os.environ.get("LC_ALL") or os.environ.get("LC_CTYPE") or os.environ.get("LANG") or ""
    return bool(locale) and "utf-8" not in locale.lower() and "utf8" not in locale.lower()


def main(argv, folder=None, hook_verb=True, ended=None):
    """The task list command: the list, done, show <name>, prune, or hook, which reads one hook input from stdin.
    ended is what refresh takes, and a setup without hub has none. Only hub's reply-end hook starts the daily
    prune, so a setup without hub prunes only when it runs prune itself."""
    parser = argparse.ArgumentParser(prog="/hub tasks")
    parser.add_argument("view", nargs="?", default="list", choices=["list", "done", "show", "prune", "hook"])
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--store", default=folder)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--plain", action="store_true")
    parser.add_argument("--brief", action="store_true")
    parser.add_argument("--width", type=int)
    args = parser.parse_args(argv)
    if args.view == "hook" and not hook_verb:
        parser.error("hook runs only from tasks.py itself")
    if not hook_verb:
        args.store = folder  # /hub tasks reads only hub's own task list
    if not args.store:
        parser.error("--store names the task list's folder")
    if args.view == "hook":
        try:
            hook_input = json.load(sys.stdin)
        except ValueError:
            return 0
        if isinstance(hook_input, dict):
            on_event(args.store, hook_input.get("hook_event_name"), hook_input, hook_input.get("session_title") or "")
        return 0
    if args.view == "prune":
        store = Store(args.store)
        if not store_exists(store):
            return 0
        state = prune(store)
        sys.stdout.write(json.dumps(state, ensure_ascii=False) + "\n" if args.json else prune_words(state))
        return 1 if state.get("failed") else 0
    tasks = refresh(Store(args.store), ended)
    plain = plain_wanted(args.plain)
    width = min(max(args.width or shutil.get_terminal_size((80, 24)).columns, 40), 300)
    if args.view == "show":
        task = find(tasks, " ".join(args.rest))
        if task is None:
            print(TEXTS["missing"].format(name=" ".join(args.rest)), file=sys.stderr)
            return 1
        sys.stdout.write(json.dumps(task, ensure_ascii=False) + "\n" if args.json else show(task))
        return 0
    if args.json:
        print(json.dumps({"tasks": tasks}, ensure_ascii=False))
    elif args.brief:
        sys.stdout.write(brief(tasks))
    else:
        sys.stdout.write(render(tasks, width, plain, only_done=args.view == "done"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

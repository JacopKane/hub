"""The restart kind of due work: a hub update that a topic chat has not loaded yet.

found takes each live topic chat whose recorded hub_version is older than the version Claude Code installed
(newest.installed_version), and no recorded version counts as older. The coordinator chat is left out. A chat hub
can reload gets a start item, and the check starts restart.py reload for it. A chat hub can not reload gets
restart_by_hand.md in its next turn, filled with one reason and one fix below.

A start item holds wait while the last reload outcome waits for the chat's next prompt (until_prompt), and while
auto mode refused a call of the chat after its last prompt (refused_call_at >= prompted, as restart.why_ask reads
it). Both times are real time, so they are compared only with each other, never with the check's clock. The next
prompt rule lives only here, so it binds only the runs the check starts.

A chat that started before the installed Claude Code changed needs a restart, not a reload, and case looks at that
first. Such a chat gets restart_due.md, which names the shells, monitors and agents it started that still run. It
waits for the chat's next turn, or is sent as a message when the chat had no prompt for a day. A chat hub can not
tell apart gets restart_by_hand.md about Claude Code instead.

A chat on an older Claude Code that answered ready, or that is idle with nothing to lose while the restart part
lets a run stop such a chat without a question, gets a start item instead of the ask, and the check starts
restart.py run --due for it. The item waits while the last run held the chat until its next prompt. A run that
left the chat with a reason no later run gets past (BY_HAND) gives a by-hand item with that reason. Each item's
result says what holds the restart: the last run that held it, the jobs the chat started that still run, or no
answer since the item began.

A check's run that leaves a chat NOT BACK gives a start item that holds wait, is late after 36 seconds and says
how to resume the chat. The chat's record stays open while a check's run has the chat down.

found and done share one pure function, case, that gives a chat's item now: a start item, a restart item, a by-hand
item or nothing. So a start item is done once case gives the chat no start item, and the two can never loop.
"""
import functools
import importlib.util
import os
import shlex
import time

from hub import due_work, files, idle_chats, mail, newest, resolve, restart_answers, sessions, tasks

HERE = os.path.dirname(os.path.abspath(__file__))


def load_release_watch():
    """release_watch.py, beside this file, by its path, for the Claude Code install and a chat's start."""
    spec = importlib.util.spec_from_file_location("hub_part_restart_release_watch",
                                                  os.path.join(HERE, "release_watch.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RELEASE_WATCH = load_release_watch()

RESTART_BY_HAND = "restart this chat by hand"
RELOAD_BY_HAND = "type /reload-plugins in this chat"

# (why, fix) for each case. DID_NOT_TAKE names the version a hook still ran, as {old}, and is filled here, since
# due_work.text_at formats the line's text only once.
BACKGROUND = ("it runs in the background, where hub can not type", RESTART_BY_HAND)
DID_NOT_TAKE = ("a hook after the reload still ran {old}", RESTART_BY_HAND)
PLAIN_TERMINAL = ("its terminal is not an iTerm tab or tmux pane", RELOAD_BY_HAND)
SHARED_NAME = ("another chat has the same name", RELOAD_BY_HAND)
COMMA = ("its name holds a comma", RELOAD_BY_HAND)
NO_RECORD = ("hub has no record of its terminal", RELOAD_BY_HAND)
FAILED = ("no Reloaded line came after /reload-plugins", RELOAD_BY_HAND)
REFUSED = ("auto mode refused its restart", RELOAD_BY_HAND)
CASES = (BACKGROUND, DID_NOT_TAKE, PLAIN_TERMINAL, SHARED_NAME, COMMA, NO_RECORD, FAILED, REFUSED)

# The outcomes a reload run writes to the chat's record, as reload {version, outcome, why, at, until_prompt}.
RELOADED, HELD, FAILED_OUTCOME, REFUSED_OUTCOME = "RELOADED", "HELD", "FAILED", "REFUSED"
NOT_TYPABLE_OUTCOME, NO_RECORD_OUTCOME = "NOT_TYPABLE", "NO_RECORD"  # nothing was typed, since hub can not reach it
OUTCOME_CASES = {FAILED_OUTCOME: FAILED, REFUSED_OUTCOME: REFUSED, NOT_TYPABLE_OUTCOME: PLAIN_TERMINAL,
                 NO_RECORD_OUTCOME: NO_RECORD}

KIND = "restart"
START_KEY, BY_HAND_KEY, RESTART_KEY = "reload", "by hand", "restart"
OLDER = "an older hub"

# The Claude Code case. Its items carry their own text, result and late hours, since a record that follows an item
# drops the ones its item lacks.
NEWER_CLAUDE, OLDER_CLAUDE = "a newer Claude Code", "an older Claude Code"
CLAUDE_WHY = "a newer Claude Code is installed"
RESTART_TEXT = "parts/restart/text/restart_due.md"
RESTART_RESULT = "parts/restart/text/due_restart_due_result.md"
BY_HAND_RESULT = "parts/restart/text/due_restart_by_hand_result.md"
SCRIPT = shlex.quote(os.path.join(HERE, "restart.py"))
JOB_KINDS = ("job", "agent")  # the task list's shells, monitors and agents
JOB_WORDS = {"shell": "a shell", "monitor": "a monitor", "agent": "an agent"}
NO_JOBS = "no shell, agent or monitor"
# What holds a restart, for the alarm's result. A restart run writes restart {outcome, why, at, until_prompt}, and a
# BY_HAND outcome names a reason no later run gets past.
BY_HAND_OUTCOME = "BY_HAND"
HELD_WORDS = "the last try at {moment} held it, because {why}"
WAITS_WORDS = "it waits for {jobs}"
SILENT_WORDS = "it has had no answer since {moment}"


# the pure core

def at_least(version, other):
    """Whether version is other or newer. A version that is missing or not plain numbers is older."""
    key, other_key = newest.version_key(version), newest.version_key(other)
    return bool(key) and bool(other_key) and key >= other_key


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def last_reload(record):
    found = (record or {}).get("reload")
    return found if isinstance(found, dict) else {}


def last_restart(record):
    """The outcome the last restart run wrote to the chat's record, as restart {outcome, why, at, until_prompt}."""
    found = (record or {}).get("restart")
    return found if isinstance(found, dict) else {}


def item_for(row, record, installed, since, why_fix=None, wait=False):
    """The chat's start item, or its by-hand item with that (why, fix). Every item carries {new, old, why, fix},
    since the kind's one text is filled for each, and the raw version it was made for."""
    session, name = row["sessionId"], row["name"]
    recorded = (record or {}).get("hub_version")
    why, fix = why_fix or ("", "")
    values = {"new": f"hub {installed}", "old": f"hub {recorded}" if recorded else OLDER, "why": why, "fix": fix,
              "version": installed, "reload_at": number(last_reload(record).get("at"))}
    if why_fix is None:
        return {"key": f"{START_KEY} {session}", "chat": session, "name": name, "since": since,
                "values": {**values, **({"wait": True} if wait else {})}}
    return {"key": f"{BY_HAND_KEY} {session}", "chat": session, "name": name, "since": since,
            "route": due_work.NEXT_TURN, "values": values}


def reload_case(record, installed):
    """The by-hand (why, fix) that the last reload outcome gives for the installed version, "done" when it reloaded
    and no hook ran since, else None."""
    reload = last_reload(record)
    if not at_least(reload.get("version"), installed):
        return None
    outcome, at = reload.get("outcome"), number(reload.get("at")) or 0
    if outcome == RELOADED:
        hooked = number(record.get("hub_version_at"))
        if hooked is None or hooked < at:
            return "done"
        # a hook since still ran an older copy, so the reload did not take
        return (DID_NOT_TAKE[0].format(old=f"hub {record.get('hub_version')}"), DID_NOT_TAKE[1])
    return OUTCOME_CASES.get(outcome)


def waits(record, last):
    """Whether the chat's next run waits for its next prompt: after the last outcome, a reload's or a restart's, held
    it with until_prompt, or after a refused call. A missing prompted reads as 0."""
    prompted = number(record.get("prompted")) or 0
    held = bool(last.get("until_prompt")) and prompted <= (number(last.get("at")) or 0)
    refused = number(record.get("refused_call_at"))
    return held or (refused is not None and refused >= prompted)


def older_claude(row, record, claude):
    """Whether the chat started before the installed Claude Code changed. A chat with no known start counts as older,
    and no readable install (claude is None) as none."""
    if claude is None:
        return False
    started = RELEASE_WATCH.started_at(row, record)
    return started is None or started < claude["changed"]


def job_words(task, now):
    """A running job in the ask's words, with its kind, its title and when it started. The day shows too when it did
    not start today."""
    source = task.get("source") if isinstance(task.get("source"), dict) else {}
    word = JOB_WORDS.get(source.get("type"), "an agent" if task.get("kind") == "agent" else "a shell")
    started = number(task.get("started"))
    if started is None:
        return f"{word} \"{task.get('title') or task['id']}\""
    return f"{word} \"{task.get('title') or task['id']}\" at {moment_words(started, now)}"


def moment_words(at, now):
    """A moment as HH:MM, with the day and month before it when it was not today."""
    moment, today = time.localtime(at), time.localtime(now)
    return time.strftime("%H:%M", moment) if moment[:3] == today[:3] else \
        f"{moment.tm_mday} {time.strftime('%b %H:%M', moment)}"


def holds_of(record, jobs, since, now):
    """What holds the chat's restart, in the alarm's words: the last run that held it, else the jobs it started that
    still run, else that it has not answered since the item began."""
    last = last_restart(record)
    if last.get("outcome") == HELD:
        return HELD_WORDS.format(moment=moment_words(number(last.get("at")) or now, now), why=last.get("why"))
    if jobs != NO_JOBS:
        return WAITS_WORDS.format(jobs=jobs)
    return SILENT_WORDS.format(moment=moment_words(since, now))


def jobs_of(task_list, session, now):
    """The shells, monitors and agents the chat started that still run, in the order they started, as one phrase."""
    own = sorted((task for task in task_list
                  if task.get("kind") in JOB_KINDS and task.get("state") == "running"
                  and isinstance(task.get("owner"), dict) and task["owner"].get("session") == session),
                 key=lambda task: number(task.get("started")) or 0)
    words = [job_words(task, now) for task in own]
    if not words:
        return NO_JOBS
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


NOT_BACK_RESULT = "parts/restart/text/due_restart_not_back_result.md"
NOT_BACK_HOURS = 0.01  # 36 s, so the first check after the run raises the alarm
RUNS = "restart"  # restart.py's FOLDER, which holds a folder for each run
DUE_SUFFIX = "-due"  # the end of the folder name of a run the check started


def session_of(command):
    """The session a resume command names, the word after --resume, or None."""
    try:
        words = shlex.split(command) if isinstance(command, str) else []
    except ValueError:
        return None
    return words[words.index("--resume") + 1] if "--resume" in words[:-1] else None


def command_of(line, stopped_command):
    """The command a NOT BACK line gives after "by hand: ", or the place that keeps it when the chat's flags hold a
    key, without the "; " note a run may add about the chat's tab or entry. The line holds the command from
    stopped.json word for word, unless it names that place instead."""
    tail = line.rsplit("by hand: ", 1)[-1]
    if isinstance(stopped_command, str) and tail.startswith(stopped_command):
        return stopped_command
    return tail.split("; ", 1)[0]


def name_of(key, session):
    """The chat's name in a run's key, without the -<start of the session> a run adds when two chats share it."""
    tail = f"-{session[:8]}"
    return key[:-len(tail)] if key.endswith(tail) and len(key) > len(tail) else key


def down_sessions(runs, live):
    """The sessions that the runs stopped and that do not run now."""
    stopped_sessions = (session_of(command) for _, stopped in runs for command in stopped.values())
    return frozenset(session for session in stopped_sessions if session is not None) - frozenset(live)


def not_back_item(session, name, command, claude):
    """A start item that holds wait, so the check starts nothing for it, and that is late after NOT_BACK_HOURS with
    a result that says how to resume the chat. restart_due.md is filled but never sent, since a start item sends
    nothing. jobs is NO_JOBS, since the chat's jobs stopped with it."""
    return {"key": f"{RESTART_KEY} {session}", "chat": session, "name": name, "since": claude["changed"],
            "late_hours": NOT_BACK_HOURS, "route": due_work.START, "text_file": RESTART_TEXT,
            "result": due_work.text_at(NOT_BACK_RESULT, name=name, command=command),
            "values": {"why": CLAUDE_WHY, "jobs": NO_JOBS, "script": SCRIPT, "verb": "run", "wait": True}}


def not_back_items(runs, live, claude):
    """{session: item} for each chat that a check's run left NOT BACK and that does not run now. A later run wins."""
    left = ((session_of(stopped.get(key)), key, command_of(line, stopped.get(key)))
            for results, stopped in runs for key, line in results.items()
            if isinstance(line, str) and "NOT BACK" in line)
    return {session: not_back_item(session, name_of(key, session), command, claude)
            for session, key, command in left if session is not None and session not in live}


def claude_item(row, record, claude, why_fix=None, start=False):
    """The chat's restart item for a newer Claude Code, or its by-hand item with that (why, fix). The restart item
    asks the chat, waits for its next turn, and is a message when the chat had no prompt for a day. With start, it is
    a start item for a restart.py run instead, which waits while the last run held the chat until its next prompt.
    Both prompted and claude["now"] are real time."""
    session, name = row["sessionId"], row["name"]
    kind = due_work.kind_named(KIND)
    own = {"chat": session, "name": name, "since": claude["changed"], "late_hours": kind.late_hours}
    if why_fix is not None:
        why, fix = why_fix
        return {**own, "key": f"{BY_HAND_KEY} {session}", "route": due_work.NEXT_TURN, "text_file": kind.text,
                "result": due_work.text_at(BY_HAND_RESULT, name=name, why=why),
                "values": {"new": NEWER_CLAUDE, "old": OLDER_CLAUDE, "why": why, "fix": fix}}
    jobs = jobs_of(claude["tasks"], session, claude["now"])
    values = {"why": CLAUDE_WHY, "jobs": jobs, "script": SCRIPT}
    result = due_work.text_at(RESTART_RESULT, name=name, why=CLAUDE_WHY,
                              holds=holds_of(record, jobs, claude["changed"], claude["now"]))
    asked = {**own, "key": f"{RESTART_KEY} {session}", "text_file": RESTART_TEXT, "result": result}
    if start:
        wait = {"wait": True} if waits(record, last_restart(record)) else {}
        return {**asked, "route": due_work.START, "values": {**values, "verb": "run", **wait}}
    prompted = number((record or {}).get("prompted"))
    quiet = prompted is None or claude["now"] - prompted > due_work.DAY_SECONDS
    return {**asked, "route": due_work.MESSAGE if quiet else due_work.NEXT_TURN, "values": values}


def claude_case(row, record, shares_name, claude):
    """The item of a chat on an older Claude Code. A background chat gets the restart ask too, since the ask is
    words for the chat and not typed keys."""
    if record is None:
        return claude_item(row, record, claude, NO_RECORD)
    if shares_name:
        return claude_item(row, record, claude, SHARED_NAME)
    if "," in row["name"]:
        return claude_item(row, record, claude, COMMA)
    if restart_answers.refused_at(record, "restart") is not None or restart_answers.asked_again(record, "restart"):
        return claude_item(row, record, claude, REFUSED)
    last = last_restart(record)
    if last.get("outcome") == BY_HAND_OUTCOME:  # a restart by hand starts a new record, so this counts while it lives
        return claude_item(row, record, claude, (last.get("why") or "the last restart run could not restart it",
                                                 RESTART_BY_HAND))
    return claude_item(row, record, claude, start=row["sessionId"] in claude.get("startable", ()))


def case(row, record, installed, shares_name, since, claude=None):
    """The chat's item now: a restart item or a by-hand item for an older Claude Code first, else a start item, a
    by-hand item, or None when it runs the installed hub or nothing is due. since is when the installed hub copy
    changed, and claude is None or {changed, tasks, now}: when the installed Claude Code changed, the task list, and
    the real time now."""
    if older_claude(row, record, claude):
        return claude_case(row, record, shares_name, claude)
    if record is not None and at_least(record.get("hub_version"), installed):
        return None
    if row.get("kind") == "background":
        return item_for(row, record, installed, since, BACKGROUND)
    if record is None:
        return item_for(row, record, installed, since, NO_RECORD)
    if shares_name:
        return item_for(row, record, installed, since, SHARED_NAME)
    if "," in row["name"]:
        return item_for(row, record, installed, since, COMMA)
    if restart_answers.refused_at(record, "restart") is not None or restart_answers.asked_again(record, "restart"):
        return item_for(row, record, installed, since, REFUSED)
    by_hand = reload_case(record, installed)
    if by_hand == "done":
        return None
    if by_hand is not None:
        return item_for(row, record, installed, since, by_hand)
    return item_for(row, record, installed, since, wait=waits(record, last_reload(record)))


def cases(rows, records, installed, coordinator_name, coordinator_sessions, since, claude=None):
    """{session: item} for each live topic chat. A name two live chats share is shared, the coordinator's too."""
    live = [row for row in sessions.one_row_per_chat(rows) if idle_chats.usable(row)]

    def shares_name(row):
        return any(other["sessionId"] != row["sessionId"] and sessions.same_name(other["name"], row["name"])
                   for other in live)
    topic = [row for row in live if not idle_chats.is_coordinator_row(row, coordinator_name, coordinator_sessions)]
    found = {row["sessionId"]: case(row, records.get(row["sessionId"]), installed, shares_name(row), since, claude)
             for row in topic}
    return {session: item for session, item in found.items() if item is not None}


def start_done(item):
    return item is None or item.get("route", due_work.START) != due_work.START


def by_hand_done(record, item, chat_record):
    """A by-hand item ends when the chat runs its version or newer, left, has a newer reload outcome, or has no
    item now."""
    values = record.get("values", {})
    return item is None or at_least((chat_record or {}).get("hub_version"), values.get("version")) \
        or number(last_reload(chat_record).get("at")) != values.get("reload_at")


# the edges

def claude_now(flags):
    """{changed, tasks, now} for the Claude Code on PATH, or None when hub can not read which install it is. The task
    list is read only while it runs, and leniently, since it only words the ask."""
    program = RELEASE_WATCH.claude_path()
    if not RELEASE_WATCH.install_of(program):
        return None
    task_list = tasks.Store(files.state_path("task_list")).all() if mail.runs(flags, "task_list") else []
    return {"changed": os.stat(program).st_ctime, "tasks": task_list, "now": time.time()}


def started_at(name):
    """When a run began, in whole seconds from its folder name, or None for another name."""
    try:
        return time.mktime(time.strptime(name[:15], "%Y%m%d-%H%M%S"))
    except ValueError:
        return None


def dict_in(path, field=None):
    """The dict in a run's JSON file, or in its field, and {} when the file is missing, cut off or holds something
    else."""
    try:
        data = files.read_json(path)
    except (OSError, ValueError):
        return {}
    data = data.get(field) if field and isinstance(data, dict) else data
    return data if isinstance(data, dict) else {}


def due_runs(since):
    """(results, stopped) of each run the check started at since or later, the oldest first. The folder name has
    whole seconds, so a run that began in the second the install changed counts."""
    folder = files.state_path(RUNS)
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    return [(dict_in(os.path.join(folder, name, "result.json"), "results"),
             dict_in(os.path.join(folder, name, "stopped.json")))
            for name in names if name.endswith(DUE_SUFFIX) and (started_at(name) or -1) >= int(since)]


def live_sessions(rows):
    """The sessions of the live chats, the same rows that cases names."""
    return frozenset(row["sessionId"] for row in sessions.one_row_per_chat(rows) if idle_chats.usable(row))


@functools.lru_cache(maxsize=None)
def load_restart():
    """restart.py, beside this file, by its path, for its answers and its reasons to ask. It is loaded here at the
    edge and only once, since restart.py loads this file too."""
    spec = importlib.util.spec_from_file_location("hub_part_restart_restart_due", os.path.join(HERE, "restart.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def startable(rows, records, claude):
    """The sessions of the live chats on an older Claude Code that the check may restart now, as restart.py run
    decides it: a ready that still counts and that no later refusal took back, or, when the restart part may stop
    a chat with no answer, a chat that is idle with nothing to lose (why_ask gives no reason to ask it)."""
    restart = load_restart()
    values = restart.flag_values(os.getcwd())
    answered = restart.answers("restart")
    unasked = values.get(f"{restart.PART}.ask_first") != "on" or restart.may_skip_question(values, "restart")
    server = os.environ.get("HUB_TMUX_SERVER") or None
    kinds = restart.kinds_for(values.get(f"{restart.PART}.terminal"))

    def ready(session, record):
        answer = answered.get(session) or {}
        return answer.get("answer") == "ready" and not restart_answers.beaten(record, "restart", answer)

    def nothing_to_lose(row, record):
        entry = {"session": row["sessionId"], "pid": row.get("pid"), "status": row.get("status"), "caller": False,
                 "kind": "background" if row.get("kind") == "background" else "interactive",
                 "location": restart.terminal.locate(record, server, kinds)}
        return restart.why_ask(entry) is None

    live = [row for row in sessions.one_row_per_chat(rows) if idle_chats.usable(row)]
    return frozenset(row["sessionId"] for row in live
                     if (record := records.get(row["sessionId"])) is not None and older_claude(row, record, claude)
                     and (ready(row["sessionId"], record) or (unasked and nothing_to_lose(row, record))))


def now_cases(now):
    """{session: item} now, or {} when no installed copy is beside this one, as for a --plugin-dir checkout. A
    failed listing raises, so due_work keeps the kind's records as they are. A hub item dates from when its copy's
    folder changed, so it stays the same from check to check."""
    copy = newest.installed_copy()
    installed = newest.manifest_version(copy) if copy else None
    if installed is None:
        return {}
    rows = sessions.listing()
    if rows is None:
        raise RuntimeError("the chat listing (claude agents --json) failed")
    rows = [row for row in rows if isinstance(row, dict)]
    flags = resolve.current()["tools"]["claude_code"]["flags"]
    records = {row["sessionId"]: sessions.record(row["sessionId"]) for row in rows
               if isinstance(row.get("sessionId"), str)}
    claude = claude_now(flags)
    if claude is not None:  # a failure here raises too, so the kind is skipped this check
        claude = {**claude, "startable": startable(rows, records, claude)}
    found_now = cases(rows, records, installed, mail.coordinator_name(flags), mail.coordinator_sessions(flags, rows),
                      os.stat(copy).st_mtime, claude)
    if claude is None:
        return found_now
    return {**not_back_items(due_runs(claude["changed"]), live_sessions(rows), claude), **found_now}


def found(now):
    return list(now_cases(now).values())


def done(record, now):
    """A start record ends as start_done says, and a hub by-hand record, whose values name a version, as
    by_hand_done says. Any other record ends when the chat has no item now or an item with another key. A start
    record whose item keeps its key on another route does not end. That happens when a run holds a restart and the
    item becomes the ask again. The record moves to that route, and its alarm still counts from its first hand-out.
    No record ends while a check's run has its chat down, so the first ask's alarm is kept."""
    item = now_cases(now).get(record["chat"])
    listed = [row for row in sessions.listing() or [] if isinstance(row, dict)]  # now_cases has just listed them
    if record["chat"] in down_sessions(due_runs(record["since"]), live_sessions(listed)):
        return False
    if record.get("route") == due_work.START:
        return start_done(item) and (item is None or item["key"] != record["key"])
    if "version" in record.get("values", {}):
        return by_hand_done(record, item, sessions.record(record["chat"]))
    return item is None or item["key"] != record["key"]

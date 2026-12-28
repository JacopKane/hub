"""The restart kind of due work: a hub update that a chat has not loaded yet.

found takes each live chat whose recorded hub_version is older than the version Claude Code installed
(newest.installed_version), and no recorded version counts as older. hub never reloads the coordinator chat, so it
gets the restart item, or a by-hand line that says to restart it by hand. A chat hub can reload gets a start item,
and the check starts restart.py reload for it. A chat hub can not reload gets restart_by_hand.md in its next turn,
filled with one reason and one fix below. A failed reload, a reload that did not take and a chat in the background
get the restart item below instead, since a restart loads the new hub.

A start item holds wait while the last reload outcome waits for the chat's next prompt (until_prompt), and while
auto mode refused a call of the chat after its last prompt (refused_call_at >= prompted, as restart.why_ask reads
it). Both times are real time, so they are compared only with each other, never with the check's clock. The next
prompt rule lives only here, so it binds only the runs the check starts.

A chat that started before the installed Claude Code changed needs a restart, not a reload, and case looks at that
first. Such a chat gets restart_due.md, which names the shells, monitors and agents it started that still run. It
waits for the chat's next turn, or is sent as a message when the chat had no prompt for a day. A chat hub can not
tell apart gets restart_by_hand.md about Claude Code instead.

A chat with the restart item that answered ready, or that is idle with nothing to lose while the restart part
lets a run stop such a chat without a question, gets a start item instead of the ask, and the check starts
restart.py run --due for it. The item waits while the last run held the chat until its next prompt. A run that
left the chat with a reason no later run gets past (BY_HAND) gives a by-hand item with that reason. Each item's
result says what holds the restart: the last run that held it, the jobs the chat started that still run, or no
answer since the item began.

An ask in the next turn can go out again once the chat took a turn after it. It does when a hold --until time passed,
a shell it held for ended, a run used its ready, its ready ran out, or 30 minutes passed with no answer. It keeps its
first hand-out time, so its alarm still counts from the first ask.

A check's run that leaves a chat NOT BACK gives a start item that holds wait, is late after 36 seconds and says
how to resume the chat. The chat's record stays open while a check's run has the chat down.

found and done share one pure function, case, that gives a chat's item now: a start item, a restart item, a by-hand
item or nothing. So a record is done once case gives its chat no item or an item with another key, and the two can
never loop.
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
# The reason in the coordinator's restart item for an older hub, since hub never reloads the coordinator chat
COORDINATOR_CHAT = ("it is the coordinator chat, which hub never reloads", RESTART_BY_HAND)
HELD_TEXT = "parts/restart/text/restart_held.md"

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

# The hub cases that a restart gets past are a failed reload, a reload that did not take and a chat in the
# background. Their restart item gives the reason the by-hand line would give.
HUB_INSTALLED = "hub {installed} is installed"
HUB_WHY = HUB_INSTALLED + ", and {reason}"
BY_HAND_RESULT = "parts/restart/text/due_restart_by_hand_result.md"
SCRIPT = shlex.quote(os.path.join(HERE, "restart.py"))
JOB_KINDS = ("job", "agent")  # the task list's shells, monitors and agents
JOB_WORDS = {"shell": "a shell", "monitor": "a monitor", "agent": "an agent"}
NO_JOBS = "no shell, agent or monitor"
# What holds a restart, for the alarm's result. A restart run writes restart {outcome, why, at, until_prompt}, and a
# BY_HAND outcome names a reason no later run gets past.
BY_HAND_OUTCOME, RESTARTED_OUTCOME = "BY_HAND", "RESTARTED"
HELD_WORDS = "the last try at {moment} held it, because {why}"
WAITS_WORDS = "it waits for {jobs}"
SILENT_WORDS = "it has had no answer since {moment}"
NO_ANSWER_SECONDS = 30 * 60  # an ask with no answer comes again this long after it went out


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
              "version": installed}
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


def waits(record, last, coordinator=False):
    """Whether the chat's next run waits for its next prompt: after the last outcome, a reload's or a restart's, held
    it with until_prompt, or after a refused call. A missing prompted reads as 0. The coordinator's next prompt is
    the user's own (user_prompted), since topic chats' messages and reminders reach it as prompts too, and a refusal
    still stands until the user answers it."""
    prompted = number(record.get("user_prompted" if coordinator else "prompted")) or 0
    held = bool(last.get("until_prompt")) and prompted <= (number(last.get("at")) or 0)
    refused = number(record.get("refused_call_at"))
    return held or (refused is not None and refused >= prompted)


def older_claude(row, record, claude):
    """Whether the chat started before the installed Claude Code changed. A chat with no known start counts as older
    until a restart run restarted it after the change, and no readable install (claude is None) as none."""
    if claude is None:
        return False
    started = RELEASE_WATCH.started_at(row, record)
    if started is not None:
        return started < claude["changed"]
    last = last_restart(record)
    return not (last.get("outcome") == RESTARTED_OUTCOME and (number(last.get("at")) or 0) >= claude["changed"])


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


def held_words(record, since, now):
    """restart_held.md and a space when the last restart run held the chat after the item began, else "", for the
    {held} place of restart_due.md."""
    last = last_restart(record)
    at = number(last.get("at"))
    if last.get("outcome") != HELD or at is None or at <= since:
        return ""
    return due_work.text_at(HELD_TEXT, time=moment_words(at, now), why=last.get("why")) + " "


def not_back_item(session, name, command, since, why, record, now):
    """A start item that holds wait, so the check starts nothing for it, and that is late after NOT_BACK_HOURS with
    a result that says how to resume the chat. restart_due.md is filled but never sent, since a start item sends
    nothing. jobs is NO_JOBS, since the chat's jobs stopped with it, and held comes from the chat's record as for
    restart_item."""
    return {"key": f"{RESTART_KEY} {session}", "chat": session, "name": name, "since": since,
            "late_hours": NOT_BACK_HOURS, "route": due_work.START, "text_file": RESTART_TEXT,
            "result": due_work.text_at(NOT_BACK_RESULT, name=name, command=command),
            "values": {"why": why, "jobs": NO_JOBS, "script": SCRIPT, "verb": "run", "wait": True,
                       "held": held_words(record, since, now)}}


def not_back_items(runs, live, since, why, now):
    """{session: item} for each chat that a check's run left NOT BACK and that does not run now, dated since the
    install the runs came after. A later run wins. now is the real time."""
    left = ((session_of(stopped.get(key)), key, command_of(line, stopped.get(key)))
            for results, stopped in runs for key, line in results.items()
            if isinstance(line, str) and "NOT BACK" in line)
    return {session: not_back_item(session, name_of(key, session), command, since, why, sessions.record(session),
                                   now)
            for session, key, command in left if session is not None and session not in live}


def restart_item(row, record, why, since, moment, coordinator=False):
    """The chat's restart item, for a newer Claude Code or a hub that a reload can not load. It asks the chat, waits
    for its next turn, and is a message when the chat had no prompt for a day. A chat in moment["startable"] gets a
    start item for a restart.py run instead, which waits while the last run held the chat until its next prompt,
    for the coordinator the user's own. Both prompted and moment["now"] are real time."""
    session, name = row["sessionId"], row["name"]
    jobs = jobs_of(moment["tasks"], session, moment["now"])
    values = {"why": why, "jobs": jobs, "script": SCRIPT, "held": held_words(record, since, moment["now"])}
    asked = {"key": f"{RESTART_KEY} {session}", "chat": session, "name": name, "since": since,
             "late_hours": due_work.kind_named(KIND).late_hours, "text_file": RESTART_TEXT,
             "result": due_work.text_at(RESTART_RESULT, name=name, why=why,
                                        holds=holds_of(record, jobs, since, moment["now"]))}
    if session in moment["startable"]:
        wait = {"wait": True} if waits(record, last_restart(record), coordinator) else {}
        return {**asked, "route": due_work.START, "values": {**values, "verb": "run", **wait}}
    prompted = number((record or {}).get("prompted"))
    quiet = prompted is None or moment["now"] - prompted > due_work.DAY_SECONDS
    return {**asked, "route": due_work.MESSAGE if quiet else due_work.NEXT_TURN, "values": values}


def run_by_hand(record):
    """The by-hand (why, fix) of a chat that the last restart run left with a reason no later run gets past, else
    None. A restart by hand starts a new record, so this counts while the record lives."""
    last = last_restart(record)
    if last.get("outcome") != BY_HAND_OUTCOME:
        return None
    return (last.get("why") or "the last restart run could not restart it", RESTART_BY_HAND)


def by_hand_fix(why_fix, coordinator):
    """The case's (why, fix), with the fix a restart by hand for the coordinator, which hub never reloads."""
    return (why_fix[0], RESTART_BY_HAND) if coordinator and why_fix is not None else why_fix


def claude_item(row, record, claude, why_fix=None, coordinator=False):
    """The chat's restart item for a newer Claude Code, or its by-hand item with that (why, fix)."""
    if why_fix is None:
        return restart_item(row, record, CLAUDE_WHY, claude["changed"], claude, coordinator)
    why_fix = by_hand_fix(why_fix, coordinator)
    session, name = row["sessionId"], row["name"]
    kind = due_work.kind_named(KIND)
    why, fix = why_fix
    return {"key": f"{BY_HAND_KEY} {session}", "chat": session, "name": name, "since": claude["changed"],
            "late_hours": kind.late_hours, "route": due_work.NEXT_TURN, "text_file": kind.text,
            "result": due_work.text_at(BY_HAND_RESULT, name=name, why=why),
            "values": {"new": NEWER_CLAUDE, "old": OLDER_CLAUDE, "why": why, "fix": fix}}


def claude_case(row, record, shares_name, claude, coordinator=False):
    """The item of a chat on an older Claude Code. A background chat gets the restart ask too, since the ask is
    words for the chat and not typed keys."""
    if record is None:
        return claude_item(row, record, claude, NO_RECORD, coordinator)
    if shares_name:
        return claude_item(row, record, claude, SHARED_NAME, coordinator)
    if "," in row["name"]:
        return claude_item(row, record, claude, COMMA, coordinator)
    if restart_answers.refused_at(record, "restart") is not None or restart_answers.asked_again(record, "restart"):
        return claude_item(row, record, claude, REFUSED, coordinator)
    return claude_item(row, record, claude, run_by_hand(record), coordinator)


def restarts(why_fix):
    """Whether a restart gets past the hub by-hand case (why, fix): a failed reload, or a fix that is a restart by
    hand (a chat in the background, a reload that did not take)."""
    return why_fix == FAILED or why_fix[1] == RESTART_BY_HAND


def hub_restart(row, record, installed, since, moment, why_fix, coordinator=False):
    """The restart item for a hub that a reload can not load, with the by-hand case's reason, or the by-hand item
    when the last restart run could not restart the chat."""
    by_hand = run_by_hand(record)
    if by_hand is not None:
        return item_for(row, record, installed, since, by_hand)
    return restart_item(row, record, HUB_WHY.format(installed=installed, reason=why_fix[0]), since, moment,
                        coordinator)


def coordinator_case(row, record, installed, shares_name, since, moment):
    """The coordinator's item for an older hub. hub never reloads it, so it gets the restart item, or the by-hand
    item that says to restart it by hand."""
    if record is None:
        return item_for(row, record, installed, since, by_hand_fix(NO_RECORD, True))
    if shares_name:
        return item_for(row, record, installed, since, by_hand_fix(SHARED_NAME, True))
    if "," in row["name"]:
        return item_for(row, record, installed, since, by_hand_fix(COMMA, True))
    if restart_answers.refused_at(record, "restart") is not None or restart_answers.asked_again(record, "restart"):
        return item_for(row, record, installed, since, by_hand_fix(REFUSED, True))
    by_hand = BACKGROUND if row.get("kind") == "background" else reload_case(record, installed)
    if by_hand == "done":
        return None
    reason = by_hand if by_hand is not None and restarts(by_hand) else COORDINATOR_CHAT
    return hub_restart(row, record, installed, since, moment, reason, coordinator=True)


def case(row, record, installed, shares_name, since, claude=None, moment=None, coordinator=False):
    """The chat's item now: a restart item or a by-hand item for an older Claude Code first, else a start item, a
    restart item, a by-hand item, or None when it runs the installed hub or nothing is due. since is when the
    installed hub copy changed, moment is {tasks, now, startable}: the task list, the real time now and the chats
    the check may restart now, and claude is None or moment with changed, when the installed Claude Code changed.
    The coordinator never gets the reload's start item, and each by-hand item tells it to restart by hand."""
    moment = moment or {"tasks": [], "now": since, "startable": frozenset()}
    if older_claude(row, record, claude):
        return claude_case(row, record, shares_name, claude, coordinator)
    if record is not None and at_least(record.get("hub_version"), installed):
        return None
    if coordinator:
        return coordinator_case(row, record, installed, shares_name, since, moment)
    if row.get("kind") == "background":
        return hub_restart(row, record, installed, since, moment, BACKGROUND)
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
    if by_hand is not None and restarts(by_hand):
        return hub_restart(row, record, installed, since, moment, by_hand)
    if by_hand is not None:
        return item_for(row, record, installed, since, by_hand)
    return item_for(row, record, installed, since, wait=waits(record, last_reload(record)))


def cases(rows, records, installed, coordinator_name, coordinator_sessions, since, claude=None, moment=None):
    """{session: item} for each live chat, the coordinator too. A name two live chats share is shared, the
    coordinator's too."""
    live = [row for row in sessions.one_row_per_chat(rows) if idle_chats.usable(row)]

    def shares_name(row):
        return any(other["sessionId"] != row["sessionId"] and sessions.same_name(other["name"], row["name"])
                   for other in live)
    found = {row["sessionId"]: case(row, records.get(row["sessionId"]), installed, shares_name(row), since, claude,
                                    moment, idle_chats.is_coordinator_row(row, coordinator_name, coordinator_sessions))
             for row in live}
    return {session: item for session, item in found.items() if item is not None}


# the edges

def running_ids(task_list, session):
    """The ids of the shells, monitors and agents the chat started that still run."""
    return frozenset(task["id"] for task in task_list
                     if task.get("kind") in JOB_KINDS and task.get("state") == "running"
                     and isinstance(task.get("owner"), dict) and task["owner"].get("session") == session
                     and isinstance(task.get("id"), str))


def again_times(handed, chat_record, answer, running, answer_seconds, now):
    """The moments that bring the ask back: a hold's --until time that passed, a hold whose shell has ended (at the
    hold's time, since the end of a job is not read), a run that used the chat's ready, a ready that ran out, and 30
    minutes with no answer."""
    answer = answer if isinstance(answer, dict) else {}
    answered_at, held_at = number(answer.get("time")), number(chat_record.get("held_at"))
    held_until, run_at = number(chat_record.get("held_until")), number(last_restart(chat_record).get("at"))
    jobs = answer.get("jobs")
    shell_ended = answer.get("answer") == "hold" and isinstance(jobs, list) and running is not None \
        and any(job not in running for job in jobs)
    ran_out = answered_at + answer_seconds if answer.get("answer") == "ready" and answered_at is not None else None
    silent = all(moment is None or moment <= handed for moment in (answered_at, held_at, run_at))
    found = [held_until if held_until is not None and held_until <= now else None,
             answered_at if shell_ended else None,
             run_at,
             ran_out if ran_out is not None and ran_out <= now else None,
             handed + NO_ANSWER_SECONDS if silent and handed + NO_ANSWER_SECONDS <= now else None]
    return [moment for moment in found if moment is not None]


def asks_again(handed, chat_record, answer, running, answer_seconds, now):
    """The ask comes again after the chat took a turn since the last hand-out and something has brought it back since
    then, so each moment gives one copy."""
    return handed is not None and (number(chat_record.get("prompted")) or 0) > handed and any(
        handed < moment <= now for moment in again_times(handed, chat_record, answer, running, answer_seconds, now))


def again(record, now):
    """Whether the chat's open restart ask goes out again. now is the check's clock and is not used, since every
    time here is real, as in found."""
    if record["key"] != f"{RESTART_KEY} {record['chat']}":
        return False
    chat_record = sessions.record(record["chat"]) or {}
    answer = restart_answers.stored(restart_answers.read_if_good).get(record["chat"])
    flags = resolve.current()["tools"]["claude_code"]["flags"]
    running = running_ids(moment_now(flags)["tasks"], record["chat"]) if mail.runs(flags, "task_list") else None
    return asks_again(number(record.get("handed_at")), chat_record, answer, running,
                      load_restart().ANSWER_SECONDS, time.time())


def moment_now(flags):
    """{tasks, now}: the task list, read only while it runs, and leniently, since it only words the ask, and the real
    time now."""
    task_list = tasks.Store(files.state_path("task_list")).open_tasks() if mail.runs(flags, "task_list") else []
    return {"tasks": task_list, "now": time.time()}


def claude_now():
    """{changed} for the Claude Code on PATH, or None when hub can not read which install it is."""
    program = RELEASE_WATCH.claude_path()
    if not RELEASE_WATCH.install_of(program):
        return None
    return {"changed": os.stat(program).st_ctime}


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


def startable(rows, records, candidates, coordinators=frozenset()):
    """The sessions among candidates, the live chats with a restart item, that the check may restart now, as
    restart.py run decides it: a ready that still counts and that no later refusal took back, or, when the restart part may stop
    a chat with no answer, a chat that is idle with nothing to lose (why_ask gives no reason to ask it). The
    coordinators, the sessions of the coordinator's rows, count only with a ready."""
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
                     if (record := records.get(row["sessionId"])) is not None and row["sessionId"] in candidates
                     and (ready(row["sessionId"], record)
                          or (unasked and row["sessionId"] not in coordinators and nothing_to_lose(row, record))))


def now_cases(now, max_age=sessions.LISTING_SECONDS):
    """{session: item} now, or {} when no installed copy is beside this one, as for a --plugin-dir checkout. A
    failed listing raises, so due_work keeps the kind's records as they are. A hub item dates from when its copy's
    folder changed, so it stays the same from check to check. max_age is how old a cached chat listing may be."""
    copy = newest.installed_copy()
    installed = newest.manifest_version(copy) if copy else None
    if installed is None:
        return {}
    rows = sessions.listing(max_age=max_age)
    if rows is None:
        raise RuntimeError("the chat listing (claude agents --json) failed")
    rows = [row for row in rows if isinstance(row, dict)]
    flags = resolve.current()["tools"]["claude_code"]["flags"]
    records = {row["sessionId"]: sessions.record(row["sessionId"]) for row in rows
               if isinstance(row.get("sessionId"), str)}
    moment, claude, since = moment_now(flags), claude_now(), os.stat(copy).st_mtime
    coordinator_name, coordinator_sessions = mail.coordinator_name(flags), mail.coordinator_sessions(flags, rows)
    coordinators = frozenset(row.get("sessionId") for row in rows
                             if idle_chats.is_coordinator_row(row, coordinator_name, coordinator_sessions))

    def cases_with(startable_now):
        at = {**moment, "startable": startable_now}
        return cases(rows, records, installed, coordinator_name, coordinator_sessions,
                     since, None if claude is None else {**at, **claude}, at)
    # the first pass finds the restart items, and only those chats are read for the second, which sets their routes
    first = cases_with(frozenset())
    candidates = frozenset(session for session, item in first.items() if item["key"] == f"{RESTART_KEY} {session}")
    # a failure raises too
    found_now = cases_with(startable(rows, records, candidates, coordinators)) if candidates else first
    live = live_sessions(rows)
    down = not_back_items(due_runs(since), live, since, HUB_INSTALLED.format(installed=installed), moment["now"])
    if claude is not None:
        down = {**down, **not_back_items(due_runs(claude["changed"]), live, claude["changed"], CLAUDE_WHY,
                                         moment["now"])}
    return {**down, **found_now}


def found(now):
    """The items now, from a fresh chat listing. A listing a few seconds old can still show a chat as busy after it
    went idle, and a restart the check could start now would wait for a later check. done runs right after and
    reads this listing."""
    return list(now_cases(now, max_age=0).values())


def done(record, now):
    """The three keys share one rule. A record ends when the chat has no item now or an item with another key, and
    then the new key's item goes out. A record whose item keeps its key on another route does not end. That happens
    when a run holds a restart and the item becomes the ask again. The record moves to that route, and its alarm
    still counts from its first hand-out. No record ends while a check's run has its chat down, so the first ask's
    alarm is kept."""
    item = now_cases(now).get(record["chat"])
    listed = [row for row in sessions.listing() or [] if isinstance(row, dict)]  # now_cases has just listed them
    if record["chat"] in down_sessions(due_runs(record["since"]), live_sessions(listed)):
        return False
    return item is None or item["key"] != record["key"]

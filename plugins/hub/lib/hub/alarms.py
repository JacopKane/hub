"""hub's one alarm store: what went wrong, or waits for the owner, for every chat's band to show.

Producers, such as the coordinator's schedule and the compaction loop warning, raise and clear alarms here. The
alarm widget reads them with open_alarms, which never writes. The file is <state>/alarms/alarms.json,
{"version": 1, "alarms": [...]}.

The rules the store keeps:

- Writes happen only in the write steps below, under the alarms lock, which gives up after LOCK_WAIT seconds
  with TimeoutError. Lock order: the schedule lock first, then the alarms lock, never the other way. Nothing here
  takes the schedule lock, and a source's check reads its records without one.
- A raise that changes nothing writes nothing, so no chat rereads the file.
- A button runs only a step from its source's fixed table in SOURCES. A producer names actions, and the store
  writes the labels. A button holds only ["alarm", "act", <id>, <action>]. act checks the action again under the
  lock, lets go of the lock, and only then runs the step. A dismissal reaches a source that keeps its own record
  of dismissals the same way, after the lock is let go.
- Every alarm has an end time. An alarm that has ended, whose source part is off or whose run is gone leaves the
  view at once and the file at the next write. The view names when the next alarm ends or a Later runs out, so an
  idle chat rereads it then.
- A broken file is copied aside at the next write, the store starts over, and one error alarm names the copy.
"""
import calendar
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

from . import clock, files, resolve, sessions, settings, tree as tree_module

VERSION = 1
FOLDER = "alarms"
FILE_NAME = "alarms.json"
LOCK = "alarms.lock"
LOCK_WAIT = 2  # seconds a write step waits for the alarms lock
LATER_HOURS = 4  # how long Later hides a blocked alarm
LIFETIME_HOURS = 24  # the end of an alarm whose producer named none
MOST_ACTIONS = 2  # a producer's own actions; the store adds Later to a blocked alarm
TEXT_CELLS = 120
LEVELS = ("blocked", "error", "warning")  # worst first
RANK = {level: rank for rank, level in enumerate(LEVELS)}
SUBJECT = re.compile(r"[A-Za-z0-9_-]+")
COPY_TIME = "%Y%m%dT%H%M%SZ"
LATER = "later"
LATER_LABEL = "Later"
DISMISS = "dismiss"
OPEN = "open"
ROW_LABELS = {LATER: LATER_LABEL, DISMISS: "Dismiss", OPEN: "Open"}
MOST_BUTTONS = 3
CODE_LENGTH = 4  # the short code a typed alarm step takes in place of the id
STORE_SOURCE = "alarms"
COORDINATOR_SOURCE = "coordinator"
COORDINATOR_DOWN_ID = "coordinator:down"
HEARTBEAT_NAME = "heartbeat"
BROKEN_ID = "alarms:broken"
UNREADABLE_ID = "alarms:unreadable"
BROKEN_TEXT = "hub could not read its alarm file, so it started a new one and kept the old one as {copy}."
UNREADABLE_TEXT = "hub cannot read its alarm file. The next alarm starts a new file and keeps a copy of the old one."


class Refused(ValueError):
    """A raise or a press the store does not take, such as an action outside its source's table."""


# the sources: each one's part, the name of the field its steps take, its run check and its fixed buttons

def schedule_run_gone(check):
    """Whether the fire behind a schedule alarm is gone: the schedule holds fires and has no record of this one,
    or its job was removed. Reads the schedule's records without the schedule lock."""
    from . import schedule

    return schedule.run_gone(check.get("fire"))


def chat_gone(check):
    """Whether the chat behind an alarm died without its end hook: its record is there and its process is not."""
    pid = (sessions.record(check.get("session")) or {}).get("pid")
    return pid is not None and not sessions.pid_runs(pid)


def due_item_gone(check):
    """Whether the item behind a due work alarm is gone: the periodic check no longer holds it as late. Reads its
    state without the check's lock."""
    from . import due_work

    return due_work.late_gone(check.get("item"))


def watch_job_gone(check):
    """Whether the watch job behind a sweep alarm was removed. Reads the schedule's records without its lock."""
    from . import schedule

    job = check.get("job")
    return job is not None and all(event["id"] != job for event in schedule.read_events())


def never_gone(check):
    return False


def sweep_dismissed(alarm):
    """Tell the watch that the owner dismissed one of its alarms, so a dismissed line keeps quiet after it ends."""
    from . import replies_state

    replies_state.line_dismissed(alarm["id"])


SOURCES = {
    "schedule": {"part": "coordinator.schedule", "subject": "fire", "gone": schedule_run_gone, "actions": {
        "retry": ("Try again", ("schedule", "decide", "{subject}", "run")),
        "run_now": ("Run now", ("schedule", "decide", "{subject}", "run")),
        "skip": ("Skip", ("schedule", "decide", "{subject}", "skip")),
    }},
    "due": {"part": "coordinator.upkeep", "subject": "item", "gone": due_item_gone, "actions": {
        "retry": ("Try again", ("check", "decide", "{subject}", "run")),
        "skip": ("Skip", ("check", "decide", "{subject}", "skip")),
    }},
    "compaction": {"part": "context_budget.compaction_loop", "subject": "session", "gone": chat_gone, "actions": {}},
    "sweep": {"part": "sweep.replies", "subject": "job", "gone": watch_job_gone, "actions": {},
              "dismissed": sweep_dismissed},
    COORDINATOR_SOURCE: {"part": "coordinator", "subject": None, "gone": never_gone, "actions": {}},
    STORE_SOURCE: {"part": None, "subject": None, "gone": never_gone, "actions": {}},
}


# reading the file

def path():
    return files.state_path(os.path.join(FOLDER, FILE_NAME))


def seconds_of(stamp):
    return calendar.timegm(time.strptime(stamp, clock.TIME_FORMAT))


def is_stamp(value):
    try:
        seconds_of(value)
        return True
    except (TypeError, ValueError):
        return False


def well_formed(alarm):
    return (isinstance(alarm, dict)
            and all(isinstance(alarm.get(field), str) for field in ("id", "source", "kind", "text"))
            and alarm.get("level") in LEVELS
            and isinstance(alarm.get("actions"), list) and all(isinstance(action, str) for action in alarm["actions"])
            and isinstance(alarm.get("check"), dict)
            and (alarm.get("chat") is None or isinstance(alarm["chat"], dict))
            and all(is_stamp(alarm.get(field)) for field in ("raised_at", "ends_at"))
            and all(alarm.get(field) is None or is_stamp(alarm[field])
                    for field in ("dismissed_at", "later_until", "notified_at")))


def read_store():
    """(alarms, broken): the stored list, or [] and True when the file is not a well-formed store."""
    try:
        raw = files.read_text(path())
        data = None if raw is None else json.loads(raw)
    except ValueError:
        return [], True
    if raw is None:
        return [], False
    if not (isinstance(data, dict) and data.get("version") == VERSION and isinstance(data.get("alarms"), list)
            and all(well_formed(alarm) for alarm in data["alarms"])):
        return [], True
    return data["alarms"], False


def running_parts(sources):
    """{part id: runs} for these sources, or {} when none has a part or the flags can not be read, so an
    unreadable setup never clears an alarm."""
    if not any((SOURCES.get(source) or {}).get("part") for source in sources):
        return {}
    try:
        flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
    except (OSError, ValueError, KeyError, tree_module.TreeError, settings.SettingsError):
        return {}
    return {flag_id: record["runs"] for flag_id, record in flags.items()}


def still_wanted(alarm, now, parts):
    """Whether the alarm still belongs in the store: not ended, its source part not off, its run not gone."""
    if seconds_of(alarm["ends_at"]) <= now:
        return False
    source = SOURCES.get(alarm["source"])
    if source is None:
        return True
    if source["part"] and parts.get(source["part"]) is False:
        return False
    return not source["gone"](alarm["check"])


def shown(alarm, now):
    """Whether a chat shows the alarm now: not dismissed and not put off with Later."""
    return alarm["dismissed_at"] is None and not (alarm["later_until"] and seconds_of(alarm["later_until"]) > now)


def label(alarm, action):
    return ROW_LABELS.get(action) or SOURCES[alarm["source"]]["actions"][action][0]


def chat_session(alarm):
    """The session of the chat an alarm names, when it is one a step can take, or None."""
    session = (alarm.get("chat") or {}).get("session")
    return session if isinstance(session, str) and SUBJECT.fullmatch(session) else None


def row_actions(alarm):
    """The actions a chat offers for an alarm: the producer's own that its source's table knows, Later on a blocked
    alarm, and on any other alarm Open (when it names a chat) and Dismiss. At most MOST_BUTTONS."""
    table = (SOURCES.get(alarm["source"]) or {}).get("actions", {})
    own = [action for action in alarm["actions"] if action == LATER or action in table]
    added = [] if alarm["level"] == "blocked" else [OPEN] * bool(chat_session(alarm)) + [DISMISS]
    return (own + added)[:MOST_BUTTONS]


def code_of(alarm_id):
    """A short code for an alarm, which the owner can type where a button cannot be pressed."""
    return hashlib.sha256(alarm_id.encode()).hexdigest()[:CODE_LENGTH]


def typed_step(alarm):
    """The words that close the alarm when typed after the hub command, such as "alarm dismiss 3f0a", or None."""
    closing = next((action for action in (DISMISS, LATER) if action in row_actions(alarm)), None)
    return None if closing is None else f"alarm {closing} {code_of(alarm['id'])}"


def with_buttons(alarm):
    """The alarm as a chat draws it: each action it offers becomes a button that runs alarm act. Open brings the
    chat's tab to the front or prints the alarm in full, so the mod shows what it prints. typed is the step that
    closes it as words."""
    return dict(alarm, buttons=[{"action": action, "label": label(alarm, action),
                                 "args": ["alarm", "act", alarm["id"], action], "prints": action == OPEN}
                                for action in row_actions(alarm)], typed=typed_step(alarm))


def resolve_id(word):
    """The id of the stored alarm a typed word names, by its id or its code. A word that names none is returned as
    it is, so the step says no such alarm is open."""
    stored = read_store()[0]
    if find(stored, word) is not None:
        return word
    named = [alarm["id"] for alarm in stored if code_of(alarm["id"]) == word]
    if len(named) > 1:
        raise Refused(f"the code {word} names {len(named)} alarms, so press the button instead")
    return named[0] if named else word


def store_alarm(alarm_id, kind, text, now):
    """An error alarm from the store itself, about its own file."""
    return {"id": alarm_id, "source": STORE_SOURCE, "kind": kind, "level": "error", "chat": None, "text": text,
            "detail": None, "actions": [], "check": {}, "raised_at": clock.stamp(now), "updated_at": clock.stamp(now),
            "ends_at": clock.stamp(now + LIFETIME_HOURS * 3600), "dismissed_at": None, "later_until": None,
            "notified_at": None}


def open_alarms(now=None):
    """The alarms a chat shows now, worst level first and newest first within a level, each with its buttons.

    A pure view: it never writes, not even when it leaves out an ended alarm or reads a broken file. A broken file
    reads as one error alarm about it.
    """
    now = clock.epoch() if now is None else now
    stored, broken = read_store()
    if broken:
        # No buttons: a press would copy the broken file aside, then the store would refuse it again.
        return [dict(store_alarm(UNREADABLE_ID, "unreadable", UNREADABLE_TEXT, now), buttons=[], typed=None)]
    parts = running_parts({alarm["source"] for alarm in stored})
    live = [alarm for alarm in reversed(stored) if still_wanted(alarm, now, parts) and shown(alarm, now)]
    ordered = sorted(live, key=lambda alarm: (RANK[alarm["level"]], -seconds_of(alarm["raised_at"])))
    return [with_buttons(alarm) for alarm in ordered]


# the write steps

def keep_broken_copy(now):
    """Copy the broken file aside and return the copy's file name."""
    copy = f"{path()}.broken-{time.strftime(COPY_TIME, time.gmtime(now))}"
    shutil.copyfile(path(), copy)
    return os.path.basename(copy)


def write_step(change, sources=()):
    """Run change(alarms, now, parts) -> (alarms, answer) under the alarms lock and return its answer.

    parts says which parts run, for the stored alarms' sources and the extra sources named.

    change gets the stored alarms without the ended ones, those whose source part is off and those whose run is
    gone. The file is written only when the list changed. A broken file is first copied aside and replaced by one
    error alarm that names the copy.
    """
    with files.locked(LOCK, wait=LOCK_WAIT):
        now = clock.epoch()
        stored, broken = read_store()
        start = [store_alarm(BROKEN_ID, "broken_file", BROKEN_TEXT.format(copy=keep_broken_copy(now)), now)] \
            if broken else stored
        parts = running_parts({alarm["source"] for alarm in start} | set(sources))
        result, answer = change([alarm for alarm in start if still_wanted(alarm, now, parts)], now, parts)
        if broken or result != stored:
            files.write_json(path(), {"version": VERSION, "alarms": result})
        return answer


def find(alarms, alarm_id):
    return next((alarm for alarm in alarms if alarm["id"] == alarm_id), None)


def replaced(alarms, alarm):
    """The list with this alarm in place of the one with its id, or added at the end."""
    if find(alarms, alarm["id"]) is None:
        return [*alarms, alarm]
    return [alarm if old["id"] == alarm["id"] else old for old in alarms]


def wanted_alarm(alarm_id, source, kind, level, text, chat, detail, actions, subject):
    """The fields a producer sets, checked against the source's table. Raises Refused for anything outside it."""
    if source not in SOURCES:
        raise Refused(f"no alarm source named {source!r}")
    if not isinstance(alarm_id, str) or not alarm_id or not isinstance(kind, str) or not kind:
        raise Refused("an alarm needs an id and a kind")
    if level not in LEVELS:
        raise Refused(f"an alarm level is one of {', '.join(LEVELS)}, not {level!r}")
    if chat is not None and not isinstance(chat, dict):
        raise Refused("an alarm's chat is a name and a session")
    table = SOURCES[source]["actions"]
    actions = list(actions)
    if not all(isinstance(action, str) and action in table for action in actions):
        raise Refused(f"{source} alarms take only the actions {', '.join(table) or 'none'}")
    if len(actions) > MOST_ACTIONS or len(set(actions)) != len(actions):
        raise Refused(f"an alarm takes at most {MOST_ACTIONS} different actions")
    if (actions or subject is not None) and not (isinstance(subject, str) and SUBJECT.fullmatch(subject)):
        raise Refused("an alarm's subject holds only letters, digits, - and _")
    return {"id": alarm_id, "source": source, "kind": kind, "level": level, "chat": chat,
            "text": files.one_line(text)[:TEXT_CELLS],
            "full_text": files.one_line(text) if len(files.one_line(text)) > TEXT_CELLS else None,
            "detail": None if detail is None else str(detail),
            "actions": actions + ([LATER] if level == "blocked" else []),
            "check": {SOURCES[source]["subject"]: subject} if subject is not None else {}}


SAME_FIELDS = ("source", "kind", "level", "chat", "text", "full_text", "detail", "actions", "check", "ends_at")


def raised(alarms, wanted, ends_at, now, parts):
    """The list with the wanted alarm stored, and whether that alarm changed.

    An alarm of another kind or level starts afresh. A raise with no end keeps the end the alarm has, or gets
    LIFETIME_HOURS from now. A worse level or another kind shows a dismissed or put-off alarm again.
    """
    old = find(alarms, wanted["id"])
    fresh = old is None or (old["kind"], old["level"]) != (wanted["kind"], wanted["level"])
    worse = old is not None and (old["kind"] != wanted["kind"] or RANK[wanted["level"]] < RANK[old["level"]])
    if ends_at is not None:
        end = clock.stamp(ends_at)
    else:
        end = clock.stamp(now + LIFETIME_HOURS * 3600) if fresh else old["ends_at"]
    alarm = dict(wanted, ends_at=end, raised_at=clock.stamp(now) if fresh else old["raised_at"],
                 updated_at=clock.stamp(now),
                 **{field: None if old is None or worse else old[field]
                    for field in ("dismissed_at", "later_until", "notified_at")})
    if not still_wanted(alarm, now, parts):
        return [kept for kept in alarms if kept["id"] != wanted["id"]], False
    if old is not None and all(old.get(field) == alarm[field] for field in SAME_FIELDS) and not worse:
        return alarms, False
    return replaced(alarms, alarm), True


def raise_alarm(alarm_id, source, kind, level, text, chat=None, detail=None, actions=(), subject=None, ends_at=None):
    """Store an alarm, or update the one with this id.

    actions are names from the source's table, at most MOST_ACTIONS; subject is what their steps take, such as a
    fire id. ends_at is in epoch seconds. Returns True when the alarm changed, False when the raise changed nothing
    or the alarm's source part is off. Raises Refused for a source, action or subject outside the table.
    """
    wanted = wanted_alarm(alarm_id, source, kind, level, text, chat, detail, actions, subject)
    return write_step(lambda alarms, now, parts: raised(alarms, wanted, ends_at, now, parts), sources=(source,))


def source_set(alarms, source, wanted, id_prefix, now, parts):
    """The list where this source's alarms under id_prefix are exactly the wanted ones, and how many changed."""
    def owned(alarm):
        return alarm["source"] == source and alarm["id"].startswith(id_prefix)
    wanted_ids = {entry["alarm"]["id"] for entry in wanted}
    kept = [alarm for alarm in alarms if not owned(alarm) or alarm["id"] in wanted_ids]

    def fold(state, entry):
        result, changed = raised(state[0], entry["alarm"], entry["ends_at"], now, parts)
        return result, state[1] + int(changed)
    result, changed = functools.reduce(fold, wanted, (kept, 0))
    return result, changed + len(alarms) - len(kept)


def set_source(source, wanted, id_prefix=""):
    """Make this source's alarms whose ids start with id_prefix exactly the wanted ones, in one write step.

    wanted is a list of dicts of raise_alarm's keywords. Each is checked as raise_alarm checks it, and any other
    alarm of the source under the prefix is dropped. A producer that knows all its alarms at once calls this
    instead of a raise per alarm, so a held lock costs one wait. Returns how many alarms changed.
    """
    checked = [{"alarm": wanted_alarm(entry["alarm_id"], source, entry["kind"], entry["level"], entry["text"],
                                      entry.get("chat"), entry.get("detail"), entry.get("actions", ()),
                                      entry.get("subject")),
                "ends_at": entry.get("ends_at")} for entry in wanted]
    return write_step(lambda alarms, now, parts: source_set(alarms, source, checked, id_prefix, now, parts),
                      sources=(source,))


def clear_alarm(alarm_id):
    """Take the alarm with this id out. Returns whether there was one."""
    return write_step(lambda alarms, now, parts: (
        [alarm for alarm in alarms if alarm["id"] != alarm_id], find(alarms, alarm_id) is not None))


def clear_source(source, id_prefix=None):
    """Take every alarm of this source out, or only those whose id starts with id_prefix. Returns how many."""
    def gone(alarm):
        return alarm["source"] == source and alarm["id"].startswith(id_prefix or "")
    return write_step(lambda alarms, now, parts: (
        [alarm for alarm in alarms if not gone(alarm)], sum(1 for alarm in alarms if gone(alarm))))


def marked(alarm_id, change):
    """A write step that sets fields on one alarm: change(alarm, now) returns them. Returns whether it was there."""
    def step(alarms, now, parts):
        alarm = find(alarms, alarm_id)
        if alarm is None:
            return alarms, False
        return replaced(alarms, dict(alarm, **change(alarm, now))), True
    return write_step(step)


def dismiss(alarm_id):
    """Hide an alarm in every chat until it is raised again at a worse level. Refused for a blocked alarm,
    which waits for its owner and can only be put off with Later. A source that keeps its own record of dismissals
    hears of it once the lock is let go."""
    dismissed = []

    def change(alarm, now):
        if alarm["level"] == "blocked":
            raise Refused(f"the alarm {alarm_id} is blocked and waits for you, so it can only be put off with Later")
        dismissed.append(alarm)
        return {"dismissed_at": clock.stamp(now), "updated_at": clock.stamp(now)}
    done = marked(alarm_id, change)
    told = [(SOURCES.get(alarm["source"]) or {}).get("dismissed") for alarm in dismissed]
    for alarm, tell in zip(dismissed, told):
        if tell:
            tell(alarm)
    return done


def later(alarm_id, hours=LATER_HOURS):
    """Hide a blocked alarm for hours. Refused for any other alarm, which dismiss hides instead."""
    def change(alarm, now):
        if alarm["level"] != "blocked":
            raise Refused(f"Later is only for a blocked alarm, and {alarm_id} is {alarm['level']}")
        return {"later_until": clock.stamp(now + hours * 3600), "updated_at": clock.stamp(now)}
    return marked(alarm_id, change)


def mark_notified(alarm_id):
    """Note that the owner was told about this alarm, so the coordinator tells them once."""
    return marked(alarm_id, lambda alarm, now: {"notified_at": alarm["notified_at"] or clock.stamp(now)})


def step_for(alarm, action):
    """The step an action of this alarm runs, from its source's table. Raises Refused for anything else, such as
    an action someone wrote into the file by hand."""
    if action not in row_actions(alarm):
        raise Refused(f"the alarm {alarm['id']} has no action {action!r}")
    if action == DISMISS:
        return ["alarm", "dismiss", alarm["id"]]
    if action == OPEN:
        return ["alarm", OPEN, alarm["id"]]
    if action == LATER:
        if alarm["level"] != "blocked":
            raise Refused(f"Later is only for a blocked alarm, and {alarm['id']} is {alarm['level']}")
        return ["alarm", "later", alarm["id"]]
    source = SOURCES.get(alarm["source"]) or {"actions": {}, "subject": None}
    if action not in source["actions"]:
        raise Refused(f"{alarm['source']} alarms have no action {action!r}")
    subject = alarm["check"].get(source["subject"])
    if not (isinstance(subject, str) and SUBJECT.fullmatch(subject)):
        raise Refused(f"the alarm {alarm['id']} names no subject its step can take")
    return [word.format(subject=subject) for word in source["actions"][action][1]]


def run_step(args):
    """Run one hub step, as the mod runs a button, and return its exit code."""
    return subprocess.run([sys.executable, "-I", files.STEP, *args], stdin=subprocess.DEVNULL).returncode


def act(alarm_id, action, run=run_step):
    """Run the step behind one of an alarm's buttons and return what run returns.

    The action is checked against the alarm and its source's table under the alarms lock. The lock is let go
    before the step runs, so a step that takes the schedule lock, or the alarms lock again, never waits on it.
    """
    def checked(alarms, now, parts):
        alarm = find(alarms, alarm_id)
        if alarm is None:
            raise Refused(f"no open alarm named {alarm_id}")
        return alarms, step_for(alarm, action)
    return run(write_step(checked))


# the coordinator check: a chat that sees the coordinator's heartbeat go stale asks here

def heartbeat_path():
    """The file the coordinator chat's mod stamps every 30 s. Other chats only look at its time."""
    return files.state_path(os.path.join(FOLDER, HEARTBEAT_NAME))


def waiting_jobs():
    """How many scheduled jobs the owner added, which wait for the coordinator to hand them out. A one-time job waits
    until its run is over."""
    from . import schedule

    fires = schedule.read_fires()
    return sum(1 for event in schedule.read_events()
               if not event.get("proposed") and not event.get("paused") and not schedule.once_over(event, fires))


def coordinator_down_text(jobs):
    return (f"The coordinator chat is not running, so {jobs} scheduled job waits." if jobs == 1 else
            f"The coordinator chat is not running, so {jobs} scheduled jobs wait.")


def coordinator_down_stored():
    return find(read_store()[0], COORDINATOR_DOWN_ID) is not None


def coordinator_check(flags):
    """Raise the no-coordinator alarm when the coordinator part runs, no coordinator chat does and jobs wait, and
    clear it otherwise. Returns the alarm's text when this call raised it anew, so the calling chat tells the owner
    once, or None. When the chat listing fails, nobody can tell whether the coordinator runs, so nothing changes."""
    from . import mail, sessions

    # The coordinator chat's mod stamps its heartbeat here, and the folder otherwise exists only after a store.
    os.makedirs(os.path.dirname(heartbeat_path()), exist_ok=True)
    jobs = waiting_jobs() if flags.get("coordinator.schedule", {}).get("runs") else 0
    rows = sessions.listing() if jobs else []
    if rows is None:
        return None
    if jobs == 0 or mail.coordinator_running(flags, rows):
        clear_alarm(COORDINATOR_DOWN_ID)
        return None
    text = coordinator_down_text(jobs)
    had = find(read_store()[0], COORDINATOR_DOWN_ID)
    # While the coordinator stays away its alarm stays too, dismissed or not. Its end moves only once half its time
    # is over, so most checks write nothing and no chat rereads for them.
    now = clock.epoch()
    half_over = had is not None and seconds_of(had["ends_at"]) - now < LIFETIME_HOURS * 3600 / 2
    changed = raise_alarm(COORDINATOR_DOWN_ID, COORDINATOR_SOURCE, "no_coordinator", "error", text,
                          ends_at=now + LIFETIME_HOURS * 3600 if half_over else None)
    return text if changed and had is None else None


# Open: the words it prints. Open brings the alarm's chat to the front, or shows the alarm in full.

MEANINGS = {
    "blocked": "Blocked means a job waits for you and does not go on until you choose.",
    "error": "Error means something hub runs failed. It stays until the cause is gone or you dismiss it.",
    "warning": "Warning means something may need a look. Nothing has stopped.",
}
OPEN_MOVED_TEXT = "hub brought the chat {name} to the front."
OPEN_IN_FRONT_TEXT = "The chat {name} is in front already, so here is the alarm in full."
OPEN_NO_TAB_TEXT = "The chat {name} has no tab hub can bring to the front, so here is the alarm in full."
OPEN_UNNAMED_CHAT = "the alarm names"
OPEN_DISMISS_TEXT = "/{command} alarm dismiss {code} dismisses it in every chat."


def in_full(alarm):
    """The lines that tell the whole alarm: its full text, its cause, what its level means and, when it has
    Dismiss, the words that dismiss it."""
    from . import doctor

    command = doctor.command_in_use() or doctor.WANTED_COMMAND
    code = code_of(alarm["id"])
    lines = [f"{MARKS[alarm['level']]} {alarm.get('full_text') or alarm['text']}"]
    lines += [alarm["detail"]] if alarm.get("detail") else []
    lines += [MEANINGS[alarm["level"]]]
    lines += [OPEN_DISMISS_TEXT.format(command=command, code=code)] if DISMISS in row_actions(alarm) else []
    return lines


def focused_chat(alarm):
    """Bring the tab or pane of the chat the alarm names to the front. Returns "moved" when it did, "in front"
    when that chat is in front already, else None."""
    from .adapters import terminal

    record = sessions.record(chat_session(alarm) or "")
    if not sessions.is_alive(record):
        return None
    location = terminal.locate(record, os.environ.get("HUB_TMUX_SERVER"))
    if location is None:
        return None
    if terminal.in_front(location):
        return "in front"
    return "moved" if terminal.focus(location) else None


def opened(alarm_id, now=None):
    """alarm open, the step behind an alarm's Open button. When the chat it names runs in a tab or pane hub can
    find, that tab comes to the front and one line says so. Otherwise it prints the alarm in full, after one line
    that says why no tab moved. It changes nothing in the store. Raises Refused when no open alarm has the id."""
    now = clock.epoch() if now is None else now
    alarm = find(open_alarms(now), alarm_id)
    if alarm is None:
        raise Refused(f"no open alarm named {alarm_id}")
    name = files.one_line((alarm.get("chat") or {}).get("name") or "") or OPEN_UNNAMED_CHAT
    found = focused_chat(alarm) if chat_session(alarm) else None
    if found == "moved":
        print(OPEN_MOVED_TEXT.format(name=name), flush=True)
        return 0
    why = (OPEN_IN_FRONT_TEXT if found == "in front" else OPEN_NO_TAB_TEXT).format(name=name)
    print("\n".join([why, *in_full(alarm)]), flush=True)
    return 0


# the band's view: the screen block every chat draws

MARKS = {"blocked": "⊘", "error": "✗", "warning": "⚠"}
ROWS_SHOWN = 3
LINE_CELLS = 40
CHECKS_ID = "checks:failed"
MORE_TEXT = "+{count} more · /hub alarms"
NONE_OPEN_TEXT = "No alarms are open."


def checks_text(failed):
    return (f"{failed} setup check failed. /hub doctor shows it." if failed == 1 else
            f"{failed} setup checks failed. /hub doctor shows them.")


def checks_alarm(failed, now):
    """The failed setup checks as one error alarm the view adds. It is not stored and has no buttons. It leaves when
    the doctor runs again and finds no problem, or a day after the doctor's last run."""
    alarm = store_alarm(CHECKS_ID, "failed_checks", checks_text(failed), now)
    return dict(alarm, source="checks", buttons=[], typed=None)


def counts_of(alarms):
    return {level: sum(1 for alarm in alarms if alarm["level"] == level) for level in LEVELS}


def counts_text(counts):
    return " ".join(f"{MARKS[level]}{counts[level]}" for level in LEVELS if counts[level])


def view_row(alarm):
    from . import board

    text = f"{MARKS[alarm['level']]} {alarm['text']}"
    return {"id": alarm["id"], "level": alarm["level"], "text": text, "cells": board.cells(text),
            "buttons": alarm["buttons"], "typed": alarm["typed"]}


def short_line(shown_alarms, counts):
    """The counts and the worst alarm in at most LINE_CELLS cells, for the line above a question dialog and the
    status line under the prompt. None when no alarm shows."""
    from . import board

    if not shown_alarms:
        return None
    return board.cut_cells(f"{counts_text(counts)} · {shown_alarms[0]['text']}", LINE_CELLS)


def later_ends(now):
    """When each Later that hides an alarm now runs out, in epoch seconds. An alarm that ends before its Later does
    not come back, so it is left out."""
    return [seconds_of(alarm["later_until"]) for alarm in read_store()[0]
            if alarm["dismissed_at"] is None and alarm["later_until"]
            and now < seconds_of(alarm["later_until"]) < seconds_of(alarm["ends_at"])]


def band_view(failed_checks=0, now=None, checks_end=None):
    """What a chat draws: up to ROWS_SHOWN rows worst first, the rest as "+N more", the counts, the short line, the
    blocked and error alarms the owner was not told about yet (warnings are never pushed), and when the rows next
    change on their own, in epoch seconds: an alarm ends, a Later runs out, or the failed checks stop counting at
    checks_end. Never writes."""
    from . import board

    now = clock.epoch() if now is None else now
    stored = open_alarms(now)
    checks = [checks_alarm(failed_checks, now)] if failed_checks else []
    shown_alarms = sorted(stored + checks, key=lambda alarm: RANK[alarm["level"]])
    counts = counts_of(shown_alarms)
    hidden = len(shown_alarms) - ROWS_SHOWN
    ends = [seconds_of(alarm["ends_at"]) for alarm in stored if alarm["id"] != UNREADABLE_ID] + later_ends(now) + \
        ([checks_end] if checks else [])
    return {
        "rows": [view_row(alarm) for alarm in shown_alarms[:ROWS_SHOWN]],
        "more": MORE_TEXT.format(count=hidden) if hidden > 0 else None,
        "counts": counts,
        "counts_text": counts_text(counts),
        "counts_cells": board.cells(counts_text(counts)),
        "line": short_line(shown_alarms, counts),
        "new": [{"id": alarm["id"], "text": alarm["text"]} for alarm in stored
                if alarm["level"] != "warning" and alarm["notified_at"] is None],
        "ends": min((end for end in ends if end is not None), default=None),
        "file": path(),
        "heartbeat": heartbeat_path(),
    }


def listing(failed_checks=0, now=None):
    """/hub alarms: every open alarm, one line each with its buttons' labels and the words that close it."""
    from . import doctor

    now = clock.epoch() if now is None else now
    stored = open_alarms(now) + ([checks_alarm(failed_checks, now)] if failed_checks else [])
    ordered = sorted(stored, key=lambda alarm: RANK[alarm["level"]])
    command = doctor.command_in_use()
    lines = [" ".join([f"{MARKS[alarm['level']]} {alarm['text']}",
                       *(f"[ {button['label'].lower()} ]" for button in alarm["buttons"]),
                       *([f"· type /{command} {alarm['typed']}"] if alarm["typed"] and command else [])])
             for alarm in ordered]
    return "\n".join(lines) if lines else NONE_OPEN_TEXT

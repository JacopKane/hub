"""hub's one alarm store: what went wrong, or waits for the owner, for every chat's band to show.

Producers, such as the coordinator's schedule, raise and clear alarms here. The alarm widget reads them with
open_alarms, which never writes. The file is <state>/alarms/alarms.json, {"version": 1, "alarms": [...]}.

The rules the store keeps:

- Writes happen only in the write steps below, under the alarms lock, which gives up after LOCK_WAIT seconds
  with TimeoutError. Lock order: the schedule lock first, then the alarms lock, never the other way. Nothing here
  takes the schedule lock, and a source's check reads its records without one.
- A raise that changes nothing writes nothing, so no chat rereads the file.
- A button runs only a step from its source's fixed table in SOURCES. A producer names actions, and the store
  writes the labels. A button holds only ["alarm", "act", <id>, <action>]. act checks the action again under the
  lock, lets go of the lock, and only then runs the step.
- Every alarm has an end time. An alarm that has ended, whose source part is off or whose run is gone leaves the
  view at once and the file at the next write.
- A broken file is copied aside at the next write, the store starts over, and one error alarm names the copy.
"""
import calendar
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import time

from . import clock, files, resolve, settings, tree as tree_module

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
STORE_SOURCE = "alarms"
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


def never_gone(check):
    return False


SOURCES = {
    "schedule": {"part": "coordinator.schedule", "subject": "fire", "gone": schedule_run_gone, "actions": {
        "retry": ("Try again", ("schedule", "decide", "{subject}", "run")),
        "run_now": ("Run now", ("schedule", "decide", "{subject}", "run")),
        "skip": ("Skip", ("schedule", "decide", "{subject}", "skip")),
    }},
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
    return LATER_LABEL if action == LATER else SOURCES[alarm["source"]]["actions"][action][0]


def with_buttons(alarm):
    """The alarm as a chat draws it: each action the store's table knows becomes a button that runs alarm act."""
    table = (SOURCES.get(alarm["source"]) or {}).get("actions", {})
    return dict(alarm, buttons=[{"action": action, "label": label(alarm, action),
                                 "args": ["alarm", "act", alarm["id"], action]}
                                for action in alarm["actions"] if action == LATER or action in table])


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
        return [with_buttons(store_alarm(UNREADABLE_ID, "unreadable", UNREADABLE_TEXT, now))]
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
            "text": files.one_line(text)[:TEXT_CELLS], "detail": None if detail is None else str(detail),
            "actions": actions + ([LATER] if level == "blocked" else []),
            "check": {SOURCES[source]["subject"]: subject} if subject is not None else {}}


SAME_FIELDS = ("source", "kind", "level", "chat", "text", "detail", "actions", "check", "ends_at")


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
    which waits for its owner and can only be put off with Later."""
    def change(alarm, now):
        if alarm["level"] == "blocked":
            raise Refused(f"the alarm {alarm_id} is blocked and waits for you, so it can only be put off with Later")
        return {"dismissed_at": clock.stamp(now), "updated_at": clock.stamp(now)}
    return marked(alarm_id, change)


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
    if action not in alarm["actions"]:
        raise Refused(f"the alarm {alarm['id']} has no action {action!r}")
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

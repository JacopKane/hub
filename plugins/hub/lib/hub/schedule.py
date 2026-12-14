"""The coordinator's schedule: recurring jobs the coordinator chat sends to other chats at their time.

The pure core is here: the cron subset, the slots of a cron line, the claim of missed slots, the fire states a
take hands out and the alarms the records call for. The records live in <state>/schedule:

- events/<id>.json, one job: {id, title, target, session, work, cron, deadline, done_within, proposed,
  last_slot, created}. A proposed job runs only after the owner picks Add.
- fires.jsonl, one JSON line per change of one run of a job (a fire); the newest line per id wins. A fire id is
  <event id>-<slot as UTC %Y%m%d%H%M>.

Every change happens under the schedule lock (LOCK). The alarms lock is taken only while it is held, never the
other way. The step that runs the core is parts/coordinator/schedule_cli.py.
"""
import datetime
import json
import os
import re
import secrets
import time

from . import clock, files
from .clock import local as local_moment  # by name, since the privacy scan takes the dotted call for a host name

LOCK = "schedule.lock"
FOLDER = "schedule"
LEASE = 120  # seconds a handed-out attempt belongs to the coordinator that took it
RETRY = 60  # seconds a refused send waits before the next attempt
RESUME_LIMIT = 180  # seconds a closed chat has to show in the listing after its resume started
DATED_GRACE = 300  # seconds a job with a date or a deadline may wait to be claimed, and then to go out, on its own
CATCH_UP_HOURS = 12  # a missed slot later than this is skipped; option coordinator.schedule.catch_up_hours
START_WITHIN = 600  # seconds a sent job has to run its start mark before the not started warning
DONE_WITHIN_MINUTES = 120  # minutes a started job has to run its done mark before the not done error
CLOSE_KEEP = 900  # seconds a reopened chat waits for restart before it is kept open for good
ALARM_DAYS = 1  # days an alarm with an end shows
SEARCH_YEARS = 5  # how far ahead a cron line may name its next slot
COMPACT_LINES = 2000  # fires.jsonl is rewritten past this many lines
KEEP_DAYS = 60  # days of fires a rewrite keeps
TITLE_CELLS = 80  # the longest job title, so alarms and the start line can show it whole
WORK_CELLS = 1000  # the longest work, so the owner reads all of it in the add dialog
DEADLINE_CELLS = 80  # the longest deadline, which the add dialog and the late note show whole
FIRE_STAMP = "%Y%m%d%H%M"
ALARM_PREFIX = "schedule:"
PRE_START = ("claimed", "live", "resuming", "taken", "delivered", "waiting")
FINISHED = ("done", "skipped")
UNSENT = ("claimed", "live", "resuming", "waiting", "unreachable", "decision")  # pause skips these
REOPENED_FIELDS = ("reopened", "reopened_pid", "resuming_since", "session", "lost")  # the chat hub reopened for a run
EVENT_FIELDS = ("id", "title", "target", "work", "cron")
FIRE_FIELDS = ("id", "event", "slot", "state", "attempt", "claimed_at")
TEXT_DIR = os.path.join(files.PARTS_DIR, "coordinator", "text")


# the cron subset: five fields, each a list of *, */n, a, a-b, a-b/n or a/n

FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day", 1, 31), ("month", 1, 12), ("weekday", 0, 7))
ITEM = re.compile(r"^(\*|\d+(?:-\d+)?)(?:/(\d+))?$")


def field_values(item, low, high):
    found = ITEM.match(item)
    if not found:
        raise ValueError(f"the cron item {item!r} is not *, a number, a range or a step")
    span, step = found.group(1), int(found.group(2) or 1)
    if span == "*":
        start, end = low, high
    elif "-" in span:
        start, end = (int(part) for part in span.split("-"))
    else:
        start, end = int(span), (high if found.group(2) else int(span))
    if step < 1 or not low <= start <= end <= high:
        raise ValueError(f"the cron item {item!r} is outside {low}-{high}")
    return set(range(start, end + 1, step))


def parse_cron(line):
    """The cron line as {minute, hour, day, month, weekday: sets, day_star, weekday_star}. Raises ValueError."""
    words = str(line).split()
    if len(words) != len(FIELDS):
        raise ValueError("a cron line has five fields: minute, hour, day, month and weekday")
    sets = {name: set().union(*(field_values(item, low, high) for item in word.split(",")))
            for (name, low, high), word in zip(FIELDS, words)}
    return dict(sets, weekday={value % 7 for value in sets["weekday"]},
                day_star=words[2].startswith("*"), weekday_star=words[4].startswith("*"))


def day_matches(cron, date):
    """Cron's day rule: with both day fields restricted either one matches, else both must."""
    if date.month not in cron["month"]:
        return False
    by_day = date.day in cron["day"]
    by_weekday = (date.weekday() + 1) % 7 in cron["weekday"]
    if not cron["day_star"] and not cron["weekday_star"]:
        return by_day or by_weekday
    return by_day and by_weekday


def local_epoch(date, hour, minute, zone):
    """The time in epoch seconds. An hour that comes twice when the clocks go back always means its first one, since
    time.mktime may name the second one in another process and a job would run twice."""
    return datetime.datetime(date.year, date.month, date.day, hour, minute, tzinfo=clock.zone(zone)).timestamp()


def slots_after(cron, after, zone=""):
    """Every slot of the cron line later than after, in order, for SEARCH_YEARS. Walks dates, not minutes."""
    first = local_moment(after, zone).date()
    for offset in range(SEARCH_YEARS * 366 + 1):
        date = first + datetime.timedelta(days=offset)
        if not day_matches(cron, date):
            continue
        day_slots = sorted(local_epoch(date, hour, minute, zone) for hour in cron["hour"] for minute in cron["minute"])
        yield from (slot for slot in day_slots if slot > after)


def next_slots(cron, after, count, zone=""):
    found = []
    for slot in slots_after(cron, after, zone):
        found.append(slot)
        if len(found) == count:
            return found
    raise ValueError(f"the cron line names no slot in the next {SEARCH_YEARS} years")


def slots_between(cron, after, until, zone=""):
    """The slots in (after, until]."""
    found = []
    for slot in slots_after(cron, after, zone):
        if slot > until:
            break
        found.append(slot)
    return found


def slot_text(seconds, zone=""):
    """A slot as "Tue 8 Dec 10:04", in local time."""
    moment = local_moment(seconds, zone)
    return f"{moment:%a} {moment.day} {moment:%b} {moment:%H:%M}"


# texts

def say(name, **values):
    with open(os.path.join(TEXT_DIR, name + ".md"), encoding="utf-8") as handle:
        line = files.fill_step(handle.read().strip())
    return line.format(**values) if values else line


def reason_text(reason):
    lines = say("schedule_reasons").splitlines()
    table = dict(line.split("=", 1) for line in lines if "=" in line)
    return table.get(reason, table["launch_failed"])


# the records

def folder():
    return files.state_path(FOLDER)


def events_folder():
    return os.path.join(folder(), "events")


def event_path(event_id):
    return os.path.join(events_folder(), event_id + ".json")


def fires_path():
    return os.path.join(folder(), "fires.jsonl")


def log_path(fire_id):
    return os.path.join(folder(), "logs", fire_id + ".log")


def readable_json(path):
    try:
        return files.read_json(path)
    except (OSError, ValueError):
        return None


def is_event(event):
    return isinstance(event, dict) and all(isinstance(event.get(field), str) for field in EVENT_FIELDS)


def read_events():
    """The jobs, oldest first. A file that is not JSON or lacks a job's fields is left out, so it never stops the
    others."""
    names = sorted(os.listdir(events_folder())) if os.path.isdir(events_folder()) else []
    found = (readable_json(os.path.join(events_folder(), name)) for name in names if name.endswith(".json"))
    return sorted(filter(is_event, found), key=lambda event: event.get("created") or 0)


def read_event(event_id):
    return files.read_json(event_path(event_id)) if re.fullmatch(r"[a-z0-9-]+", str(event_id)) else None


def write_event(event):
    files.write_json(event_path(event["id"]), event)


def remove_event(event_id):
    try:
        os.remove(event_path(event_id))
        return True
    except FileNotFoundError:
        return False


def parsed(line):
    try:
        return json.loads(line)
    except ValueError:
        return None


def is_fire(record):
    return isinstance(record, dict) and all(field in record for field in FIRE_FIELDS)


def read_fire_lines():
    """The fire records, one per line. A line that is not JSON or lacks a fire's fields, such as one cut off by a
    crash, is left out, so it never hides the other runs. The cut may fall inside one letter."""
    try:
        with open(fires_path(), encoding="utf-8", errors="replace") as handle:
            return list(filter(is_fire, (parsed(line) for line in handle if line.strip())))
    except FileNotFoundError:
        return []


def newest_per_id(lines):
    return {record["id"]: record for record in lines}


def read_fires():
    return newest_per_id(read_fire_lines())


def compacted(fires, now):
    return [record for record in fires.values() if now - record.get("slot", now) <= KEEP_DAYS * 86400]


def ends_in_cut_line():
    try:
        with open(fires_path(), "rb") as handle:
            return handle.read()[-1:] not in (b"", b"\n")
    except FileNotFoundError:
        return False


def save_fires(changed, now):
    """Append the changed fire records, and rewrite the file once it passes COMPACT_LINES lines."""
    if ends_in_cut_line():
        files.append_text(fires_path(), "\n")  # a line cut off by a crash stays on its own
    for record in changed:
        files.append_line(fires_path(), record)
    lines = read_fire_lines()
    if len(lines) > COMPACT_LINES:
        files.write_text(fires_path(), "".join(json.dumps(record, sort_keys=True) + "\n"
                                               for record in compacted(newest_per_id(lines), now)))


def run_gone(fire_id):
    """Whether an alarm's fire is gone: the schedule holds fires and none with this id, or its job was removed.
    Reads without the schedule lock."""
    if not os.path.exists(fires_path()):
        return False
    record = read_fires().get(fire_id)
    return record is None or not os.path.exists(event_path(record["event"]))


# the pure core

def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")[:30].strip("-") or "job"


def job_problem(title, target, work, deadline=""):
    """Why a job's words can not be proposed, or None. Each is one clean line already."""
    if not title:
        return "a job needs a title"
    if not target:
        return "a job needs the name of the chat it runs in"
    if not work:
        return "a job needs work to send"
    if len(title) > TITLE_CELLS:
        return f"a job's title is at most {TITLE_CELLS} characters"
    if len(work) > WORK_CELLS:
        return f"a job's work is at most {WORK_CELLS} characters, so the owner can read all of it in the dialog"
    if len(deadline) > DEADLINE_CELLS:
        return f"a job's deadline is at most {DEADLINE_CELLS} characters"
    return None


def new_event(title, target, session, work, cron, deadline, now):
    return {"id": f"{slug(title)}-{secrets.token_hex(2)}", "title": title, "target": target, "session": session,
            "work": work, "cron": cron, "deadline": deadline, "done_within": DONE_WITHIN_MINUTES, "proposed": True,
            "last_slot": None, "created": now}


def fire_id(event_id, slot):
    return f"{event_id}-{time.strftime(FIRE_STAMP, time.gmtime(slot))}"


def alarm_id(fire):
    return ALARM_PREFIX + fire["event"] + ":" + time.strftime(FIRE_STAMP, time.gmtime(fire["slot"]))


def new_fire(event, slot, state, now, **extra):
    return dict({"id": fire_id(event["id"], slot), "event": event["id"], "slot": slot, "state": state,
                 "attempt": 0, "claimed_at": now, "lease": None, "next_try": None, "worker": None,
                 "reopened": False, "reason": None, "session": event.get("session"), "started_at": None,
                 "done_at": None, "result": None, "line": None, "noted": False, "close": None}, **extra)


def claimed(event, fires, now, catch_up_hours, zone=""):
    """The event with its last slot moved up, and the fire for its newest missed slot, or None.

    Missed slots fold into the newest. A job with a deadline that is late past DATED_GRACE waits for the owner's
    decision; any other job later than catch_up_hours is skipped; else it is claimed to run once. A paused job
    claims nothing.
    """
    if event.get("proposed") or event.get("paused") or event.get("last_slot") is None:
        return event, None
    slots = slots_between(parse_cron(event["cron"]), event["last_slot"], now, zone)
    if not slots:
        return event, None
    newest = slots[-1]
    moved = dict(event, last_slot=newest)
    if fire_id(event["id"], newest) in fires:
        return moved, None
    late = now - newest
    if event.get("deadline") and late > DATED_GRACE:
        return moved, new_fire(event, newest, "decision", now)
    if late > catch_up_hours * 3600:
        return moved, new_fire(event, newest, "skipped", now, reason="late", skipped_at=now)
    return moved, new_fire(event, newest, "claimed", now)


def held_for_pause(fire, now):
    """The fire skipped because its job was paused, when it has not gone out yet, else as it is."""
    return dict(fire, state="skipped", reason="paused", skipped_at=now) if fire["state"] in UNSENT else fire


def resume_expired(fire, now, awake):
    """A resuming fire past RESUME_LIMIT becomes unreachable, because its chat never showed.

    awake is clock.awake(), so the time the machine slept does not count. After a reboot that clock starts again, and
    the wall clock counts."""
    since = fire.get("resuming_awake")
    waited = now - (fire.get("resuming_since") or now) if since is None or awake < since else awake - since
    if fire["state"] == "resuming" and waited > RESUME_LIMIT:
        return dict(fire, state="unreachable", reason="never_showed", noted=False)
    return fire


def ready_to_hand_out(fire, now):
    state = fire["state"]
    return state in ("claimed", "live") or (state == "waiting" and (fire.get("next_try") or 0) <= now) or \
        (state == "taken" and ((fire.get("lease") or {}).get("until") or 0) <= now)


def folded(runs, now):
    """One job's runs that have not gone out, oldest first, with all but the newest skipped, as a claim folds missed
    slots. The newest takes over the chat hub reopened for an older one, so hub still closes it after the job."""
    *older, newest = sorted(runs, key=lambda fire: fire["slot"])
    for fire in older:
        if fire.get("reopened"):
            newest = dict(newest, **{name: fire[name] for name in REOPENED_FIELDS if name in fire})
    return [*(dict(fire, state="skipped", reason="folded", skipped_at=now) for fire in older), newest]


def late_to_hand_out(fire, event, now, catch_up_hours):
    """The claimed run as it is, or as claimed() would have it when it waited too long to go out since its claim or
    since the owner chose to run it, such as while the machine slept or the chat listing failed."""
    waited = now - fire["claimed_at"]
    if event.get("deadline") and waited > DATED_GRACE:
        return dict(fire, state="decision", noted=False)
    if waited > catch_up_hours * 3600:
        return dict(fire, state="skipped", reason="late", skipped_at=now)
    return fire


def ready_runs(fires, events, now, catch_up_hours):
    """The fires with each job's waiting runs folded into one and checked for lateness again, and the ones to hand out.

    A job whose chat still reopens for one run waits, so its next run does not go out beside that one."""
    jobs = {}
    for fire in fires.values():
        if fire["event"] in events and not events[fire["event"]].get("paused") and \
                (fire["state"] in ("resuming", "waiting") or ready_to_hand_out(fire, now)):
            jobs.setdefault(fire["event"], []).append(fire)
    checked = []
    for event_id, runs in jobs.items():
        if not any(fire["state"] == "resuming" for fire in runs):
            *older, newest = folded(runs, now)
            checked += [*older, late_to_hand_out(newest, events[event_id], now, catch_up_hours)]
    return dict(fires, **{fire["id"]: fire for fire in checked}), \
        [fire for fire in checked if ready_to_hand_out(fire, now)]


def handed_out(fire, event, session, caller, now):
    """The fire as taken by this chat, and the send. Only the chat hub reopened for it still counts as reopened."""
    attempt = fire["attempt"] + 1
    reopened = bool(fire.get("reopened")) and session == fire.get("session")
    record = dict(fire, state="taken", attempt=attempt, session=session, reopened=reopened, next_try=None,
                  lease={"session": caller, "until": now + LEASE})
    text = say("schedule_work", fire=fire["id"], title=event["title"], attempt=attempt, work=event["work"])
    return record, {"fire": fire["id"], "attempt": attempt, "session": session, "text": text}


def alarm_for(fire, event, now, catch_up_hours, zone=""):
    """The alarm this fire calls for now, as raise_alarm's keywords, or None."""
    state, title, target = fire["state"], event["title"], event["target"]
    base = {"alarm_id": alarm_id(fire), "chat": {"name": target, "session": fire.get("session")},
            "subject": fire["id"]}
    day = ALARM_DAYS * 86400
    if state in PRE_START and now - fire["claimed_at"] > START_WITHIN:
        return dict(base, kind="not_started", level="warning", ends_at=fire["claimed_at"] + day,
                    text=say("schedule_alarm_not_started", title=title, target=target, minutes=START_WITHIN // 60))
    done_within = event.get("done_within") or DONE_WITHIN_MINUTES
    if state == "started" and now - fire["started_at"] > done_within * 60:
        return dict(base, kind="not_done", level="error", ends_at=fire["started_at"] + day,
                    text=say("schedule_alarm_not_done", title=title, target=target, minutes=done_within))
    if state == "done" and fire.get("result") == "failed":
        return dict(base, kind="failed", level="error", ends_at=fire["done_at"] + day,
                    text=say("schedule_alarm_failed", title=title, target=target, line=fire.get("line") or ""))
    if state == "unreachable":
        return dict(base, kind="unreachable", level="blocked", actions=["retry", "skip"],
                    text=say("schedule_alarm_unreachable", title=title, target=target,
                             reason=reason_text(fire.get("reason"))))
    if state == "decision":
        return dict(base, kind="missed_dated", level="blocked", actions=["run_now", "skip"],
                    text=say("schedule_alarm_decision", title=title, target=target, slot=slot_text(fire["slot"], zone)))
    if state == "skipped" and fire.get("reason") == "late":
        return dict(base, kind="skipped", level="warning", ends_at=fire["skipped_at"] + day,
                    text=say("schedule_alarm_skipped", title=title, target=target, slot=slot_text(fire["slot"], zone),
                             hours=format_number(catch_up_hours)))
    return None


def format_number(value):
    return int(value) if float(value).is_integer() else value


def wanted_alarms(fires, events, now, catch_up_hours, zone=""):
    """The schedule's alarms as the records call for them now, leaving out the ended ones."""
    found = (alarm_for(fire, events[fire["event"]], now, catch_up_hours, zone)
             for fire in fires.values() if fire["event"] in events)
    return [alarm for alarm in found if alarm and (alarm.get("ends_at") is None or alarm["ends_at"] > now)]


def note_for(fire, event, zone=""):
    """The note to the coordinator an unreachable or undecided fire calls for, as (title, body)."""
    if fire["state"] == "unreachable":
        body = say("schedule_note_unreachable", target=event["target"], title=event["title"], fire=fire["id"],
                   reason=reason_text(fire.get("reason")))
    else:
        body = say("schedule_note_decision", title=event["title"], target=event["target"],
                   slot=slot_text(fire["slot"], zone), deadline=event.get("deadline") or "", fire=fire["id"])
    return say("schedule_note_title"), body


def worker_result(code, error_text, output=""):
    """The fire state a resume worker writes from `chats resume`'s exit code, its error lines and its answer.

    The chat counts as reopened by hub only when that resume launched it, not when it already ran. A resume that
    started nothing because a restart ran or the chat listing failed is tried again at the next take. When Claude
    Code started a copy of the chat, or an earlier copy still runs, the fire goes on with the copy's session. It also
    keeps the line that says which saved options the chat lost."""
    if code == 0:
        copied = re.search(r"(?:as a copy|It runs) with the session ([\w-]+)", output)
        lost = re.search(r"^.+ is back(?: as a copy)?(?: without |\. hub ).+$", output, re.MULTILINE)
        return dict({"state": "live", "reopened": " is back. Send it the work" in output},
                    **({"session": copied.group(1)} if copied else {}), **({"lost": lost.group()} if lost else {}))
    if "A restart or shutdown runs now" in error_text or "could not read the chat listing" in error_text:
        return {"state": "claimed"}
    reasons = (("is gone", "folder_gone"), ("No named chat", "not_found"), ("did not show", "never_showed"))
    reason = next((name for words, name in reasons if words in error_text), "launch_failed")
    return {"state": "unreachable", "reason": reason, "noted": False}


def open_fires(fires):
    return [fire for fire in fires.values() if fire["state"] not in FINISHED]


def unfinished_runs(fires, events, now):
    """The open runs that can still end: runs of a job that exists, until their warnings end, and for as long as the
    owner's answer is open."""
    known = {event["id"] for event in events}
    return [fire for fire in open_fires(fires) if fire["event"] in known and
            (fire["state"] in ("unreachable", "decision") or now - fire["claimed_at"] <= ALARM_DAYS * 86400)]


def next_run(events, now, zone=""):
    """The soonest next slot of the approved jobs, or None."""
    upcoming = [next_slots(parse_cron(event["cron"]), max(now, event.get("last_slot") or now), 1, zone)[0]
                for event in events if not event.get("proposed")]
    return min(upcoming) if upcoming else None

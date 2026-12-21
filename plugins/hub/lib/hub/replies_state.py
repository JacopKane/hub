"""The reply watch's store and steps: the state file, the notes and the no-record lines.

    <state>/sweep/state.json     per watch job its watched folders and last records, salted hashes of told
                                 replies, the runs that sent a record and the no-record lines already given
    <state>/sweep/state.lock     held for each change

The folder is 0700 and each file 0600. Nothing is written before the first record hub takes. A note goes
through three saves. The state first holds the whole note as pending, under the id it will have. Then mail
writes the note and leaves its notice. Then the state drops its copy, so plain names are only in the note. A
step that stopped between two saves is finished at the next record or prompt, under the same id.

A record counts only for a run of an Added watch job that its chat started and has not ended. The schedule's
own files say which runs those are, and this module never changes them.
"""
import contextlib
import os
import secrets
import time

from . import clock, files, mail, replies, schedule

PART = "sweep"
CHILD = "sweep.replies"
FOLDER = "sweep"
STATE_NAME = "state.json"
DAMAGED_NAME = "state.damaged.json"
LOCK_NAME = "state.lock"
LOCK_WAIT = 5
WORK_MARK = "sweep record"
STARTED = "started"
DAY = 24 * 60 * 60
KNOWN_DAYS = 60
RUN_DAYS = schedule.KEEP_DAYS + 1  # a run's mark lives longer than the schedule keeps the run
PENDING, WRITTEN = "pending", "written"
READ = "READ"


class Refused(Exception):
    """A step that was not taken, with the line that says why."""


# the store

def folder():
    return files.state_path(FOLDER)


def state_file():
    return os.path.join(folder(), STATE_NAME)


def new_state():
    return {"version": 1, "salt": secrets.token_hex(16), "jobs": {}, "known": {}, "recorded": {},
            "no_record_told": {}, "notes": []}


def is_sound(data):
    blank = new_state()
    return isinstance(data, dict) and data.get("version") == 1 and set(data) == set(blank) and all(
        isinstance(data[name], type(blank[name])) for name in blank)


def load():
    """The state, a new one when there is no file, or None when the file can not be used."""
    try:
        data = files.read_json(state_file())
    except ValueError:
        return None
    if data is None:
        return new_state()
    return data if is_sound(data) else None


def peek():
    """The state for a look that changes nothing: None when nothing was ever stored or the file can not be used."""
    return load() if os.path.exists(state_file()) else None


def save(state):
    write_private(state_file(), state)


def write_private(path, data):
    files.write_json(path, data)
    os.chmod(path, 0o600)


@contextlib.contextmanager
def changing():
    """The state under the lock. The block saves it itself, at each point that a crash must not undo.

    A state file that can not be read is kept under another name and a new state starts. The worst it costs
    is a reply told a second time.
    """
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    os.chmod(folder(), 0o700)
    os.close(os.open(os.path.join(folder(), LOCK_NAME), os.O_WRONLY | os.O_CREAT, 0o600))
    try:
        with files.locked(os.path.join(FOLDER, LOCK_NAME), wait=LOCK_WAIT):
            state = load()
            if state is None:
                os.replace(state_file(), os.path.join(folder(), DAMAGED_NAME))
                state = new_state()
            yield state
    except TimeoutError:
        raise Refused(replies.say("state_busy")) from None


# the schedule's runs

def is_watch(event):
    return not event.get("proposed") and WORK_MARK in str(event.get("work") or "")


def watches(events):
    return [event for event in events if is_watch(event)]


def not_live(key, fire_id):
    return Refused(replies.say("record_not_live", why=replies.table_row("record_not_live_why", key, fire=fire_id)))


def run_of(fire_id, events, fires):
    """(the watch job, its run) for a run that is live now, or Refused with the reason."""
    fire = fires.get(fire_id)
    event = next((event for event in events if fire and event["id"] == fire["event"]), None)
    if fire is None or event is None or event.get("proposed"):
        raise not_live("no_run", fire_id)
    if not is_watch(event):
        raise not_live("not_watch", fire_id)
    if fire["state"] in schedule.FINISHED:
        raise not_live("done", fire_id)
    if fire["state"] != STARTED:
        raise not_live("not_started", fire_id)
    return event, fire


def live_run(fire_id):
    return run_of(fire_id, *schedule_now())


def schedule_now():
    """The jobs and runs, read under the schedule lock and let go at once, or Refused when another step holds it."""
    try:
        with files.locked(schedule.LOCK, wait=LOCK_WAIT):
            return schedule.read_events(), schedule.read_fires()
    except TimeoutError:
        raise Refused(replies.say("schedule_busy")) from None


def no_record_runs(state, events, fires):
    """The runs of watch jobs that ended done ok with no record, and that no line has named yet."""
    watch_ids = {event["id"] for event in watches(events)}
    return [fire for fire in fires.values()
            if fire["event"] in watch_ids and fire["state"] == "done" and fire.get("result") == "ok"
            and fire["id"] not in state["recorded"] and fire["id"] not in state["no_record_told"]]


# a record

def take_record(raw, flags, rows):
    """Store one record of a live watch run and leave a note when something changed. Returns the line for the run.

    raw is the record's bytes. rows is the chat listing that mail gives notices by.
    """
    if not mail.runs(flags, CHILD):  # it needs mail.deliver, so this also covers a note that can not go out
        raise Refused(replies.say("record_off"))
    at = clock.epoch()
    try:
        record = replies.check_record(replies.parse(raw), mail.date_of(at))
    except replies.Invalid as problem:
        raise Refused(replies.say("record_refused", why=str(problem))) from None
    event, _ = live_run(record["fire"])
    with changing() as state:
        if record["fire"] in state["recorded"]:
            raise not_live("recorded", record["fire"])
        store_record(state, event, record, at)
        finish_pending(state, flags, rows, at)  # a note that could not be written is told at the next prompt
    return replies.say("record_kept", fire=record["fire"])


def watched_after(job, record):
    """The job's watched folders as [place, folder, label] rows, first the known ones, then the new ones in the
    order of the record, and whether the set grew."""
    before = [tuple(found) for found in job.get("watched", [])]
    keys = {(place, name) for place, name, _ in before}
    added = [(found["place"], found["folder"], found["label"]) for found in record["folders"]
             if (found["place"], found["folder"]) not in keys]
    return [list(found) for found in before + added], bool(added)


def folder_key(found):
    return f"{found['place']}/{found['folder']}"


def store_record(state, event, record, at):
    """Keeps the record's outcome in state, queues a note when the user should hear of it and saves.

    A record that would make the watch name more than replies.FOLDERS_LIMIT folders is Refused before any change, so
    a job that names new folders at each run can not make its notes and lines grow without end.
    """
    job = state["jobs"].get(event["id"], {})
    watched, grew = watched_after(job, record)
    if len(watched) > replies.FOLDERS_LIMIT:
        raise Refused(replies.say("record_refused", why=replies.table_row(
            "record_refused_why", "too_many_watched", most=replies.FOLDERS_LIMIT)))
    results = replies.folder_results(record["folders"], {(place, name): label for place, name, label in watched})
    not_checked = [folder_key(found) for found in results if found["reason"]]
    newly_not_checked = set(not_checked) - set(job.get("not_checked", []))
    new, known = replies.new_rows(record["rows"], state["known"], state["salt"])
    first = not job
    if first or new or grew or newly_not_checked:
        labels = [label for _, _, label in watched] if first or new or grew else None
        note = mail.new_note(files.one_line(event["target"]), False, mail.USER,
                             replies.headline(len(new), len(not_checked)),
                             replies.note_body(results, new, watching=labels, job=job_name(event),
                                               chat=files.one_line(event["target"]))[:mail.BODY_LIMIT], at)
        state["notes"].append({"id": note["id"], "state": PENDING, "at": at, "note": note})
    state["jobs"][event["id"]] = {
        "watched": watched, "not_checked": not_checked, "records": job.get("records", 0) + 1, "last_record_at": at,
        "last_good_at": job.get("last_good_at") if not_checked else at,
        "folders": [{"label": found["label"], "state": replies.NOT_CHECKED if found["reason"] else READ,
                     "reason": found["reason"], "as_of": at} for found in results]}
    state["known"] = known
    state["recorded"][record["fire"]] = at
    forget_old(state, at)
    save(state)


def job_name(event):
    return f'"{files.one_line(event["title"])}"'


def forget_old(state, at):
    oldest_known = mail.date_of(at - KNOWN_DAYS * DAY)
    oldest_run = at - RUN_DAYS * DAY
    state["known"] = {key: row for key, row in state["known"].items() if row["date"] >= oldest_known}
    for name in ("recorded", "no_record_told"):
        state[name] = {fire: when for fire, when in state[name].items() if when >= oldest_run}
    state["notes"] = [entry for entry in state["notes"] if entry["at"] > at - KNOWN_DAYS * DAY
                      or entry["state"] == PENDING]


def drop_gone_jobs(state, events):
    live = {event["id"] for event in events}
    state["jobs"] = {event_id: job for event_id, job in state["jobs"].items() if event_id in live}


# notes

def finish_pending(state, flags, rows, at):
    """Write each pending note and its notice. Returns whether all are written."""
    done = True
    for entry in state["notes"]:
        if entry["state"] != PENDING:
            continue
        try:
            write_note(entry["note"], flags, rows, at)
        except OSError:
            done = False
            continue
        entry.update(state=WRITTEN, note=None)
        save(state)
    return done


def write_note(note, flags, rows, at):
    """One note and its notice, also when an earlier try stopped halfway."""
    stored = mail.find(note["id"])
    if stored is None:
        try:
            stored = mail.create(note)
        except FileExistsError:
            stored = note
            mail.save(stored)
    if stored["noticed_at"] is None and mail.is_unread(stored):
        mail.deliver(stored, flags, rows, at)


# the coordinator's prompt

def no_record_line(event, fire):
    return replies.say("no_record", job=job_name(event), chat=files.one_line(event["target"]), fire=fire["id"])


def has_work(state, events, fires):
    """Whether a prompt has a line to give or a change to keep, so a quiet prompt takes no lock and writes nothing."""
    live = {event["id"] for event in events}
    return bool(no_record_runs(state, events, fires) or set(state["jobs"]) - live
                or any(entry["state"] == PENDING for entry in state["notes"]))


def prompt_lines(flags, rows):
    """The coordinator's lines at a prompt: each run that ended with no record, once, and a note that could not be
    written. Writes nothing when no watch job exists. rows is the chat listing, or a step that reads it, so a quiet
    prompt never reads it."""
    events, fires = schedule_now()
    if not watches(events) or not has_work(peek() or new_state(), events, fires):
        return []
    rows = rows() if callable(rows) else rows
    at = clock.epoch()
    titles = {event["id"]: event for event in events}
    with changing() as state:
        runs = no_record_runs(state, events, fires)
        state["no_record_told"].update({fire["id"]: at for fire in runs})
        drop_gone_jobs(state, events)
        forget_old(state, at)
        save(state)
        written = finish_pending(state, flags, rows, at)
    return [no_record_line(titles[fire["event"]], fire) for fire in runs] + ([] if written else
                                                                             [replies.say("note_not_written")])


# what sweep status shows

def status_view(state, events, fires):
    """Each watch job with its folders, its last good record and its runs that ended with no record."""
    state = state or new_state()
    return {"jobs": [dict(
        {"id": event["id"], "title": files.one_line(event["title"]), "target": files.one_line(event["target"]),
         "records": 0, "last_record_at": None, "last_good_at": None, "folders": []},
        **{name: value for name, value in state["jobs"].get(event["id"], {}).items()
           if name in ("records", "last_record_at", "last_good_at", "folders")},
        no_record=[fire["id"] for fire in no_record_runs(dict(state, no_record_told={}), [event], fires)])
        for event in watches(events)]}


def status():
    return status_view(peek(), *schedule_now())


def when(at):
    return time.strftime("on %Y-%m-%d at %H:%M", time.localtime(at))


def job_lines(job):
    """What sweep status says about one watch job of status_view."""
    if not job["records"]:
        last = [replies.say("status_no_record")]
    elif job["last_good_at"]:
        last = [replies.say("status_last", last=when(job["last_record_at"]), good=when(job["last_good_at"]))]
    else:
        last = [replies.say("status_never_good", last=when(job["last_record_at"]))]
    event = {"title": job["title"], "target": job["target"]}
    return ([replies.say("status_job", job=job_name(event), chat=job["target"])] + last
            + [replies.say("not_checked", label=found["label"], reason=found["reason"])
               for found in job["folders"] if found["reason"]]
            + [no_record_line(event, {"id": fire}) for fire in job["no_record"]])


def status_text(view):
    """sweep status as plain lines."""
    if not view["jobs"]:
        return replies.say("status_none")
    return "\n\n".join(["\n".join(job_lines(job)) for job in view["jobs"]] + [replies.say("status_coordinator")])

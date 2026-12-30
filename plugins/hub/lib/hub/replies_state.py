"""The reply watch's store and steps: the state file, the notes and the no-record lines.

    <state>/sweep/state.json     per watch job its watched folders, last records and folder markers and salted
                                 hashes of its told dates and of the events it added with their threads,
                                 salted hashes of told replies, the runs that sent a
                                 record and the no-record lines already given
    <state>/sweep/proposal.json  whether a date watch was asked for or the owner turned it down
    <state>/sweep/leave.json     the leave times' start point, reminder minutes, the owner's last answer for each
                                 route with its time, and which asks the coordinator gave
    <state>/sweep/learned.json   the brands the owner orders from or left a checkout at, as learned.py says
    <state>/sweep/state.lock     held for each change to any of them

A date watch's job entry also keeps its vouchers by salted key under "vouchers": a held one with its terms and code
until it is told, used or ends, then only its state and day. "looked_back" is the day the 90-day look for receipts
ended, and "look_from" the day it goes on from.

The folder is 0700 and each file 0600. Nothing is written before the first record hub takes or the first
`sweep job --browser`. state.json keeps version 1 and its first seven fields, since an older hub that still runs,
such as a chat not yet restarted, moves any other shape aside as damaged. What the date watch adds sits in its job's
entry, which an older hub keeps unless it takes that job's record itself, or in proposal.json.

A note goes through three saves. The state first holds the whole note as pending, under the id it will have. Then
mail writes the note and leaves its notice. Then the state drops its copy, so plain names are only in the note. A
step that stopped between two saves is finished at the next record or prompt, under the same id.

A record counts only for a run of an Added watch job that its chat started and has not ended. The schedule's
own files say which runs those are, and this module never changes them.

A date watch also raises the sweep source's band alarms: when its record comes in, after the state lock is let go,
one line that names the sources it could not read, a sign-in alarm for each signed out one and one for a refused
calendar write; a prompt that waits in its chat; and from `alarm coordinator-check` a watch with no good record for
longer than its longest gap plus an hour, a proposal that waited for the Add longer than its first gap plus an hour,
and a run more than an hour past while no coordinator chat runs. A record also raises a no_sound alarm for each
kept trip whose phone will not ring, until its leave time, and shows it once as a Mac notification. Each record
replaces the job's alarms with its own, so a good record clears them all. A record of a run that skipped on purpose,
with every folder not_due, changes none. A source stays off the line while it fails as before, once the owner
dismissed a line that named it, or once a line named it for a reason that lasts, such as a lock, and that line
ended. The job's entry keeps those sources under "quiet" and the last line's under "told".
"""
import contextlib
import datetime
import hashlib
import json
import os
import secrets
import time

from . import alarms, clock, files, learned, mail, replies, schedule, sessions
from .sources import chromium, digest as digests, found as found_sources
from .adapters import terminal

PART = "sweep"
CHILD = "sweep.replies"
LEAVE_CHILD = "sweep.leave_times"
VOUCHER_CHILD = "sweep.vouchers"
OPEN_UNREAD = "sweep.open_unread"
SOURCES_OFF = "sweep.sources_off"
LEARN_BACK_DAYS = 14  # how far back the first sweep learn of a source reads
FOLDER = "sweep"
STATE_NAME = "state.json"
DAMAGED_NAME = "state.damaged.json"
LOCK_NAME = "state.lock"
PROPOSAL_NAME = "proposal.json"
LEAVE_NAME = "leave.json"
DEFAULT_REMINDERS = [10, 0]
START_ASK, SOUND_ASK = "start_point", "sound"
LOCK_WAIT = 5
WORK_MARK = "sweep record"
STARTED = "started"
DAY = 24 * 60 * 60
KNOWN_DAYS = 60
RUN_DAYS = schedule.KEEP_DAYS + 1  # a run's mark lives longer than the schedule keeps the run
PENDING, WRITTEN = "pending", "written"
READ = "READ"
ASKED, REJECTED = "asked", "rejected"
ALARM_SOURCE = "sweep"
LATE_GRACE = 60 * 60  # how long past its longest gap a watch may go without a good record
LATE_LOCK_WAIT = 2  # seconds the late check waits for the schedule lock
WRITE_REFUSED = "write_refused"
NOT_ADDED, MISSED = "not_added", "missed"
STOPPED_ALARMS = {NOT_ADDED: ("blocked", "alarm_not_added", "since"), MISSED: ("error", "alarm_missed", "due")}


class Refused(Exception):
    """A step that was not taken, with the line that says why."""


# the store

def folder():
    return files.state_path(FOLDER)


def state_file():
    return os.path.join(folder(), STATE_NAME)


def proposal_file():
    return os.path.join(folder(), PROPOSAL_NAME)


def new_state():
    return {"version": 1, "salt": secrets.token_hex(16), "jobs": {}, "known": {}, "recorded": {},
            "no_record_told": {}, "notes": []}


def is_sound(data):
    """The check that every hub version runs, older ones too, so it never changes. A new field goes in a job's
    entry or in a file of its own."""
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


def read_proposal():
    """Whether a date watch was asked for or turned down: {} or {"state": ASKED or REJECTED, "at": ...}. A file
    that can not be used counts as no answer yet, so the worst it costs is the propose line once more."""
    try:
        data = files.read_json(proposal_file())
    except ValueError:
        return {}
    return data if isinstance(data, dict) and data.get("state") in (ASKED, REJECTED) else {}


def save_proposal(answer, at):
    """Keeps the proposal's answer. Only under held(), as the state's own changes are."""
    write_private(proposal_file(), {"state": answer, "at": at})


def leave_file():
    return os.path.join(folder(), LEAVE_NAME)


def read_leave():
    """The leave times' settings: the start point or None, the reminder minutes, the owner's last answer for each
    route as {route: {"answer", "at"}} and the asks given as {ask: at}. A file that can not be used counts as none
    kept, so the worst it costs is the start point ask once more."""
    try:
        data = files.read_json(leave_file())
    except ValueError:
        data = None
    data = data if isinstance(data, dict) else {}

    def kept(name, kind, default):
        return data[name] if isinstance(data.get(name), kind) else default
    return {"stop": kept("stop", str, None), "reminders": kept("reminders", list, list(DEFAULT_REMINDERS)),
            "rang": kept("rang", dict, {}), "asked": kept("asked", dict, {})}


def save_leave(leave):
    """Keeps the leave times' settings. Only under held(), as the state's own changes are."""
    write_private(leave_file(), leave)


def rang_answers(leave):
    """{route: "yes" or "no"}, the owner's last answer for each route."""
    return {route: entry.get("answer") for route, entry in leave["rang"].items() if isinstance(entry, dict)}


def changed_leave(change):
    """Read leave.json under the lock, keep what change returns and give that back."""
    with held():
        leave = change(read_leave())
        save_leave(leave)
    return leave


def keep_start_point(stop):
    """Keeps the stop that leave times start from. The step checked that it is one short line."""
    changed_leave(lambda leave: dict(leave, stop=stop))
    return replies.say("start_point_kept")


def keep_reminders(minutes):
    """Keeps the reminder minutes of each "Leave now" event and gives the rule line the watch reads. The step
    checked the minutes."""
    leave = changed_leave(lambda leave: dict(leave, reminders=list(minutes)))
    return reminders_line(leave)


def keep_sound_answer(route, answer):
    """Keeps the owner's answer whether the phone rang by this route, with its time."""
    changed_leave(lambda leave: dict(leave, rang=dict(leave["rang"], **{route: {"answer": answer,
                                                                               "at": clock.epoch()}})))


def reminders_line(leave):
    return replies.say("leave_reminders", minutes=names_within([str(number) for number in leave["reminders"]]))


@contextlib.contextmanager
def held():
    """The lock that every change to the state or the proposal file holds."""
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    os.chmod(folder(), 0o700)
    os.close(os.open(os.path.join(folder(), LOCK_NAME), os.O_WRONLY | os.O_CREAT, 0o600))
    try:
        with files.locked(os.path.join(FOLDER, LOCK_NAME), wait=LOCK_WAIT):
            yield
    except TimeoutError:
        raise Refused(replies.say("state_busy")) from None


@contextlib.contextmanager
def changing():
    """The state under the lock. The block saves it itself, at each point that a crash must not undo.

    A state file that can not be read is kept under another name and a new state starts. The worst it costs
    is a reply told a second time.
    """
    with held():
        state = load()
        if state is None:
            os.replace(state_file(), os.path.join(folder(), DAMAGED_NAME))
            state = new_state()
        yield state


# the schedule's runs

def is_watch(event):
    return not event.get("proposed") and WORK_MARK in str(event.get("work") or "")


def watches(events):
    return [event for event in events if is_watch(event)]


def browser_lead():
    """The words that start every date watch's work, before the profile it names."""
    return replies.say("job_work_browser").split("{profile}", 1)[0]


def is_date_watch(event):
    """A job whose work is the date watch's, proposed or Added."""
    work = str(event.get("work") or "")
    return WORK_MARK in work and browser_lead() in work


def date_watches(events):
    return [event for event in events if is_date_watch(event)]


def job_of_session(session, events, fires):
    """The Added date watch that runs in this chat: its job's session, or a started run's, is the chat's."""
    started = {fire["event"] for fire in fires.values() if fire["state"] == STARTED and fire.get("session") == session}
    return next((event for event in date_watches(events) if not event.get("proposed") and session
                 and (event.get("session") == session or event["id"] in started)), None)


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
        data = replies.parse(raw)
        record = replies.check_record(data, mail.date_of(at), learn_now(learn_seen(data.get("fire")), off_list(flags)))
    except replies.Invalid as problem:
        raise Refused(replies.say("record_refused", why=str(problem))) from None
    event, _ = live_run(record["fire"])
    if not mail.runs(flags, LEAVE_CHILD):
        record = dict(record, leaves=[])
    vouchers_on = mail.runs(flags, VOUCHER_CHILD)
    if not vouchers_on:
        record = dict(record, vouchers=[], look_from=None,
                      facts=[fact for fact in record["facts"] if fact["source"] != learned.MESSAGES])
    with changing() as state:
        if record["fire"] in state["recorded"]:
            raise not_live("recorded", record["fire"])
        wanted, pushes, skipped, kept_waiting, unlinked = store_record(state, event, record, at, read_leave(),
                                                                       vouchers_on)
        finish_pending(state, flags, rows, at)  # a note that could not be written is told at the next prompt
    for line in pushes:  # osascript can take seconds, so this runs after the lock is released
        terminal.notify("hub", line)
    set_watch_alarms(event, wanted)
    lines = [replies.say("record_kept", fire=record["fire"])] + [
        replies.table_row("fact_dropped_why", "dropped", fact=found["fact"], why=found["why"])
        for found in record["dropped_facts"]]
    if skipped:
        lines.append(replies.say("answers_skipped", answers="; ".join(
            f'"{found["row"]}" from {found["chat"]}' for found in skipped)))
    if unlinked:
        lines.append(replies.say("dates_unlinked", dates="; ".join(
            f'"{found["title"]}", {found["date"]}' for found in unlinked)))
    if kept_waiting:
        lines.append(replies.say("event_not_changed", rows="; ".join(
            f'{chat} "{row}" (event {event_id})' for chat, row, event_id in kept_waiting)))
    return "\n".join(lines)


def learn_seen(fire_id):
    """What the fire's job saw at its last `sweep learn`, {source: {"synced": bool}}, for a look that changes
    nothing. The job is the part of the fire id before its last dash."""
    state = peek()
    if not isinstance(fire_id, str) or state is None:
        return {}
    return state["jobs"].get(fire_id.rsplit("-", 1)[0], {}).get("learn", {})


def off_list(flags):
    found = mail.value(flags, SOURCES_OFF, [])
    return [name for name in found if isinstance(name, str)] if isinstance(found, list) else []


def learn_now(seen, off):
    """seen, minus each kind the owner turned off after that sweep learn ran, so the facts of that kind drop."""
    return {name: dict(source, kinds=[kind for kind in source.get("kinds", replies.READ_KINDS)
                                      if not found_sources.is_off(off, name, source.get("entry", ""), kind)])
            for name, source in seen.items()}


def watched_after(job, record):
    """The job's watched folders as [place, folder, label] rows, the labels of the new ones, and whether the rows
    changed. The known folders the record names keep their order, and the record's new folders follow. A folder the
    record leaves out was dropped, so it leaves the watch."""
    before = [tuple(found) for found in job.get("watched", [])]
    named = {(found["place"], found["folder"]) for found in record["folders"]}
    kept = [found for found in before if (found[0], found[1]) in named]
    keys = {(place, name) for place, name, _ in before}
    added = [(found["place"], found["folder"], found["label"]) for found in record["folders"]
             if (found["place"], found["folder"]) not in keys]
    changed = bool(added) or len(kept) < len(before)
    return [list(found) for found in kept + added], [label for _, _, label in added], changed


def folder_key(found):
    return f"{found['place']}/{found['folder']}"


def learned_after(record, run_day, vouchers_on):
    """The learned facts with the record's added and the old ones gone, saved when they changed. While vouchers are
    off, the facts from messages go too. Runs inside the state lock."""
    before, forgotten = learned.load(), learned.load_forgotten()
    facts = [fact for fact in record.get("facts", [])
             if not any(learned.is_forgotten(forgotten, site, run_day) for site in fact.get("sites", []))]
    after = learned.aged(learned.merged(before, facts, run_day), run_day)
    after = after if vouchers_on else learned.drop_source(after, learned.MESSAGES)
    if after != before and (learned.exists() or after["facts"]):
        learned.save(after)
    return after


def looks_after(job, record, vouchers_on, run_day):
    """The job's 90-day look: a record with look_from goes on from that day, and one without it ends the look.
    While vouchers are off, the look is forgotten, so it runs again once they are back on."""
    carried = {name: job[name] for name in ("looked_back", "look_from") if name in job}
    if not vouchers_on:
        return {}
    if record.get("look_from"):
        return dict(carried, look_from=record["look_from"])
    return {"looked_back": job.get("looked_back") or run_day}


def store_record(state, event, record, at, leave=None, vouchers_on=True):
    """Keeps the record's outcome in state, queues a note when the user should hear of it and saves. Returns the
    alarms the record calls for, or None for a watch that raises none, the push lines to show as Mac notifications
    after the lock is released, the answers that ended no row, the rows kept waiting because their event was not
    changed, and the dates whose row hub could not link to their event. leave is read_leave()'s settings.

    The watch keeps every folder its newest record names, however many, since each run reads every source it finds.
    A folder the record leaves out leaves the watch. A record whose every folder is not_due comes from a run that
    skipped on purpose, and only counts that run. A record that skips some folders as not_due and reads others is
    Refused before any change, since a run that does not skip reads every source. A record's answers end their rows
    on the board before any change here, and a date watch's newly added dates that name a row link their event to it
    in the same write. A board that another step holds is Refused, so the run can send the same record again.
    """
    job = state["jobs"].get(event["id"], {})
    if all(found["state"] == replies.NOT_DUE for found in record["folders"]):
        return store_skip(state, event, job, record, at)
    refusal = not_due_refusal(record)
    if refusal is not None:
        raise refusal
    watched, new_labels, changed = watched_after(job, record)
    dates, kept = replies.dates_to_tell(record["dates"], job, state["salt"])
    added = [found for found in dates if found["state"] == replies.ADDED]
    dated_chat = files.one_line(event["target"]) if is_date_watch(event) else None
    to_link = [found for found in added if found.get("row") and dated_chat is not None]
    unlinked = [found for found in record["dates"] if found.get("row") and found["state"] == replies.NOT_ADDED
                or found.get("row") and found["state"] == replies.ADDED and dated_chat is None]
    skipped, kept_waiting = [], []
    if record["answers"] or to_link:
        from . import board  # only a record with answers or links takes the chat board's lock
        try:
            skipped, kept_waiting, not_linked = board.settle_at_source(
                record["answers"], at, dated_chat, [(found["row"], found["event_id"]) for found in to_link])
        except TimeoutError:
            raise Refused(replies.say("record_board_busy")) from None
        unlinked += [found for found in to_link if (found["row"], found["event_id"]) in not_linked]
    results = replies.folder_results(record["folders"])
    not_checked = [folder_key(found) for found in results if found["reason"]]
    unread = [folder_key(found) for found in results
              if found["reason"] and found["reason"] not in LASTING_SOURCE_REASONS]
    newly_not_checked = set(not_checked) - set(job.get("not_checked", []))
    new, known = replies.new_rows(record["rows"], state["known"], state["salt"])
    rang = rang_answers(leave or read_leave())
    trips, leaves_kept = replies.leaves_to_tell(record.get("leaves", []), job, state["salt"], rang, leave_epoch)
    quiet, loud = quiet_after(event, job, results, stored_lines(event, at))
    previews = replies.previews_key(state["salt"], record["folders"])
    new_previews = previews is not None and previews != job.get("previews")
    run_day = mail.date_of(at)
    known_facts = learned_after(record, run_day, vouchers_on)
    told_vouchers, vouchers_kept = replies.vouchers_to_tell(
        record.get("vouchers", []), job, state["salt"],
        lambda brand, site: learned.brand_known(known_facts, brand, site), run_day)
    first = not job.get("records")  # sweep learn may have made the entry before the first record
    # A date watch adds sources at run time, so a later note names each new one once, on its own line. The Watching
    # line leaves them out, since they come last in watched. The first note's Watching line names them all.
    new_sources = new_labels if is_date_watch(event) and not first else []
    if first or new or changed or newly_not_checked or dates or new_previews or trips or told_vouchers:
        labels = ([label for _, _, label in watched[:len(watched) - len(new_sources)]]
                  if first or new or changed else None)
        body, in_note = body_with_vouchers(lambda vouchers: replies.note_body(
            results, new, watching=labels, job=job_name(event), chat=files.one_line(event["target"]), dates=dates,
            previews=record["folders"], new_sources=new_sources, most=mail.BODY_LIMIT, leaves=trips, rang=rang,
            vouchers=vouchers), told_vouchers)
        vouchers_kept = replies.held_again(vouchers_kept, [voucher for voucher in told_vouchers
                                                           if voucher not in in_note], state["salt"])
        note = mail.new_note(files.one_line(event["target"]), False, mail.USER,
                             replies.headline(len(new), len(not_checked), dates, trips, in_note,
                                              replies.urgent_count(new)), body, at)
        state["notes"].append({"id": note["id"], "state": PENDING, "at": at, "note": note})
    state["jobs"][event["id"]] = {
        "watched": watched, "not_checked": not_checked, "unread": unread, "records": job.get("records", 0) + 1,
        "last_record_at": at, "last_good_at": job.get("last_good_at") if unread or not results else at,
        "folders": status_rows(results, at),
        "markers": markers_after(job.get("markers", {}), record), **kept, "previews": previews, "quiet": quiet,
        "told": loud, "on_time_skip_at": job.get("on_time_skip_at"),
        **({"learn": job["learn"]} if "learn" in job else {})}
    wanted = record_alarms(event, record, results, loud, kept_waiting, leaves_kept["leaves"], state["salt"], at)
    shown, pushes = shown_once(wanted, leaves_kept["leaves"], record.get("leaves", []), state["salt"])
    leaves_kept = dict(leaves_kept, leaves=shown)
    # A watch that never kept a trip, such as a reply watch, keeps its entry's shape.
    state["jobs"][event["id"]].update({name: kept for name, kept in leaves_kept.items() if kept or name in job})
    state["jobs"][event["id"]].update({name: kept for name, kept in vouchers_kept.items() if kept or name in job})
    if is_date_watch(event):
        state["jobs"][event["id"]].update(looks_after(job, record, vouchers_on, run_day))
    state["known"] = known
    state["recorded"][record["fire"]] = at
    forget_old(state, at)
    save(state)
    return wanted, pushes, skipped, kept_waiting, [found for found in record["dates"] if found in unlinked]


def body_with_vouchers(body_of, told):
    """(the note's body, and the told vouchers whose lines it holds). When a cut leaves a voucher's line out, the body
    is built again without it, so its headline counts only the vouchers it tells."""
    body = body_of(told)
    in_note = replies.vouchers_in_note(body, told)
    return (body, told) if in_note == told else body_with_vouchers(body_of, in_note)


def leave_epoch(trip):
    """A trip's leave time in epoch seconds, on the day before when the leave time is later than its start, or
    None when it has none."""
    if not trip.get("leave_at"):
        return None
    day = datetime.date.fromisoformat(trip["date"]) - datetime.timedelta(days=trip["leave_at"] > trip["time"])
    return int(time.mktime(time.strptime(f"{day.isoformat()} {trip['leave_at']}", "%Y-%m-%d %H:%M")))


def not_due_refusal(record):
    """The refusal of a record that names a folder as not_due, or None."""
    skipped = next((found for found in record["folders"] if found["state"] == replies.NOT_DUE), None)
    return None if skipped is None else Refused(replies.say("record_refused", why=replies.table_row(
        "record_refused_why", "not_due_no_list", place=skipped["place"], folder=skipped["folder"])))


def store_skip(state, event, job, record, at):
    """Keeps a run that skipped on purpose, such as at night, and saves. It read nothing, so the watch stays as its
    last record left it: no note, no push line and no alarm change. Only the count and the record time move. A skip
    right after a good read that is not late yet keeps the watch on time from the skip, so a night of skips does not
    make a good watch late. Any other skip keeps that time, so a job that only skips still goes late."""
    renews = (bool(job.get("last_good_at")) and job.get("last_good_at") == job.get("last_record_at")
              and not is_late_at(event, job["last_good_at"], at))
    state["jobs"][event["id"]] = dict(job, records=job.get("records", 0) + 1, last_record_at=at,
                                      on_time_skip_at=at if renews else job.get("on_time_skip_at"))
    state["recorded"][record["fire"]] = at
    forget_old(state, at)
    save(state)
    return None, [], [], [], []


def status_rows(results, at):
    """sweep status's folder rows, one per result."""
    return [{"label": found["label"], "state": replies.NOT_CHECKED if found["reason"] else READ,
             "reason": found["reason"], "as_of": at} for found in results]


def markers_after(markers, record):
    """Each folder's marker. It moves to the record's only when the folder was read and proven, and every date in it
    went in, was already there or has a lasting reason."""
    def moves(found):
        key = (found["place"], found["folder"])
        return ("marker" in found and found["state"] == replies.READ and not replies.why_not_checked(found)
                and all(replies.is_handled(date) for date in record["dates"]
                        if (date["place"], date["folder"]) == key))
    return dict(markers, **{folder_key(found): files.one_line(found["marker"])
                            for found in record["folders"] if moves(found)})


def job_name(event):
    return f'"{files.one_line(event["title"])}"'


# the band alarms of a date watch

def alarm_prefix(event):
    return f"{ALARM_SOURCE}:{event['id']}:"


def watch_alarm(event, kind, level, text_name, key="", **values):
    """One alarm of the watch job, as alarms.set_source takes it. key tells apart the alarms of one kind."""
    chat = files.one_line(event["target"])
    return {"alarm_id": alarm_prefix(event) + kind + (f":{key}" if key else ""), "kind": kind, "level": level,
            "text": replies.say(text_name, job=job_name(event), chat=chat, **values),
            "chat": {"name": chat, "session": event.get("session")}, "subject": event["id"]}


def sign_in_alarm(event, found):
    return watch_alarm(event, "sign_in", "blocked", "alarm_sign_in", folder_key(found),
                       label=files.one_line(found["label"]))


def permission_alarm(event):
    return watch_alarm(event, "permission", "blocked", "alarm_permission")


# The one not read line of a watch. A source whose reason holds until someone changes something, such as a refused
# step, a PIN lock or a source no tool can read, is named on one line only. It does not keep a record from counting
# as good. A dismissed line keeps its sources quiet too. Either stays quiet until that source reads, or fails for
# another reason.
LASTING_SOURCE_REASONS = frozenset(replies.REASONS[key] for key in (
    "refused", "locked", "no_tool", "check_by_hand", "no_permission", "schema", "not_found"))
LINE_KIND = "not_read"
LABELS_CELLS = 64  # what the line's text leaves for the names in the alarm store's 120 cells
LATE_LABELS_CELLS = 36  # what the late alarm's longer text leaves for the names


def failing_sources(results):
    """{folder key: reason} for each source the run could not prove it read. A signed out one has its own alarm."""
    return {folder_key(found): found["reason"] for found in results
            if found["reason"] and found["reason"] != replies.REASONS["signed_out"]}


def stored_lines(event, now):
    """What the alarm store holds of the watch's not read lines: the ids it has dismissed, and the ids that still
    show. A line of an older hub names one source, and its id ends in that source's key. Reads without the lock."""
    line_prefix = alarm_prefix(event) + LINE_KIND + ":"
    lines = [alarm for alarm in alarms.read_store()[0] if alarm["id"].startswith(line_prefix)]
    return {"prefix": line_prefix,
            "dismissed": {alarm["id"] for alarm in lines if alarm["dismissed_at"]},
            "live": {alarm["id"] for alarm in lines
                     if not alarm["dismissed_at"] and alarms.seconds_of(alarm["ends_at"]) > now}}


def line_id(event, loud):
    digest = hashlib.sha256(json.dumps(sorted(loud.items())).encode()).hexdigest()[:8]
    return f"{alarm_prefix(event)}{LINE_KIND}:{digest}"


def quiet_after(event, job, results, lines):
    """(quiet, loud): the sources that stay quiet after this run, and the ones its line names, each {key: reason}.

    A quiet source stays quiet while it fails for the same reason. The sources of the last line join them once the
    owner dismissed that line, and the lasting ones also once that line has ended."""
    failing = failing_sources(results)
    checked = {folder_key(found) for found in results}

    def unchanged(sources):
        return {key: reason for key, reason in sources.items() if key not in checked or failing.get(key) == reason}
    told = unchanged(job.get("told", {}))
    told_id = line_id(event, job["told"]) if job.get("told") else None
    dismissed = told_id in lines["dismissed"]
    ended = told_id is not None and not dismissed and told_id not in lines["live"]
    older_dismissed = {line[len(lines["prefix"]):] for line in lines["dismissed"]}
    quiet = {**unchanged(job.get("quiet", {})),
             **(told if dismissed else {}),
             **({key: reason for key, reason in told.items() if reason in LASTING_SOURCE_REASONS} if ended else {}),
             **{key: reason for key, reason in failing.items() if key in older_dismissed}}
    return quiet, {key: reason for key, reason in failing.items() if quiet.get(key) != reason}


def line_dismissed(alarm_id):
    """Keep the sources of a dismissed not read line quiet in the job's entry, since the alarm store lets go of the
    line once it ends, and the next run can come later than that. Any other alarm, or a busy state, changes nothing.
    The next run still finds a dismissal that the store holds."""
    if f":{LINE_KIND}:" not in alarm_id:
        return
    try:
        with held():
            state = load()
            jobs = (state or new_state())["jobs"]
            named = [event_id for event_id, job in jobs.items()
                     if job.get("told") and line_id({"id": event_id}, job["told"]) == alarm_id]
            for event_id in named:
                jobs[event_id] = dict(jobs[event_id], quiet={**jobs[event_id].get("quiet", {}),
                                                             **jobs[event_id]["told"]})
            if named:
                save(state)
    except (Refused, OSError) as error:
        log_error(error)


def names_within(labels, cells=LABELS_CELLS):
    """The labels as "A, B and C", or "A, B and 3 more" when all of them do not fit in cells."""
    def joined(shown, rest):
        words = shown + ([f"{rest} more"] if rest else [])
        return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"
    fits = [count for count in range(len(labels), 0, -1)
            if len(joined(labels[:count], len(labels) - count)) <= cells]
    count = fits[0] if fits else 1
    return joined(labels[:count], len(labels) - count)


def not_read_line(event, results, loud):
    labels = [files.one_line(found["label"]) for found in results if folder_key(found) in loud]
    wanted = watch_alarm(event, LINE_KIND, "warning", "alarm_not_read", labels=names_within(labels))
    return dict(wanted, alarm_id=line_id(event, loud))


def message_key(row):
    """A short hash of the row's chat and the message's own ref, or its date and time when it has no ref. It tells
    messages apart without putting a name or any of their words in an alarm id."""
    message = [row["ref"]] if row.get("ref") else [row["date"], row.get("time")]
    return hashlib.sha256(json.dumps([row["place"], row["folder"], row["who"], *message]).encode()).hexdigest()[:8]


def urgent_alarm(event, results, row):
    """The alarm for one message that needs the user soon. Its id names the message, so a new message alerts once.
    The same message keeps its alarm from run to run, told or put off. The alarm gives the source only, never words
    from the message."""
    labels = {(found["place"], found["folder"]): files.one_line(found["label"]) for found in results}
    return watch_alarm(event, "urgent", "blocked", "alarm_urgent", message_key(row),
                       labels=names_within([labels.get((row["place"], row["folder"]), row["folder"])]))


def record_alarms(event, record, results, loud, kept_waiting=(), leaves=None, salt="", now=0):
    """The alarms a date watch's record calls for: one line that names the sources it could not read and that do
    not keep quiet, the sign-in alarm for each signed out one, the permission alarm when a calendar write was
    refused or a row was kept waiting because its event was not removed or updated, and a no_sound alarm for each
    kept trip of leaves whose phone will not ring, and one alarm for each message that needs the user soon.
    None for any other watch."""
    if not is_date_watch(event):
        return None
    refused = bool(kept_waiting) or any(found.get("reason") == WRITE_REFUSED for found in record["dates"])
    signed_out = [found for found in results if found["reason"] == replies.REASONS["signed_out"]]
    urgent = {message_key(row): row for row in record["rows"] if row["urgent"]}.values()
    return [not_read_line(event, results, loud)] * bool(loud) + \
        [sign_in_alarm(event, found) for found in signed_out] + [permission_alarm(event)] * refused + \
        no_sound_alarms(event, record.get("leaves", []), leaves or {}, salt, now) + \
        [urgent_alarm(event, results, row) for row in urgent]


NO_SOUND = "no_sound"
ALARM_CELLS = 120  # what the alarm store keeps of a text


def no_sound_alarms(event, trips, leaves, salt, now):
    """A no_sound alarm for each kept trip with no route whose leave time is ahead, ending at that time. A trip the
    record left out keeps the text the alarm store holds, since hub keeps no title."""
    titles = {replies.trip_key(salt, trip): trip["title"] for trip in trips}
    stored = {alarm["id"]: alarm["text"] for alarm in alarms.read_store()[0]}

    def alarm_of(key, kept):
        alarm_id = no_sound_id(event, key)
        if key in titles:
            return dict(no_sound_alarm(event, titles[key], kept["leave_at"]), alarm_id=alarm_id, ends_at=kept["at"])
        if alarm_id in stored:
            return dict(watch_alarm(event, NO_SOUND, "error", "alarm_no_sound", title="", leave_at=""),
                        alarm_id=alarm_id, text=stored[alarm_id], ends_at=kept["at"])
        return None
    found = [alarm_of(key, kept) for key, kept in leaves.items()
             if kept.get("route") == replies.NO_ROUTE and kept.get("at") and kept["at"] > now]
    return [alarm for alarm in found if alarm]


def no_sound_id(event, key):
    return f"{alarm_prefix(event)}{NO_SOUND}:{key[:12]}"


def no_sound_alarm(event, title, leave_at):
    """The alarm, with the title cut so the text fits the alarm store's cells."""
    room = ALARM_CELLS - len(replies.say("alarm_no_sound", title="", leave_at=leave_at))
    return watch_alarm(event, NO_SOUND, "error", "alarm_no_sound", title=replies.shown_name(title, room),
                       leave_at=leave_at)


def shown_once(wanted, leaves, trips, salt):
    """(the kept trips, each marked once its push line is due as a Mac notification with a sound, and the lines due
    now). A trip of this record whose no_sound alarm is new shows it once."""
    alarm_ids = {alarm["alarm_id"] for alarm in wanted or [] if alarm["kind"] == NO_SOUND}
    titles = {replies.trip_key(salt, trip): trip["title"] for trip in trips}

    def due(key, kept):
        return key in titles and kept.get("notified") is None and any(
            alarm_id.endswith(f":{key[:12]}") for alarm_id in alarm_ids)
    pushes = [replies.say("leave_push", leave_at=kept["leave_at"],
                          title=replies.shown_name(titles[key], replies.SHOWN_TITLE_LIMIT))
              for key, kept in leaves.items() if due(key, kept)]
    return {key: dict(kept, notified=True) if due(key, kept) else kept for key, kept in leaves.items()}, pushes


def log_error(error):
    try:
        files.append_text(files.state_path("errors.log"), f"{clock.stamp()} sweep alarms {error!r}\n")
    except OSError:
        pass


def set_watch_alarms(event, wanted):
    """Make the job's alarms the record's own. A held alarm store skips them, and the record stays kept."""
    if wanted is None:
        return
    try:
        alarms.set_source(ALARM_SOURCE, wanted, alarm_prefix(event))
    except TimeoutError as error:
        log_error(error)


def prompt_waits(session):
    """Raise the permission alarm of the date watch that runs in this chat, since a prompt there waits for the
    owner. A chat that runs no date watch raises nothing, whatever its name."""
    event = job_of_session(session, *schedule_now())
    if event is not None:
        wanted = permission_alarm(event)
        alarms.raise_alarm(wanted.pop("alarm_id"), ALARM_SOURCE, **wanted)


def is_late_at(event, since, now):
    """Whether a watch that has been on time since then is late now: past its longest gap plus LATE_GRACE."""
    longest = (event.get("bounds") or {}).get("max")
    return bool(longest) and now - since > longest + LATE_GRACE


def late_watches(state, events, now):
    """(job, since) for each Added date watch that is not paused and has sent no good record, nor a skip right after
    one, for longer than its longest gap plus LATE_GRACE, and the other Added date watches. since is its last good
    record, or when it was proposed."""
    jobs = (state or new_state())["jobs"]
    added = [event for event in date_watches(events) if not event.get("proposed")]

    def since(event):
        return jobs.get(event["id"], {}).get("last_good_at") or event.get("created") or now

    def is_late(event):
        on_time_from = max(since(event), jobs.get(event["id"], {}).get("on_time_skip_at") or 0)
        return not event.get("paused") and is_late_at(event, on_time_from, now)
    return [(event, since(event)) for event in added if is_late(event)], \
        [event for event in added if not is_late(event)]


def stopped(event, now, coordinator_runs):
    """(kind, since) for a date watch that does not run, else None. NOT_ADDED while its proposal has waited for the
    Add longer than its first gap plus LATE_GRACE. MISSED while no coordinator chat runs and its next run is more than
    LATE_GRACE past. While the coordinator runs, its next take sends that run, so a run that is past just after a wake
    is not missed. A paused watch is neither."""
    if event.get("paused"):
        return None
    if event.get("proposed"):
        asked, first_gap = event.get("created"), event.get("period")
        return (NOT_ADDED, asked) if asked and first_gap and now - asked > first_gap + LATE_GRACE else None
    due = event.get("next_at")
    return (MISSED, due) if due and not coordinator_runs and now - due > LATE_GRACE else None


def stopped_alarm(event, kind, since):
    level, text_name, value = STOPPED_ALARMS[kind]
    return watch_alarm(event, kind, level, text_name, **{value: mail.time_of(since)})


def stopped_lines(events, now):
    """The coordinator's start lines for each date watch that waits for its Add or missed a run. The coordinator
    chat is only starting, so it did not run before."""
    found = [(event, stopped(event, now, coordinator_runs=False)) for event in date_watches(events)]
    return [stopped_alarm(event, *kind_since)["text"] for event, kind_since in found if kind_since]


def coordinator_runs_now(flags, events, now):
    """Whether a coordinator chat runs, or None when the chat listing failed. The listing is read only when a date
    watch's run is past, since only a missed run needs it."""
    if not any((stopped(event, now, coordinator_runs=False) or ("",))[0] == MISSED for event in date_watches(events)):
        return True
    rows = sessions.listing()
    return None if rows is None else mail.coordinator_running(flags, rows)


def stopped_alarms(events, now, coordinator_runs):
    """(raised, cleared): the not-added and missed alarms each date watch calls for, and the ids of the others.
    When nobody can tell whether the coordinator runs, a missed alarm stays as it is."""
    kinds = (NOT_ADDED,) if coordinator_runs is None else tuple(STOPPED_ALARMS)
    found = {event["id"]: stopped(event, now, bool(coordinator_runs)) for event in date_watches(events)}
    raised = [stopped_alarm(event, *found[event["id"]]) for event in date_watches(events)
              if found[event["id"]] and found[event["id"]][0] in kinds]
    raised_ids = {alarm["alarm_id"] for alarm in raised}
    cleared = [alarm_prefix(event) + kind for event in date_watches(events) for kind in kinds
               if alarm_prefix(event) + kind not in raised_ids]
    return raised, cleared


def unread_since(job, since):
    """The labels of the folders the job's last record did not read for a reason that does not last, when that
    record came after since, else []."""
    if not (job.get("last_record_at") or 0) > since:
        return []
    labels = {f"{place}/{name}": label for place, name, label in job.get("watched", [])}
    return [files.one_line(labels.get(key, key)) for key in job.get("unread", job.get("not_checked", []))]


def late_alarm(event, since, job):
    """The late alarm. A watch that still sends records names the folders it has not read, so it does not read as a
    watch that stopped."""
    unread = unread_since(job, since)
    if unread:
        return watch_alarm(event, "late", "error", "alarm_late_unread", since=mail.time_of(since),
                           labels=names_within(unread, LATE_LABELS_CELLS))
    return watch_alarm(event, "late", "error", "alarm_late", since=mail.time_of(since))


def late_check(flags):
    """Raise the late, not-added and missed alarms of each date watch that calls for them and clear the others.
    The schedule lock comes first. Returns False when another step held it, so this check was skipped, else True."""
    if not mail.runs(flags, CHILD):
        return True
    try:
        with files.locked(schedule.LOCK, wait=LATE_LOCK_WAIT):
            events = schedule.read_events()
    except TimeoutError:
        return False
    now = clock.epoch()
    state = peek()
    late, on_time = late_watches(state, events, now)
    raised, cleared = stopped_alarms(events, now, coordinator_runs_now(flags, events, now))
    jobs = (state or new_state())["jobs"]
    for wanted in [late_alarm(event, since, jobs.get(event["id"], {})) for event, since in late] + raised:
        alarms.raise_alarm(wanted.pop("alarm_id"), ALARM_SOURCE, **wanted)
    for alarm_id in [alarm_prefix(event) + "late" for event in on_time] + cleared:
        alarms.clear_alarm(alarm_id)
    return True


def forget_old(state, at):
    oldest_known = mail.date_of(at - KNOWN_DAYS * DAY)
    oldest_run = at - RUN_DAYS * DAY
    state["known"] = {key: row for key, row in state["known"].items() if row["date"] >= oldest_known}
    today = mail.date_of(at)
    state["jobs"] = {event_id: recent_vouchers(recent_trips(recent_dates(job, oldest_known), at), today, oldest_known)
                     for event_id, job in state["jobs"].items()}
    for name in ("recorded", "no_record_told"):
        state[name] = {fire: when for fire, when in state[name].items() if when >= oldest_run}
    state["notes"] = [entry for entry in state["notes"] if entry["at"] > at - KNOWN_DAYS * DAY
                      or entry["state"] == PENDING]


def recent_dates(job, oldest):
    """The job's entry with only the made and told dates from oldest on. A reply watch's entry has none of them."""
    return dict(job, **{name: {key: day for key, day in job[name].items() if day >= oldest}
                        for name in ("made_events", "made_threads", "told_dates", "leave_events") if name in job})


def recent_trips(job, at):
    """The job's entry without the trips more than a day past. A trip with no leave time goes by its day."""
    if "leaves" not in job:
        return job
    oldest_day = mail.date_of(at - DAY)

    def lasts(kept):
        return kept["at"] > at - DAY if kept.get("at") else kept.get("date", "") >= oldest_day
    return dict(job, leaves={key: kept for key, kept in job["leaves"].items() if lasts(kept)})


def recent_vouchers(job, today, oldest):
    if "vouchers" not in job:
        return job
    return dict(job, vouchers=replies.recent_vouchers(job["vouchers"], today, oldest))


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


def has_work(state, events, fires, today=None):
    """Whether a prompt has a line to give or a change to keep, so a quiet prompt takes no lock and writes nothing.
    A held voucher that ended counts, so its code goes at the next prompt."""
    live = {event["id"] for event in events}
    today = today or mail.date_of(clock.epoch())
    return bool(no_record_runs(state, events, fires) or set(state["jobs"]) - live
                or any(entry["state"] == PENDING for entry in state["notes"])
                or any(replies.has_ended_voucher(job.get("vouchers", {}), today) for job in state["jobs"].values()))


def proposal_lapsed(proposal, events):
    """A date watch was asked for, and no job for it is proposed or Added. A Reject and a removal are kept as
    REJECTED, so this ask never reached the schedule, or its job is gone without a Reject or a removal."""
    return proposal.get("state") == ASKED and not date_watches(events)


def wants_proposal(proposal, events):
    return not date_watches(events) and proposal.get("state") not in (ASKED, REJECTED)


def mark_asked():
    """Keeps that the coordinator asked for a date watch, so the propose line stays away while the owner picks."""
    with held():
        save_proposal(ASKED, clock.epoch())


def rejected(event):
    """Keeps the owner's Reject of a date watch, or the removal of one, so the propose line stays away. pick and
    remove call it after they let go of the schedule lock."""
    if is_date_watch(event):
        with held():
            save_proposal(REJECTED, clock.epoch())


def lapse(events):
    """Clears an ask that no job reached, when that still holds under the lock, so the propose line comes back.
    Returns when it was asked, or None."""
    with held():
        proposal = read_proposal()
        if not proposal_lapsed(proposal, events):
            return None
        os.remove(proposal_file())
    asked = proposal.get("at")
    return asked if isinstance(asked, (int, float)) else clock.epoch()


def prompt_lines(flags, rows, starting=False):
    """The coordinator's lines at a prompt: once, the line that an ask for a date watch never reached the schedule;
    at its start the line that proposes a date watch while none exists and none was asked for or turned down, and
    the lines of each date watch that waits for its Add or missed a run; then each run that ended with no record,
    once, and a note that could not be written. While leave times run and a date watch is Added, it also asks once
    for the start point while none is kept, and once whether the phone rang after a route's first leave minute.
    Writes nothing when no watch job exists and no proposal lapsed. rows
    is the chat listing, or a step that reads it, so a quiet prompt never reads it."""
    events, fires = schedule_now()
    asked = lapse(events) if proposal_lapsed(read_proposal(), events) else None
    not_reached = [] if asked is None else [replies.say("watch_not_reached", since=mail.time_of(asked))]
    propose = [replies.say("watch_propose")] if starting and not not_reached and wants_proposal(
        read_proposal(), events) else []
    head = not_reached + propose + (stopped_lines(events, clock.epoch()) if starting else []) + leave_asks(
        flags, events)
    if not watches(events) or not has_work(peek() or new_state(), events, fires):
        return head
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
    return head + [no_record_line(titles[fire["event"]], fire) for fire in runs] + (
        [] if written else [replies.say("note_not_written")])


def leave_asks(flags, events):
    """The coordinator's leave time asks that are due, each given once. Takes the lock only when one is due."""
    if not mail.runs(flags, LEAVE_CHILD) or not any(not event.get("proposed") for event in date_watches(events)):
        return []
    now = clock.epoch()
    due = due_asks(read_leave(), (peek() or new_state())["jobs"], now)
    if not due:
        return []
    with held():
        leave = read_leave()
        due = due_asks(leave, (peek() or new_state())["jobs"], now)
        save_leave(dict(leave, asked=dict(leave["asked"], **{name: now for name, _ in due})))
    return [line for _, line in due]


def due_asks(leave, jobs, now):
    """[(ask, line)]: the start point ask while no stop is kept, and the sound ask for each route whose first leave
    minute has passed with no answer from the owner yet."""
    start = [(START_ASK, replies.say("start_point_ask"))] if leave["stop"] is None and \
        START_ASK not in leave["asked"] else []
    passed = sorted((kept["at"], kept["route"]) for job in jobs.values() for kept in job.get("leaves", {}).values()
                    if kept.get("at") and kept["at"] <= now and kept.get("route") == replies.LEAVE_EVENT)
    first = {}
    for at, route in passed:
        first.setdefault(route, at)
    sound = [(f"{SOUND_ASK}:{route}", replies.say("leave_sound_ask", route=route, times=names_within(
        [time.strftime("%H:%M", time.localtime(at - minutes * 60)) for minutes in sorted(leave["reminders"],
                                                                                          reverse=True)])))
        for route, at in first.items() if f"{SOUND_ASK}:{route}" not in leave["asked"] and route not in leave["rang"]]
    return start + sound


# what sweep format shows

def opens_unread(flags):
    """Whether the watch opens unread chats. With no flags given, the switch's default, on."""
    return flags is None or mail.runs(flags, OPEN_UNREAD)


def format_text(session, flags=None):
    """The record's format. For the chat that runs a date watch, also the browser rules, the unread rules that
    sweep.open_unread picks, the date rules and each folder's marker, and while leave times run the leave rules, the
    record's leaves, the reminder line and the start point. After the owner said leave reminders did not ring, the leave rules also say to push every trip."""
    events, fires = schedule_now()
    event = job_of_session(session, events, fires)
    sources = source_lines(files.one_line(event["target"]) if event is not None else None)
    if event is None:
        return "\n\n".join([replies.say("format"), *sources])
    job = (peek() or new_state())["jobs"].get(event["id"], {})
    labels = {f"{place}/{name}": label for place, name, label in job.get("watched", [])}
    markers = learn_markers(job.get("markers", {}), flags)
    marker_line = replies.say("format_markers", markers="; ".join(
        f"{labels.get(key, key)} ({marker})" for key, marker in markers.items())) if markers else \
        replies.say("format_no_marker")
    opens = opens_unread(flags)
    return "\n\n".join([replies.say("format"), replies.say("format_browser")]
                       + [replies.say("format_opened")] * opens
                       + [replies.say("browser_rules"), replies.say("unread_open" if opens else "unread_closed"),
                          replies.say("sources"), replies.say("job_dates"), marker_line, *sources]
                       + (leave_format() if flags is not None and mail.runs(flags, LEAVE_CHILD) else [])
                       + (voucher_format(job) if flags is not None and mail.runs(flags, VOUCHER_CHILD) else []))


def learn_markers(markers, flags):
    """The markers without those of a found source that is off or no longer found, so the run never reads one."""
    if not any(key.startswith(replies.LEARN_PLACE + "/") for key in markers):
        return markers
    names = {source["name"] for source in found_sources.found(clock.epoch(), off_list(flags or {}))}
    return {key: marker for key, marker in markers.items()
            if not key.startswith(replies.LEARN_PLACE + "/") or key.partition("/")[2] in names}


def since_of(marker, now):
    return int(marker) if isinstance(marker, str) and marker.isdigit() else chromium.micro_of(
        now - LEARN_BACK_DAYS * DAY)


def read_source(source, marker, off, now, forgotten):
    """(the source's folder line, its digest block, what it read) for one found source."""
    kinds = found_sources.read_kinds(source, off)
    read = chromium.read(source["path"], since_of(marker, now), now, kinds)
    name = source["name"]
    if read["state"] != replies.READ:
        return ({"place": replies.LEARN_PLACE, "folder": name, "label": name, "state": "not_read",
                 "reason": read["reason"]}, [], read)
    lines = digests.visit_lines(digests.visit_groups(read["visits"], forgotten)) \
        + digests.search_lines(read["searches"])
    folder = {"place": replies.LEARN_PLACE, "folder": name, "label": name, "state": "read",
              "marker": str(read["newest"]), "marker_seen": True, "rows_seen": 0, "empty_text_seen": True,
              "cut": False}
    return folder, [f"[{name}]", *lines] if lines else [], dict(read, kinds=kinds, entry=source["entry"])


def learned_kept(data, sources, off, reads):
    """data without the facts of a source that is gone or off, or of a visit that is gone."""
    entry_ids = [entry["id"] for entry in found_sources.entries()]
    data = learned.drop_gone(data, {source["name"] for source in sources},
                             {name: read["sites_present"] for name, read in reads.items()
                              if read["state"] == replies.READ and "browser_history" in read["kinds"]})
    for name in off:
        data = learned.drop_source(data, name, entry_ids)
    return data


def learn_text(session, flags):
    """What `sweep learn` prints for the chat that runs a date watch. That is the learning rules, the digest of each
    found source since its marker, and the folder line the record must carry for each source."""
    events, fires = schedule_now()
    event = job_of_session(session, events, fires)
    rules = replies.say("learn_rules")
    if event is None:
        return rules
    now, off = clock.epoch(), off_list(flags)
    every = found_sources.found(now)
    sources = [source for source in every if not found_sources.is_source_off(off, source)]
    if not every or not sources:
        return "\n\n".join([rules, replies.say("sources_none" if not every else "learn_off")])
    markers = (peek() or new_state())["jobs"].get(event["id"], {}).get("markers", {})
    today = mail.date_of(now)
    forgotten = learned.load_forgotten()
    results = [read_source(source, markers.get(f"{replies.LEARN_PLACE}/{source['name']}"), off, now,
                           lambda site: learned.is_forgotten(forgotten, site, today)) for source in sources]
    reads = {source["name"]: read for source, (_, _, read) in zip(sources, results)}
    with changing() as state:
        before = learned.load()
        after = learned_kept(before, every, off, reads)
        if after != before and learned.exists():
            learned.save(after)
        job = state["jobs"].get(event["id"], {})
        state["jobs"][event["id"]] = dict(job, learn={
            name: {"synced": read["synced"], "entry": read["entry"], "kinds": read["kinds"]}
            for name, read in reads.items() if read["state"] == replies.READ})
        save(state)
    text = digests.digest([block for _, block, _ in results])
    count = sum(1 for line in text.splitlines() if not line.startswith("["))
    kb = -(-len(text.encode("utf-8")) * 10 // 1024) / 10
    return "\n\n".join([rules, replies.say("learn_digest_head", count=count, kb=kb)] + ([text] if text else [])
                         + ["\n".join(json.dumps(folder, ensure_ascii=False) for folder, _, _ in results)])


def voucher_format(job):
    """The voucher rules and fields, the 90-day look's line while it runs, each brand line and each held voucher."""
    today = mail.date_of(clock.epoch())
    look = [replies.table_row("voucher_look", "go_on", day=job["look_from"])] if job.get("look_from") else (
        [] if job.get("looked_back") else [replies.table_row("voucher_look", "first")])
    return ([replies.say("voucher_rules"), replies.say("format_vouchers")] + look
            + learned.brand_lines(learned.peek(), today) + replies.held_lines(job.get("vouchers", {}), today))


def source_lines(dated_chat=None):
    """The line that lists the rows that wait on the user and name a source, then the record's answers field, and
    the event rule when a listed row has a calendar event hub made for it. Empty while no row is listed. dated_chat
    is the chat of the date watch that asks, the only watch shown the rows with an event in that chat."""
    from . import board  # only sweep format reads the chat board
    rows = board.source_rows(dated_chat)
    if not rows:
        return []
    listed = "; ".join(f'{chat} "{row}" ({source}' + (f", event {event})" if event else ")")
                       for chat, row, source, event in rows)
    return [replies.say("source_rows", rows=listed), replies.say("format_answers")] + \
        [replies.say("format_answers_event")] * any(event for *_, event in rows)


def leave_format():
    leave = read_leave()
    start = replies.table_row("start_point_line", "stop", stop=leave["stop"]) if leave["stop"] else \
        replies.table_row("start_point_line", "none")
    rang_no = [replies.say("leave_rang_no")] if rang_answers(leave).get(replies.LEAVE_EVENT) == "no" else []
    return [replies.say("leave_rules"), *rang_no, replies.say("format_leaves"), reminders_line(leave), start]


def made_answer(raw, session):
    """What `sweep made` answers: yes only when the date watch that runs in this chat added this event from this
    thread, or made this "Leave now" event for this trip and still keeps it. raw is the question's bytes. It changes
    nothing."""
    try:
        asked = replies.check_made_question(replies.parse(raw))
    except replies.Invalid as problem:
        raise Refused(replies.say("made_refused", why=str(problem))) from None
    event = job_of_session(session, *schedule_now())
    state = peek()
    job = state["jobs"].get(event["id"], {}) if event and state else {}
    if "trip" in asked:
        own = bool(job) and replies.leave_event_key(state["salt"], asked["event_id"], asked["trip"]) in job.get(
            "leave_events", {})
    else:
        own = bool(job) and replies.is_own_event(asked, job.get("made_events", {}), job.get("made_threads", {}),
                                                 state["salt"])
    return replies.say("made_yes" if own else "made_no")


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

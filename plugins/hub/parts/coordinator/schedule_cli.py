"""The coordinator's schedule step: add, bounds, pick, take, sent, start, done, decide, list, remove and the resume
worker.

The mod runs `take --session <its chat> --json` every 30 seconds in the coordinator chat. It sends what take
hands out with $.session.send, or with $.prompt.submit when the job is for the coordinator's own chat, which Claude
Code refuses as a send. It saves each result with `sent`, and shows the add dialog take names, whose answer
comes back through `pick`. A job's own chat asks for a range with `bounds`, and one dialog shows every waiting
range. A chat that gets a job runs `start` and `done`. Every change is made under the
schedule lock, and the alarm lock is taken only inside it. The pure core is lib/hub/schedule.py.
"""
import argparse
import json
import os
import subprocess
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import (alarms, clock, closed_chats, files, idle_chats, mail, newest, replies_state, resolve,  # noqa: E402
                 restart_answers, schedule, sessions)

PART = "schedule"
FLAG = "coordinator.schedule"
CATCH_UP_FLAG = "coordinator.schedule.catch_up_hours"
RESUME_SECONDS = 240  # the longest a resume worker waits for `chats resume`
NOT_COORDINATOR = {"coordinator": False, "sends": [], "dialog": None}
ZONE = ""  # the system's time zone, which TZ sets


def current_flags():
    return resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]


def catch_up_hours(flags):
    return mail.number(flags, CATCH_UP_FLAG, schedule.CATCH_UP_HOURS)


def restart_module():
    """restart.py from its own part folder, for its answers and its lock."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "restart", "restart.py")
    spec = importlib.util.spec_from_file_location("hub_restart_part", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def log_error(what, error):
    try:
        files.append_text(files.state_path("errors.log"), f"{clock.stamp()} {FLAG} {what} {type(error).__name__}\n")
    except OSError:
        pass


def started_detached(command, log):
    """Start a process that outlives this step, with no terminal and none of the step's pipes. Returns its pid."""
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "a") as output:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                   start_new_session=True)
    return process.pid


def is_coordinator(session, flags):
    record = sessions.record(session) or {}
    return mail.runs(flags, FLAG) and sessions.same_name(record.get("title"), mail.coordinator_name(flags))


def write_changed(before, after, now):
    schedule.save_fires([record for fire_id, record in after.items() if before.get(fire_id) != record], now)


# take, step by step: claim the slots, settle each open fire, tell the coordinator, close, then the alarms

def claim_all(events, fires, now, hours):
    """Claim every approved event's missed slots. Returns the moved events and the fires with the new ones."""
    def claim_one(event):
        try:
            return schedule.claimed(event, fires, now, hours, ZONE)
        except (ValueError, KeyError, TypeError) as error:  # a hand-edited job file must not stop the others
            log_error(f"claim {event.get('id')}", error)
            return event, None
    results = [claim_one(event) for event in events]
    moved = [event for event, _ in results]
    new = {fire["id"]: fire for _, fire in results if fire}
    return moved, dict(fires, **new)


def live_named(target, rows):
    """The live chats with this name: the ones in a terminal, else the ones in the background."""
    return sessions.live_chats(target, rows) or \
        [chat for row in rows or [] if isinstance(row, dict) and sessions.same_name(row.get("name"), target)
         for chat in [sessions.live_chat(row)] if chat]


def live_session(event, rows):
    """The session of the target's live chat: the one the job names, under any name and in the background too, else
    a chat in a terminal with the target's name, or None. A background chat found only by its name may be another
    folder's, so it never takes the job."""
    own = sessions.live_rows_of(event["session"], rows) if event.get("session") else []
    return (own or sessions.live_chats(event["target"], rows) or [{}])[0].get("session")


def closed_chat(target, rows, project_folder=None):
    """The newest closed chat with exactly this name, or None. With a project folder, only a chat of that one counts."""
    projects = closed_chats.projects_folder()
    live_names = closed_chats.live_names(rows)
    named = [chat for chat in closed_chats.named_chats(projects) if sessions.same_name(chat["name"], target)
             and project_folder in (None, chat["folder"])]
    return next((chat for chat in closed_chats.ranked(named, (), live_names, clock.epoch())
                 if closed_chats.working_folder(chat)), None)


def session_to_reopen(event, rows):
    """The session of the job's closed chat that was used last: the one the job holds, under any name, or a chat with
    the target's name that the user started fresh since in the same folder. When the transcript of the job's own chat
    is gone, its folder is not known, so no other chat takes the job."""
    held = closed_chats.chat_by_session(closed_chats.projects_folder(), event.get("session"))
    if event.get("session") and held is None:
        return event["session"]
    fresh = closed_chat(event["target"], rows, held and held["folder"])
    newest = max(filter(None, (held, fresh)), key=lambda chat: chat["active"], default={})
    return newest.get("session") or event.get("session")


def resumed(fire, event, rows, now):
    """The fire with a detached worker that reopens its closed chat, or unreachable when no chat is known.

    The job moves to that chat, so its next runs find it in the background too. Only the worker marks the fire as
    reopened, once it has launched the chat."""
    session = session_to_reopen(event, rows)
    if not session:
        return dict(fire, state="unreachable", reason="not_found", noted=False)
    if session != event.get("session"):
        schedule.write_event(dict(event, session=session))
    command = [sys.executable, "-I", files.STEP, "schedule", "resume-worker", fire["id"]]
    log = schedule.log_path(fire["id"])
    pid = started_detached(command, log)
    return dict(fire, state="resuming", session=session, resuming_since=now, resuming_awake=clock.awake(),
                reopened=False, worker={"pid": pid, "log": log})


def settled(fires, events, caller, now, hours):
    """Expire stale resumes, then hand out or reopen each job's due run. Returns the fires and the sends.

    When the chat listing fails, hub can not tell which chats run, so every due fire waits for the next take. A
    fire whose chat is closed also waits while a restart runs, since that restart may bring the chat back. A fire
    that waited too long this way is skipped or waits for the owner, so its lateness is checked first."""
    awake = clock.awake()
    expired = {fire_id: schedule.resume_expired(fire, now, awake) for fire_id, fire in fires.items()}
    checked, due = schedule.ready_runs(expired, events, now, hours)
    if not due:
        return checked, []
    rows = sessions.listing(max_age=0)
    if rows is None:
        return checked, []
    changed, sends = {}, []
    for fire in due:
        event = events[fire["event"]]
        session = live_session(event, rows)
        if session:
            record, send = schedule.handed_out(fire, event, session, caller, now, checked, ZONE)
            changed[fire["id"]] = record
            sends.append(send)
        elif not restart_busy():
            changed[fire["id"]] = resumed(fire, event, rows, now)
    return dict(checked, **changed), sends


def noted(fires, events, flags, now):
    """Send one note to the coordinator for each unreachable or undecided fire not told yet."""
    def told(fire):
        title, body = schedule.note_for(fire, events[fire["event"]], ZONE)
        note = mail.new_note("hub", True, mail.COORDINATOR, title, body, now)
        mail.create(note)
        try:
            mail.deliver(note, flags, sessions.listing(), now)
        except Exception as error:  # noqa: BLE001, the note is stored; a notice that fails is logged
            log_error("note", error)
        return dict(fire, noted=True)
    return {fire_id: told(fire) if fire["state"] in ("unreachable", "decision") and not fire.get("noted")
            and fire["event"] in events else fire for fire_id, fire in fires.items()}


def restart_busy():
    return restart_module()[0].running_now() is not None


def answered_hold(fire):
    """Whether the reopened chat answered hold after hub reopened it for this job."""
    held_at = restart_answers.hold_times().get(fire.get("session"))
    return mail.is_time(held_at) and held_at >= (fire.get("resuming_since") or 0)


def close_name(session, rows):
    """The chat's present name when restart's shutdown, which picks chats by name and splits names at commas, reaches
    only this chat by it, else None."""
    named = [row for row in sessions.one_row_per_chat(rows) if idle_chats.usable(row)]
    name = (sessions.row_for(named, session) or {}).get("name")
    shared = [row for row in named if sessions.same_name(row["name"], name)]
    return name if len(shared) == 1 and "," not in name else None


def hubs_copy(fire, pid):
    """Whether the chat still runs in the process hub launched, not in one the user opened since."""
    return pid is not None and pid == fire.get("reopened_pid")


def user_typed(fire):
    """Whether the user typed in the chat after hub reopened it for this job."""
    typed_at = (sessions.record(fire.get("session")) or {}).get("user_prompted")
    return mail.is_time(typed_at) and typed_at > (fire.get("resuming_since") or 0)


def closing(fire, flags, caller, now):
    """The close record for a reopened chat whose job is done: restart's shutdown started, or kept open."""
    if answered_hold(fire):
        return {"state": "kept", "reason": "it answered hold"}
    if user_typed(fire):
        return {"state": "kept", "reason": "the user has used it since"}
    rows = None
    if not mail.runs(flags, "restart"):
        reason = "restart is off"
    elif restart_busy():
        reason = "a restart kept running"
    else:
        rows, reason = sessions.listing(max_age=0), "the chat listing kept failing"
    if rows is None:  # tried again at the next take until CLOSE_KEEP is over
        return {"state": "kept", "reason": reason} if now - fire["done_at"] > schedule.CLOSE_KEEP else None
    row = sessions.row_for(sessions.one_row_per_chat(rows), fire["session"]) or {}
    if row and not hubs_copy(fire, row.get("pid")):
        return {"state": "kept", "reason": "hub did not start this copy"}
    name = close_name(fire["session"], rows)
    if name is None:
        return {"state": "kept", "reason": "no name that only it has"}
    _, restart_path = restart_module()
    command = [sys.executable, "-I", restart_path, "shutdown", "--only", name, "--caller", caller]
    pid = started_detached(command, schedule.log_path(fire["id"] + "-close"))
    return {"state": "started", "pid": pid, "command": command}


def closed(fires, events, flags, caller, now):
    """The fires with at most one new shutdown, since a second one would be refused while the first runs."""
    def due(fire):
        return fire["state"] == "done" and fire.get("reopened") and not fire.get("close") and \
            fire["event"] in events and now - fire["done_at"] < schedule.ALARM_DAYS * 86400
    changed = {}
    for fire in filter(due, fires.values()):
        found = closing(fire, flags, caller, now)
        if found:
            changed[fire["id"]] = dict(fire, close=found)
            if found["state"] == "started":
                break
    return dict(fires, **changed)


def alarms_set(fires, events, flags, now):
    wanted = schedule.wanted_alarms(fires, events, now, catch_up_hours(flags), ZONE)
    try:
        alarms.set_source("schedule", wanted, schedule.ALARM_PREFIX)
    except TimeoutError as error:
        log_error("alarms", error)


def dialog(events):
    """The dialog take names: a proposed job first, else one dialog for every waiting range, else None."""
    proposed = [event for event in events if event.get("proposed")]
    if not proposed:
        waiting = schedule.ranges_waiting(events)
        return ranges_dialog(waiting) if waiting else None
    event = proposed[0]
    if schedule.is_paced(event):
        bounds, now = event["bounds"], clock.epoch()
        text = schedule.say("schedule_confirm_adaptive", title=event["title"], target=event["target"],
                            every=schedule.gap_text(event["period"]),
                            next=schedule.slot_text(schedule.next_time(now, event["period"], bounds.get("hours"),
                                                                       ZONE), ZONE),
                            min=schedule.gap_text(bounds["min"]), max=schedule.gap_text(bounds["max"]),
                            hours=schedule.hours_text(bounds.get("hours")), work=event["work"])
        return {"id": event["id"], "text": text,
                "buttons": [schedule.say("schedule_confirm_add"), schedule.say("schedule_confirm_reject")]}
    if schedule.is_once(event):
        values = {"title": event["title"], "target": event["target"], "work": event["work"]}
        text = schedule.say("schedule_confirm_once_deadline", deadline=event["deadline"], **values) \
            if event.get("deadline") else schedule.say("schedule_confirm_once", **values)
        return {"id": event["id"], "text": text,
                "buttons": [schedule.say("schedule_confirm_add"), schedule.say("schedule_confirm_reject")]}
    try:
        upcoming = schedule.slot_text(schedule.next_slots(schedule.parse_cron(event["cron"]), clock.epoch(), 1,
                                                          ZONE)[0], ZONE)
    except ValueError:
        upcoming = "-"
    values = {"title": event["title"], "target": event["target"], "cron": event["cron"], "next": upcoming,
              "work": event["work"]}
    text = schedule.say("schedule_confirm_deadline", deadline=event["deadline"], **values) if event.get("deadline") \
        else schedule.say("schedule_confirm", **values)
    return {"id": event["id"], "text": text,
            "buttons": [schedule.say("schedule_confirm_add"), schedule.say("schedule_confirm_reject")]}


def take(session):
    flags = current_flags()
    if not is_coordinator(session, flags):
        return NOT_COORDINATOR
    with files.locked(schedule.LOCK):
        now = clock.epoch()
        events, before = schedule.read_events(), schedule.read_fires()
        moved, claimed_fires = claim_all(events, before, now, catch_up_hours(flags))
        # The new fires go first. A take that stops here is safe, since a claim skips a slot that has its fire.
        write_changed(before, claimed_fires, now)
        by_id = {event["id"]: event for event in moved}
        for old, new in zip(events, moved):
            if old != new:
                schedule.write_event(new)
        fires, sends = settled(claimed_fires, by_id, session, now, catch_up_hours(flags))
        fires = closed(noted(fires, by_id, flags, now), by_id, flags, session, now)
        write_changed(claimed_fires, fires, now)
        alarms_set(fires, by_id, flags, now)
        sends = [dict(send, text=newest.with_current_step(send["text"])) for send in sends]
        return {"coordinator": True, "sends": sends, "dialog": dialog(moved)}


# the other verbs

def changed_fire(fire_id, change):
    """Apply change(fire, now) -> (fire or None, exit code, line) under the lock and print the line."""
    with files.locked(schedule.LOCK):
        now = clock.epoch()
        fire = schedule.read_fires().get(fire_id)
        if fire is None:
            print(f"hub's schedule has no run {fire_id}.", file=sys.stderr)
            return 1
        record, code, line = change(fire, now)
        if record is not None and record != fire:
            schedule.save_fires([record], now)
    if line:
        print(line, file=sys.stdout if code == 0 else sys.stderr)
    return code


def target_session(target):
    """The session of the target chat: a live chat by that name, in a terminal first, else a closed named chat. None
    when unknown."""
    rows = sessions.listing(max_age=0)
    live = live_named(target, rows)
    if live:
        return live[0]["session"]
    return (closed_chat(target, rows) or {}).get("session")


def refused(line):
    print(line, file=sys.stderr)
    return 1


def pace_of(args):
    """(first gap, bounds) from --every, --min, --max and --hours, and None, or None and the refusal line."""
    if args.min is None or args.max is None:
        return None, schedule.table_text("schedule_bounds_refusals", "range_needed")
    gaps = []
    for written in (args.every, args.min, args.max):
        try:
            gaps.append(schedule.parse_gap(written))
        except ValueError:
            return None, schedule.table_text("schedule_next_refusals", "bad_period", period=files.one_line(written))
    every, shortest, longest = gaps
    problem = schedule.pace_problem(every, shortest, longest)
    if problem:
        return None, problem
    try:
        hours = schedule.parse_hours(args.hours) if args.hours else None
    except ValueError:
        return None, schedule.table_text("schedule_bounds_refusals", "hours", hours=files.one_line(args.hours))
    return (every, {"min": shortest, "max": longest, "hours": hours}), None


def add(args):
    title, target, work, deadline = (files.one_line(value) for value in
                                     (args.title, args.target, args.work, args.deadline or ""))
    problem = schedule.job_problem(title, target, work, deadline)
    if problem:
        print(f"The job was not added, because {problem}.", file=sys.stderr)
        return 1
    cron_line, every = args.cron, args.every
    if cron_line is not None and every is not None:
        if bool(cron_line) == bool(every):
            return refused(schedule.table_text("schedule_bounds_refusals", "both"))
        # as before one-time jobs, an empty flag next to a real one counts as not given
        cron_line, every = cron_line or None, every or None
    # with neither, the job runs one time after the Add; an empty one alone is refused below as a bad value
    pace, once = None, cron_line is None and every is None
    if every is not None:
        if deadline:
            return refused(schedule.table_text("schedule_bounds_refusals", "every_deadline"))
        pace, problem = pace_of(args)
        if problem:
            return refused(problem)
    elif args.min or args.max or args.hours:
        return refused(schedule.table_text("schedule_bounds_refusals", "range_with_cron"))
    elif not once:
        try:
            cron = schedule.parse_cron(cron_line)
            schedule.next_slots(cron, clock.epoch(), 1, ZONE)
        except ValueError as error:
            return refused(f"The cron line {cron_line!r} does not work, because {error}.")
    session = target_session(target)
    if session is None:
        print(f"No live or closed chat named {target} was found, so the job was not added.", file=sys.stderr)
        return 1
    event = schedule.new_event(title, target, session, work, " ".join((cron_line or "").split()),
                               deadline or None, clock.epoch(), pace, once)
    with files.locked(schedule.LOCK):
        schedule.write_event(event)
    print(schedule.say("schedule_proposed", event=event["id"]))
    return 0


def bounds_refusal(key, **values):
    return refused(schedule.table_text("schedule_bounds_refusals", key, **values))


def chat_name(session):
    """The name of a chat in the listing, or "" when it has none. Read before the schedule lock, since the listing
    may run a command."""
    if not session:
        return ""
    return (sessions.row_for(sessions.listing(max_age=0) or [], session) or {}).get("name") or ""


def bounds(args):
    """A range that a job which already runs asks for. Only the job's own chat may propose it, and it is saved as
    proposed_bounds, which changes nothing until the owner picks Add. A new range for a job whose range already
    waits takes its place."""
    pace, problem = pace_of(args)
    if problem:
        return refused(problem)
    every, asked = pace
    caller = own_session()
    name = chat_name(caller)
    with files.locked(schedule.LOCK):
        event = schedule.read_event(args.event)
        if not schedule.is_event(event):
            return refused(f"hub's schedule has no job {files.one_line(args.event)}.")
        if not caller or caller != event.get("session"):
            return bounds_refusal("other_chat", job=event["id"])
        if schedule.is_once(event):
            return bounds_refusal("once", job=event["id"])
        if event.get("deadline"):
            return bounds_refusal("deadline", job=event["id"])
        if event.get("proposed"):
            return bounds_refusal("proposed", job=event["id"])
        waiting = schedule.ranges_waiting(schedule.read_events())
        if event["id"] not in {other["id"] for other in waiting} and len(waiting) >= schedule.RANGES_WAITING:
            return bounds_refusal("full", count=schedule.RANGES_WAITING)
        proposer = schedule.clean_line(name or event["target"], schedule.TITLE_CELLS)  # the job's chat by default
        proposal = dict(asked, every=every, proposer=proposer, at=clock.epoch())
        schedule.write_event(dict(event, proposed_bounds=proposal))
    print(schedule.say("schedule_bounds_proposed", event=event["id"]))
    return 0


def ranges_dialog(waiting):
    """One dialog for every waiting range: a head for one or many, then one line per job with the chat that asked."""
    head = schedule.table_text("schedule_confirm_bounds", "one") if len(waiting) == 1 else \
        schedule.table_text("schedule_confirm_bounds", "many", count=len(waiting))
    lines = [schedule.say("schedule_confirm_bounds_line", title=event["title"], target=event["target"],
                          proposer=event["proposed_bounds"]["proposer"],
                          every=schedule.gap_text(event["proposed_bounds"]["every"]),
                          min=schedule.gap_text(event["proposed_bounds"]["min"]),
                          max=schedule.gap_text(event["proposed_bounds"]["max"]),
                          hours=schedule.hours_text(event["proposed_bounds"].get("hours"))) for event in waiting]
    return {"id": schedule.ranges_id(waiting), "text": "\n".join([head, *lines]),
            "buttons": [schedule.say("schedule_confirm_add"), schedule.say("schedule_confirm_reject")]}


def ranges_pick(dialog_id, label):
    """The owner's answer in the dialog for the waiting ranges. Add applies every range at once, and Do not add keeps
    every job as it is and clears the ranges. When the ranges changed after the dialog showed, either answer changes
    nothing, and the next dialog shows them all."""
    add_label, reject_label = schedule.say("schedule_confirm_add"), schedule.say("schedule_confirm_reject")
    with files.locked(schedule.LOCK):
        waiting = schedule.ranges_waiting(schedule.read_events())
        if not waiting:
            return refused(f"hub's schedule has no proposed job {files.one_line(dialog_id)}.")
        if label not in (add_label, reject_label):
            return refused(f"The dialog has no button {label!r}.")
        if dialog_id != schedule.ranges_id(waiting):
            return bounds_refusal("changed")
        now = clock.epoch()
        for event in waiting:
            kept = {key: value for key, value in event.items() if key != "proposed_bounds"}
            schedule.write_event(schedule.range_added(event, now, ZONE) if label == add_label else kept)
    return 0


def pick(event_id, label):
    """The owner's answer in the add dialog, which the mod runs outside any tool call.

    The coordinator's PreToolUse hook refuses a tool call that runs pick before it starts, whatever the
    call does to its own environment. This check is a second net for a plain tool call.
    """
    if files.in_tool_call():
        print(schedule.say("schedule_pick_refusal"), file=sys.stderr)
        return 1
    if event_id.startswith(schedule.RANGES_PREFIX):
        return ranges_pick(event_id, label)
    with files.locked(schedule.LOCK):
        event = schedule.read_event(event_id)
        if event is None or not event.get("proposed"):
            print(f"hub's schedule has no proposed job {event_id}.", file=sys.stderr)
            return 1
        if label == schedule.say("schedule_confirm_add"):
            schedule.write_event(schedule.approved(event, clock.epoch(), ZONE))
        elif label == schedule.say("schedule_confirm_reject"):
            schedule.remove_event(event_id)
        else:
            print(f"The dialog has no button {label!r}.", file=sys.stderr)
            return 1
    if label == schedule.say("schedule_confirm_reject"):
        kept_reject(event)
    return 0


def kept_reject(event):
    """Keeps the owner's Reject or removal of a date watch, after the schedule lock is let go. When the sweep's
    state stays busy, the coordinator hears at its next prompt that no job reached the schedule, and proposes the
    watch again."""
    try:
        replies_state.rejected(event)
    except replies_state.Refused:
        pass


def sent(fire_id, attempt, result, reason=None):
    """Save how a send went. A delivered run can still be refused, because the mod saves a job for the coordinator's
    own chat as delivered once it is queued, and Claude Code may drop it later."""
    def change(fire, now):
        if fire["attempt"] != attempt:
            return None, 0, None
        if result == "delivered" and fire["state"] == "taken":
            return dict(fire, state="delivered", refused=None), 0, None
        if result == "refused" and fire["state"] in ("taken", "delivered"):
            return dict(fire, state="waiting", next_try=now + schedule.RETRY,
                        refused=schedule.clean_line(reason, schedule.WHY_CELLS) or None), 0, None
        return None, 0, None
    return changed_fire(fire_id, change)


def start(fire_id):
    """Mark the run started. A run with no session takes the session of the chat that starts it."""
    def change(fire, now):
        if fire["state"] in schedule.PRE_START:
            return dict(fire, state="started", started_at=now, session=fire.get("session") or own_session()), 0, \
                schedule.say("schedule_started", fire=fire_id)
        return None, 0, schedule.say("schedule_already_started", fire=fire_id)
    return changed_fire(fire_id, change)


def ready_to_close(fire):
    """Tell restart's shutdown that this chat, reopened for its job, may close now. A hold it gave stays, and a chat
    the user opened or typed in gets no answer."""
    path = restart_answers.path_for(fire.get("session"))
    recorded_pid = (sessions.record(fire.get("session")) or {}).get("pid")
    if path and not answered_hold(fire) and not user_typed(fire) and \
            (recorded_pid is None or hubs_copy(fire, recorded_pid)):
        files.write_json(path, {"answer": "ready", "for": "shutdown", "jobs_may_stop": False, "time": time.time()})


def own_session():
    """The calling chat's session by the ledger step's own rule: Claude Code's variable in a tool call first, else
    its parent process. The step runs under python -I, so ledger_cli.py loads from its file."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ledger_cli.py")
    spec = importlib.util.spec_from_file_location("hub_ledger_part", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.own_session()


def next_refusal(key, **values):
    return 1, [schedule.table_text("schedule_next_refusals", key, **values)]


def ended(fire, event, result, line, gap, why, caller, now):
    """(exit code, lines, the fire, the job) for a run's done step. A self-paced job's chat may pick the next gap
    with gap and why. A run that its own chat ends without them counts as quiet. Any other chat may still end the
    run, but its plain done step does not count toward the quiet fallback, so it can not push the gap out. A
    refused pick returns no records, so nothing is saved, the run stays started and the chat runs done again."""
    own_chat = bool(caller) and caller in (fire.get("session"), (event or {}).get("session"))
    fire_id = fire["id"]
    paced = bool(event) and schedule.is_paced(event)
    if gap is not None:
        if fire["state"] == "done":
            return (*next_refusal("done", fire=fire_id), None, None)
        if not own_chat:
            return (*next_refusal("other_chat"), None, None)
        if event and schedule.is_once(event):
            return (*next_refusal("once"), None, None)
        if (event or {}).get("deadline"):
            return (*next_refusal("deadline"), None, None)
        if not paced:
            return (*next_refusal("fixed"), None, None)
        event, refusal = schedule.picked_gap(event, gap, why, now, ZONE)
        if refusal:
            return 1, [refusal], None, None
    elif paced and own_chat and fire["state"] != "done":
        event = schedule.quiet_fallback(event, now, ZONE)
    if fire.get("reopened"):  # under the lock, so no take starts the shutdown before the answer is there
        ready_to_close(fire)
    lost = [fire["lost"]] if fire.get("lost") else []  # the saved options the chat lost when hub reopened it
    report = " ".join([files.one_line(line), *lost]).strip()
    record = dict(fire, state="done", result=result, line=report, done_at=now,
                  **({"every": event["period"]} if paced else {}))
    lines = [" ".join([f"Scheduled job {fire_id} is saved as {result}.", *lost])]
    if gap is not None:
        lines.append(schedule.say("schedule_next_saved", next=schedule.slot_text(event["next_at"], ZONE),
                                  every=schedule.gap_text(event["period"])))
    return 0, lines, record, event if paced else None


def done(fire_id, result, line, gap=None, why=None):
    """Save a run's end. --next and --why come together or not at all, and only the run's own chat may give them.
    A why with nothing printable in it counts as no why."""
    if (gap is None) != (why is None) or (why is not None and not files.one_line(why)):
        return refused(next_refusal("no_why")[1][0])
    seconds = None
    if gap is not None:
        try:
            seconds = schedule.parse_gap(gap)
        except ValueError:
            return refused(next_refusal("bad_period", period=files.one_line(gap))[1][0])
    caller = own_session()
    with files.locked(schedule.LOCK):
        now = clock.epoch()
        fire = schedule.read_fires().get(fire_id)
        if fire is None:
            return refused(f"hub's schedule has no run {fire_id}.")
        event = schedule.readable_json(schedule.event_path(fire["event"]))
        code, lines, record, changed_event = ended(fire, event if schedule.is_event(event) else None, result, line,
                                                   seconds, why, caller, now)
        if changed_event is not None and changed_event != event:  # the job first: a stop between leaves the run open
            schedule.write_event(changed_event)
        if record is not None and record != fire:
            schedule.save_fires([record], now)
    print("\n".join(lines), file=sys.stdout if code == 0 else sys.stderr)
    return code


def decide(fire_id, choice):
    def change(fire, now):
        if fire["state"] not in ("unreachable", "decision"):
            return None, 1, f"Scheduled job {fire_id} does not wait for a decision, so nothing changed."
        if choice == "run":
            return dict(fire, state="claimed", claimed_at=now, noted=False, reason=None), 0, \
                f"Scheduled job {fire_id} runs at the coordinator's next check."
        return dict(fire, state="skipped", reason="owner", skipped_at=now), 0, f"Scheduled job {fire_id} is skipped."
    return changed_fire(fire_id, change)


def resume_worker(fire_id):
    """Reopen the fire's closed chat, then record how it went, only while the fire still waits on it.

    A chat that came back after the take stopped waiting still gets its job, unless the owner answered already."""
    with files.locked(schedule.LOCK):  # the take that started this worker holds it until the fire is saved
        fire = schedule.read_fires().get(fire_id)
    if fire is None or not fire.get("session"):
        return 1
    try:
        result = subprocess.run([sys.executable, "-I", files.STEP, "chats", "resume", fire["session"]],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=RESUME_SECONDS)
        outcome = schedule.worker_result(result.returncode, result.stderr, result.stdout)
    except (OSError, subprocess.SubprocessError):
        outcome = schedule.worker_result(1, "")
    if outcome.get("reopened"):  # the listing in which `chats resume` saw the chat is still cached
        live = sessions.live_rows_of(outcome.get("session") or fire["session"], sessions.listing())
        outcome["reopened_pid"] = live[0]["pid"] if live else None

    def change(current, now):
        late = current["state"] == "unreachable" and current.get("reason") == "never_showed"
        if current["state"] != "resuming" and not (late and outcome["state"] == "live"):
            return None, 0, None
        event = schedule.read_event(current["event"])
        if event and outcome.get("session"):  # the copy has the whole chat, so later runs go to it too
            schedule.write_event(dict(event, session=outcome["session"]))
        return dict(current, **{"reason": None, **outcome}), 0, None
    return changed_fire(fire_id, change)


def next_text(event, now):
    try:
        upcoming = schedule.next_time_of(event, now, ZONE)
    except (ValueError, KeyError, TypeError):
        upcoming = None
    return schedule.slot_text(upcoming, ZONE) if upcoming else "-"


def pace_columns(event):
    """A self-paced job's gap, bounds, last reason and when it changed, each cleaned to one line."""
    if not schedule.is_paced(event):
        return {}
    changed = event.get("period_at")
    return {"every": schedule.gap_text(event["period"]), "bounds": schedule.bounds_text(event["bounds"]),
            "why": schedule.clean_line(event.get("period_why"), schedule.WHY_CELLS),
            "changed": schedule.slot_text(changed, ZONE) if changed else "-"}


def once_columns(event, fires):
    """A one-time job's mark, and whether it is over as done or as skipped. Both stay false while its run is open or
    a pause holds it."""
    if not schedule.is_once(event):
        return {}
    skipped = schedule.once_skipped(event, fires)
    return {"once": True, "done": schedule.once_over(event, fires) and not skipped, "skipped": skipped}


def listed():
    events, fires, now = schedule.read_events(), schedule.read_fires(), clock.epoch()
    rows = []
    for event in events:
        open_runs = [fire for fire in schedule.open_fires(fires) if fire["event"] == event["id"]]
        rows.append({"id": event["id"], "title": event["title"], "target": event["target"], "cron": event["cron"],
                     "proposed": event.get("proposed"), "paused": bool(event.get("paused")),
                     "next": next_text(event, now), **pace_columns(event), **once_columns(event, fires),
                     "open": [fire["id"] for fire in open_runs],
                     "refused": {fire["id"]: fire["refused"] for fire in open_runs if fire.get("refused")}})
    print(json.dumps(rows, indent=2, ensure_ascii=False))
    return 0


def paused(event, pause_it, now):
    """The event paused, or running again from now on so the slots it slept through never run.

    A self-paced job runs again one gap from now, inside its active hours. Running a job again that was not paused
    changes nothing, so no unclaimed slot is lost.
    """
    if pause_it:
        return dict(event, paused=True)
    if not event.get("paused"):
        return event
    if schedule.is_paced(event):
        return dict(event, paused=False, last_slot=now,
                    next_at=schedule.next_time(now, event["period"], event["bounds"].get("hours"), ZONE))
    if schedule.is_once(event):
        # Its one run keeps the time of the Add, so a late check still counts from the Add.
        return dict(event, paused=False)
    return dict(event, paused=False, last_slot=now)


def unpaused_runs(event, runs, now):
    """The job's runs once it runs again. A one-time job's one run that the pause held is claimed again, or waits for
    the owner when it is late and the job has a deadline, since the job has no later time to run. Any other run stays
    skipped. The held run is freed even when the saved job no longer says paused, such as a hand-edited or cut-off
    job."""
    held = schedule.once_run(event, runs)
    if not schedule.held_by_pause(held):
        return runs
    return dict(runs, **{held["id"]: schedule.released_from_pause(held, event, now)})


def pause_text(event, pause_it, runs):
    """What the chat reads after a pause or a run again. A one-time job has no next time, so the pause does not skip
    its one run, unless that run is over."""
    job = event["id"]
    if pause_it:
        return f"The job {job} is paused and sends nothing until `schedule pause {job} --off`."
    if not schedule.is_once(event):
        return f"The job {job} runs again from its next time. The times it missed while paused do not run."
    if schedule.once_over(event, runs):
        return f"The job {job} runs again, but its one run is over, so it sends nothing more."
    late_rule = " Since the job has a deadline, a late run waits for the owner's answer first." \
        if event.get("deadline") else ""
    return (f"The job {job} runs again. It runs only one time, so the pause does not skip its run. If the pause held "
            f"that run, it goes out as its next attempt.{late_rule}")


def pause(event_id, pause_it):
    """Pause or run again a job. A pause also skips the job's runs that have not gone out yet."""
    with files.locked(schedule.LOCK):
        now = clock.epoch()
        event = schedule.read_event(event_id)
        if event is not None:
            before = {fire_id: fire for fire_id, fire in schedule.read_fires().items() if fire["event"] == event_id}
            after = {fire_id: schedule.held_for_pause(fire, now) for fire_id, fire in before.items()} if pause_it \
                else unpaused_runs(event, before, now)
            # A pause saves the job before it holds the runs. A run again frees the runs before it saves the job. When
            # the step stops halfway, the job still reads as paused, so the list tells a chat to run it again.
            if pause_it:
                schedule.write_event(paused(event, pause_it, now))
            write_changed(before, after, now)
            if not pause_it:
                schedule.write_event(paused(event, pause_it, now))
    if event is None:
        print(f"hub's schedule has no job {event_id}.", file=sys.stderr)
        return 1
    print(pause_text(event, pause_it, after))
    return 0


def remove(event_id):
    with files.locked(schedule.LOCK):
        event = schedule.read_event(event_id)
        gone = event is not None and schedule.remove_event(event_id)
    if not gone:
        print(f"hub's schedule has no job {event_id}.", file=sys.stderr)
        return 1
    kept_reject(event)
    print(f"The job {event_id} is removed from hub's schedule.")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="schedule")
    verbs = parser.add_subparsers(dest="verb", required=True)
    command = verbs.add_parser("add")
    for name in ("--title", "--target", "--work"):
        command.add_argument(name, required=True)
    for name in ("--cron", "--every", "--min", "--max", "--hours", "--deadline"):
        command.add_argument(name)
    command = verbs.add_parser("bounds")
    command.add_argument("event")
    for name in ("--every", "--min", "--max"):
        command.add_argument(name, required=True)
    command.add_argument("--hours")
    command = verbs.add_parser("take")
    command.add_argument("--session", required=True)
    command.add_argument("--json", action="store_true")
    command = verbs.add_parser("pick")
    command.add_argument("event")
    command.add_argument("label")
    command = verbs.add_parser("sent")
    command.add_argument("fire")
    command.add_argument("attempt", type=int)
    command.add_argument("result", choices=["delivered", "refused"])
    command.add_argument("--reason")
    for verb in ("start", "resume-worker", "remove"):
        verbs.add_parser(verb).add_argument("subject")
    command = verbs.add_parser("done")
    command.add_argument("fire")
    command.add_argument("result", choices=["ok", "failed"])
    command.add_argument("line", nargs="?", default="")
    command.add_argument("--next", dest="gap")
    command.add_argument("--why")
    command = verbs.add_parser("decide")
    command.add_argument("fire")
    command.add_argument("choice", choices=["run", "skip"])
    verbs.add_parser("list")
    command = verbs.add_parser("pause")
    command.add_argument("event")
    command.add_argument("--off", action="store_true")
    args = parser.parse_args(argv)
    if args.verb == "take":
        print(json.dumps(take(args.session), ensure_ascii=False))
        return 0
    actions = {
        "add": lambda: add(args),
        "bounds": lambda: bounds(args),
        "pick": lambda: pick(args.event, args.label),
        "sent": lambda: sent(args.fire, args.attempt, args.result, args.reason),
        "start": lambda: start(args.subject),
        "done": lambda: done(args.fire, args.result, args.line, args.gap, args.why),
        "decide": lambda: decide(args.fire, args.choice),
        "resume-worker": lambda: resume_worker(args.subject),
        "list": listed,
        "remove": lambda: remove(args.subject),
        "pause": lambda: pause(args.event, not args.off),
    }
    return actions[args.verb]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

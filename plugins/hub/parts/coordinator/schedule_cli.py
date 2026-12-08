"""The coordinator's schedule step: add, pick, take, sent, start, done, decide, list, remove and the resume worker.

The mod runs `take --session <its chat> --json` every 30 seconds in the coordinator chat. It sends what take
hands out with $.session.send, saves each result with `sent`, and shows the add dialog take names, whose answer
comes back through `pick`. A chat that gets a job runs `start` and `done`. Every change is made under the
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

from hub import alarms, clock, closed_chats, files, mail, resolve, schedule, sessions  # noqa: E402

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


def pid_runs(pid):
    try:
        os.kill(pid, 0)
    except (OSError, ValueError, TypeError):
        return False
    return True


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


def live_session(event, rows):
    """The session of the target's live chat, preferring the one the job names, or None."""
    found = sessions.live_chats(event["target"], rows)
    preferred = [chat for chat in found if chat["session"] == event.get("session")]
    return (preferred or found or [{}])[0].get("session")


def resumed(fire, event, now):
    """The fire with a detached worker that reopens its closed chat, or unreachable when no chat is known."""
    if not event.get("session"):
        return dict(fire, state="unreachable", reason="not_found", noted=False)
    command = [sys.executable, "-I", files.STEP, "schedule", "resume-worker", fire["id"]]
    log = schedule.log_path(fire["id"])
    pid = started_detached(command, log)
    return dict(fire, state="resuming", resuming_since=now, reopened=True, worker={"pid": pid, "log": log})


def settled(fires, events, caller, now):
    """Expire stale resumes, then hand out or reopen every fire that is due. Returns the fires and the sends."""
    expired = {fire_id: schedule.resume_expired(fire, now) for fire_id, fire in fires.items()}
    due = [fire for fire in expired.values() if fire["event"] in events and not events[fire["event"]].get("paused")
           and schedule.ready_to_hand_out(fire, now)]
    if not due:
        return expired, []
    rows = sessions.listing(max_age=0)
    changed, sends = {}, []
    for fire in due:
        event = events[fire["event"]]
        session = live_session(event, rows)
        if session:
            record, send = schedule.handed_out(fire, event, session, caller, now)
            changed[fire["id"]] = record
            sends.append(send)
        else:
            changed[fire["id"]] = resumed(fire, event, now)
    return dict(expired, **changed), sends


def noted(fires, events, flags, now):
    """Send one note to the coordinator for each unreachable or undecided fire not told yet."""
    def told(fire):
        title, body = schedule.note_for(fire, events[fire["event"]], ZONE)
        note = mail.new_note("hub", True, mail.COORDINATOR, title, body, now)
        mail.create(note)
        try:
            mail.deliver(note, flags, None, now)
        except Exception as error:  # noqa: BLE001, the note is stored; a notice that fails is logged
            log_error("note", error)
        return dict(fire, noted=True)
    return {fire_id: told(fire) if fire["state"] in ("unreachable", "decision") and not fire.get("noted")
            and fire["event"] in events else fire for fire_id, fire in fires.items()}


def restart_busy():
    lock = (files.read_text(files.state_path(os.path.join("restart", "lock"))) or "").strip()
    return lock.isdigit() and pid_runs(int(lock))


def closing(fire, event, flags, caller, now):
    """The close record for a reopened chat whose job is done: restart's shutdown started, or kept open."""
    if mail.runs(flags, "restart") and not restart_busy():
        _, restart_path = restart_module()
        command = [sys.executable, "-I", restart_path, "shutdown", "--only", event["target"], "--caller", caller]
        pid = started_detached(command, schedule.log_path(fire["id"] + "-close"))
        return {"state": "started", "pid": pid, "command": command}
    if now - fire["done_at"] > schedule.CLOSE_KEEP:
        reason = "restart is off" if not mail.runs(flags, "restart") else "a restart kept running"
        return {"state": "kept", "reason": reason}
    return None


def closed(fires, events, flags, caller, now):
    def due(fire):
        return fire["state"] == "done" and fire.get("reopened") and not fire.get("close") and \
            fire["event"] in events and now - fire["done_at"] < schedule.ALARM_DAYS * 86400
    changed = {fire["id"]: dict(fire, close=found) for fire in fires.values() if due(fire)
               for found in [closing(fire, events[fire["event"]], flags, caller, now)] if found}
    return dict(fires, **changed)


def alarms_set(fires, events, flags, now):
    wanted = schedule.wanted_alarms(fires, events, now, catch_up_hours(flags), ZONE)
    try:
        alarms.set_source("schedule", wanted, schedule.ALARM_PREFIX)
    except TimeoutError as error:
        log_error("alarms", error)


def dialog(events):
    proposed = [event for event in events if event.get("proposed")]
    if not proposed:
        return None
    event = proposed[0]
    try:
        upcoming = schedule.slot_text(schedule.next_slots(schedule.parse_cron(event["cron"]), clock.epoch(), 1,
                                                          ZONE)[0], ZONE)
    except ValueError:
        upcoming = "-"
    text = schedule.say("schedule_confirm", title=event["title"], target=event["target"], cron=event["cron"],
                        next=upcoming, work=event["work"])
    return {"id": event["id"], "text": text,
            "buttons": [schedule.say("schedule_confirm_add"), schedule.say("schedule_confirm_reject")]}


def take(session):
    flags = current_flags()
    if not is_coordinator(session, flags):
        return NOT_COORDINATOR
    with files.locked(schedule.LOCK):
        now = clock.epoch()
        events, before = schedule.read_events(), schedule.read_fires()
        moved, fires = claim_all(events, before, now, catch_up_hours(flags))
        by_id = {event["id"]: event for event in moved}
        for old, new in zip(events, moved):
            if old != new:
                schedule.write_event(new)
        fires, sends = settled(fires, by_id, session, now)
        fires = closed(noted(fires, by_id, flags, now), by_id, flags, session, now)
        write_changed(before, fires, now)
        alarms_set(fires, by_id, flags, now)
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
    """The session of the target chat: a live chat by that name, else a closed named chat. None when unknown."""
    rows = sessions.listing(max_age=0)
    live = sessions.live_chats(target, rows)
    if live:
        return live[0]["session"]
    live_names = [row.get("name") for row in rows or [] if isinstance(row, dict) and row.get("name")]
    found = closed_chats.closed_chats(closed_chats.projects_folder(), clock.epoch(), closed_chats.call_words(target),
                                      live_names)
    return next((chat["session"] for chat in found if sessions.same_name(chat.get("name"), target)), None)


def add(args):
    title, target, work = (files.one_line(value) for value in (args.title, args.target, args.work))
    problem = schedule.job_problem(title, target, work)
    if problem:
        print(f"The job was not added, because {problem}.", file=sys.stderr)
        return 1
    try:
        cron = schedule.parse_cron(args.cron)
        schedule.next_slots(cron, clock.epoch(), 1, ZONE)
    except ValueError as error:
        print(f"The cron line {args.cron!r} does not work, because {error}.", file=sys.stderr)
        return 1
    session = target_session(target)
    if session is None:
        print(f"No live or closed chat named {target} was found, so the job was not added.", file=sys.stderr)
        return 1
    event = schedule.new_event(title, target, session, work, " ".join(args.cron.split()),
                               args.deadline, clock.epoch())
    with files.locked(schedule.LOCK):
        schedule.write_event(event)
    print(schedule.say("schedule_proposed", event=event["id"]))
    return 0


def pick(event_id, label):
    """The owner's answer in the add dialog, which the mod runs outside any tool call.

    The coordinator's PreToolUse hook refuses a tool call that runs pick before it starts, whatever the
    call does to its own environment. This check is a second net for a plain tool call.
    """
    if files.in_tool_call():
        print(schedule.say("schedule_pick_refusal"), file=sys.stderr)
        return 1
    with files.locked(schedule.LOCK):
        event = schedule.read_event(event_id)
        if event is None or not event.get("proposed"):
            print(f"hub's schedule has no proposed job {event_id}.", file=sys.stderr)
            return 1
        if label == schedule.say("schedule_confirm_add"):
            schedule.write_event(dict(event, proposed=False, last_slot=clock.epoch()))
        elif label == schedule.say("schedule_confirm_reject"):
            schedule.remove_event(event_id)
        else:
            print(f"The dialog has no button {label!r}.", file=sys.stderr)
            return 1
    return 0


def sent(fire_id, attempt, result):
    def change(fire, now):
        if fire["state"] != "taken" or fire["attempt"] != attempt:
            return None, 0, None
        if result == "delivered":
            return dict(fire, state="delivered"), 0, None
        return dict(fire, state="waiting", next_try=now + schedule.RETRY), 0, None
    return changed_fire(fire_id, change)


def start(fire_id):
    def change(fire, now):
        if fire["state"] in schedule.PRE_START:
            return dict(fire, state="started", started_at=now), 0, schedule.say("schedule_started", fire=fire_id)
        return None, 0, schedule.say("schedule_already_started", fire=fire_id)
    return changed_fire(fire_id, change)


def ready_to_close(session):
    """Tell restart's shutdown that this chat, reopened for its job, may close now."""
    restart, _ = restart_module()
    path = restart.answer_path(session)
    if path:
        files.write_json(path, {"answer": "ready", "for": "shutdown", "jobs_may_stop": False, "time": time.time()})


def done(fire_id, result, line):
    def change(fire, now):
        record = dict(fire, state="done", result=result, line=files.one_line(line), done_at=now)
        return record, 0, f"Scheduled job {fire_id} is saved as {result}."
    code = changed_fire(fire_id, change)
    fire = schedule.read_fires().get(fire_id) or {}
    if code == 0 and fire.get("reopened") and fire.get("session"):
        ready_to_close(fire["session"])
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
    """Reopen the fire's closed chat, then record live or unreachable, only while the fire still waits on it."""
    fire = schedule.read_fires().get(fire_id)
    if fire is None or not fire.get("session"):
        return 1
    try:
        result = subprocess.run([sys.executable, "-I", files.STEP, "chats", "resume", fire["session"]],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=RESUME_SECONDS)
        outcome = schedule.worker_result(result.returncode, result.stderr)
    except (OSError, subprocess.SubprocessError):
        outcome = schedule.worker_result(1, "")

    def change(current, now):
        if current["state"] != "resuming":
            return None, 0, None
        return dict(current, **outcome), 0, None
    return changed_fire(fire_id, change)


def listed():
    events, fires = schedule.read_events(), schedule.read_fires()
    rows = [{"id": event["id"], "title": event["title"], "target": event["target"], "cron": event["cron"],
             "proposed": event.get("proposed"), "paused": bool(event.get("paused")),
             "open": [fire["id"] for fire in schedule.open_fires(fires) if fire["event"] == event["id"]]}
            for event in events]
    print(json.dumps(rows, indent=2, ensure_ascii=False))
    return 0


def paused(event, pause_it, now):
    """The event paused, or running again from now on so the slots it slept through never run.

    Running a job again that was not paused changes nothing, so no unclaimed slot is lost.
    """
    if pause_it:
        return dict(event, paused=True)
    return dict(event, paused=False, last_slot=now) if event.get("paused") else event


def pause(event_id, pause_it):
    """Pause or run again a job. A pause also skips the job's runs that have not gone out yet."""
    with files.locked(schedule.LOCK):
        now = clock.epoch()
        event = schedule.read_event(event_id)
        if event is not None:
            schedule.write_event(paused(event, pause_it, now))
            before = {fire_id: fire for fire_id, fire in schedule.read_fires().items() if fire["event"] == event_id}
            if pause_it:
                write_changed(before, {fire_id: schedule.held_for_pause(fire, now) for fire_id, fire in before.items()},
                              now)
    if event is None:
        print(f"hub's schedule has no job {event_id}.", file=sys.stderr)
        return 1
    print(f"The job {event_id} is paused and sends nothing until `schedule pause {event_id} --off`." if pause_it
          else f"The job {event_id} runs again from its next time. The times it missed while paused do not run.")
    return 0


def remove(event_id):
    with files.locked(schedule.LOCK):
        gone = schedule.read_event(event_id) is not None and schedule.remove_event(event_id)
    if not gone:
        print(f"hub's schedule has no job {event_id}.", file=sys.stderr)
        return 1
    print(f"The job {event_id} is removed from hub's schedule.")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="schedule")
    verbs = parser.add_subparsers(dest="verb", required=True)
    command = verbs.add_parser("add")
    for name in ("--title", "--target", "--cron", "--work"):
        command.add_argument(name, required=True)
    command.add_argument("--deadline")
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
    for verb in ("start", "resume-worker", "remove"):
        verbs.add_parser(verb).add_argument("subject")
    command = verbs.add_parser("done")
    command.add_argument("fire")
    command.add_argument("result", choices=["ok", "failed"])
    command.add_argument("line", nargs="?", default="")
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
        "pick": lambda: pick(args.event, args.label),
        "sent": lambda: sent(args.fire, args.attempt, args.result),
        "start": lambda: start(args.subject),
        "done": lambda: done(args.fire, args.result, args.line),
        "decide": lambda: decide(args.fire, args.choice),
        "resume-worker": lambda: resume_worker(args.subject),
        "list": listed,
        "remove": lambda: remove(args.subject),
        "pause": lambda: pause(args.event, not args.off),
    }
    return actions[args.verb]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

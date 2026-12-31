"""The periodic check in the coordinator chat, run as `check --session <its chat> --json`.

hub's mod runs it every five minutes in the coordinator chat, idle or busy, and it uses no model. It prints
{"coordinator": bool, "prompt": str or null, "sends": list}, and the mod submits the prompt in that chat. In a chat
that is not the coordinator, or with upkeep off, coordinator is false and the mod stops asking. The sweep below runs
only while task_sweep.periodic is on too.

It wakes the chat only for something new. While the user is here, that is a question that has waited every_hours, at
most once per every_hours. That clock runs from the last sweep or the user's last return, whichever is later, since a
return already brings every waiting row. At any time, it is also a new question that holds up work, which no line has
shown yet, once it is three minutes old. The wait lets the asking chat's own message come first. Stalled rows go to
their own chats as due work (due_stalled.py), so no wake here is for them.

A row that woke the chat comes back after every_hours, then after twice and four times as long. When the user comes
back, that starts over. A wake while the user is here leaves a mark, and the next coordinator prompt takes it
(handler.task_sweep). An open mark holds back other wakes, except a mark left while busy when the user is away (see
below). A mark older than the period counts as lost. The check wakes the chat at most ten times a day. With
away_guard off, hub can not tell whether the user is here, so only the wake for a new question that holds up work
runs.

The mod adds --busy while the coordinator chat is not idle. Then the check prints no prompt and counts no wake. A
sweep that falls due still leaves its mark, which the chat's next prompt takes, and a new question that holds up
work waits for an idle check. The ten-a-day cap applies only to wakes, so it does not hold back a mark. A mark left
while busy wakes the chat at the first idle check under the cap while the user is here, unless a prompt took it.
While the user is away, it does not hold back the wake for a new question that holds up work, and that wake's prompt
takes the mark, so the left sweep runs with it. Skip on its alarm drops the rows that sweep carried, with the rows of
each newer sweep its alarm followed. When a Try again joined other rows to it, those stay due as a new mark from the
time of the Skip.

The mod also adds --typed while the user has text in the coordinator's prompt box. Then a start item for the
coordinator itself, such as its own restart, holds wait, so no run stops the chat while the user types. The item
goes out as usual at the next check with an empty box.

The check also hands out due work (hub.due_work). It looks before the lock and decides under it. Just before the save,
it leaves each line for a chat as a chat notice. The mod sends each message in "sends" and reports it with
`check sent <id> <attempt> delivered|refused`. When a due item is late, the check raises an alarm after the lock, and
the alarm's buttons run `check decide <id> run|skip`.

While coordinator.lost_orders is on, the check starts `orders read` as its own process, so it reads no new lines of
a chat file itself and never waits for the read.

The check keeps its own health in the state. It marks when it starts and when it ends, so a check that never ended,
as when it ran out of time, counts as failed at the next start. A kind of due work whose look failed counts as failed
too, and so does a read of the user's messages that failed or never ended (in the read's own store). Before any due
work, the check raises one alarm for each of these that failed at least FAILING_TIMES in a row over FAILING_HOURS. A
day with no check raises nothing, since only a run counts. The alarm ends once its part works again.

The state is in coordinator_periodic.json, under coordinator_periodic.lock. decide holds the rules and is pure.
"""
import argparse
import dataclasses
import importlib.util
import json
import os
import subprocess
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import alarms, board, chat_notices, clock, due_work, files, mail, needs_you, newest, resolve, sessions  # noqa: E402
from hub import notes_folder  # noqa: E402
from hub.clock import local as zoned_time  # noqa: E402  by name, since the privacy scan takes the dotted call for a host name

EVERY_HOURS = 4  # the default of task_sweep.periodic.every_hours
EVERY_HOURS_RANGE = (1, 24)
URGENT_SECONDS = 180  # how long a new question that holds up work waits, so its chat's own message comes first
KEEP_SECONDS = 7 * 86400  # how long a wake is remembered
DAY_SECONDS = 86400
NOT_COORDINATOR = {"coordinator": False, "prompt": None}
ALARM_SOURCE = "due"
ALARM_PREFIX = "due:"
ALARM_LEVEL = "warning"
FAILING_PREFIX = "coordinator:failing:"  # then check, orders (the read) or due-<kind>
FAILING_HOURS = 24
FAILING_TIMES = 3
ORDERS_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "orders_cli.py")


def loaded(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


handler = loaded("hub_coordinator_check_handler", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                 "handler.py"))


# the pure core

def is_time(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def backoff_seconds(entry, period):
    """How long a row waits before it can wake the chat again. The period, then twice and four times as long."""
    return period * 2 ** min(entry["count"] - 1, 2)


def kept_woken(state, now, came_back, current):
    """The last wake of each row that still counts. The row still waits, the user has not come back since, and the
    wake is less than a week old."""
    woken = state.get("woken") if isinstance(state.get("woken"), dict) else {}
    return {key: entry for key, entry in woken.items()
            if key in current and isinstance(entry, dict) and is_time(entry.get("at"))
            and isinstance(entry.get("count"), int) and entry["count"] > 0
            and entry["at"] >= came_back and now - entry["at"] < KEEP_SECONDS}


def open_mark(state, now, period):
    """The sweep the last wake left due, while it is younger than the period, or None."""
    due = state.get("due")
    return due if isinstance(due, dict) and is_time(due.get("at")) and now - due["at"] < period else None


def lost_mark(state, mark):
    """The last mark that grew older than the period before a prompt took it, or None. due_sweep reads it, so a lost
    mark does not count as taken."""
    due = state.get("due")
    if mark is None and isinstance(due, dict) and is_time(due.get("at")):
        return due
    return state["lost"] if isinstance(state.get("lost"), dict) else None


def decide(state, now, here, came_back, questions, period, busy=False):
    """The new state, and whether to wake the coordinator.

    questions holds one dict per waiting row, with key (for the wake record), row (the row's key in the handler),
    holds (it holds up work), told (handler.row_told) and since (when it began to wait). Stalled rows are due work of
    their own (due_stalled.py), so no wake here is for them. here says whether the user is at the desk, came_back is
    when they last came back, period is every_hours in seconds, and busy says the coordinator chat is not idle, so no
    wake comes. A sweep left due while busy is not woken yet, so the first idle check under the cap, while the user is
    here, wakes the chat for it."""
    current = {question["key"] for question in questions}
    woken = kept_woken(state, now, came_back, current)
    wakes = [at for at in state.get("wakes", []) if is_time(at) and now - at < KEEP_SECONDS] \
        if isinstance(state.get("wakes"), list) else []
    last_sweep = state["last_sweep"] if is_time(state.get("last_sweep")) else 0
    mark = open_mark(state, now, period)
    lost = lost_mark(state, mark)
    kept = {"wakes": wakes, "woken": woken, "last_sweep": last_sweep, **({"due": mark} if mark else {}),
            **({"lost": lost} if lost else {}),
            **{key: state[key] for key in ("items", "health") if key in state}}
    capped = len([at for at in wakes if now - at < DAY_SECONDS]) >= handler.PERIODIC_WAKES_A_DAY
    left = mark is not None and mark.get("woken") is False  # left while busy, so no prompt went out for it yet
    if left and here and not busy and not capped:  # wakes once idle
        return dict(kept, due=dict(mark, woken=True), wakes=wakes + [now]), True
    if (mark and not (left and not here)) or (capped and not busy):  # one that waits for the user holds back nothing
        return kept, False

    def eligible(key):
        return key not in woken or now - woken[key]["at"] >= backoff_seconds(woken[key], period)

    ask_time = here and now - max(last_sweep, came_back) >= period
    urgent = [question for question in questions if question["holds"] and not question["told"]
              and now - question["since"] >= URGENT_SECONDS and question["key"] not in woken]
    asked = [question for question in questions
             if ask_time and now - question["since"] >= period and eligible(question["key"])]
    keys = list(dict.fromkeys(question["key"] for question in ([] if busy else urgent) + asked))
    if not keys:
        return kept, False
    woken_now = {key: {"at": now, "count": woken.get(key, {"count": 0})["count"] + 1} for key in keys}
    sweep = {"due": {"at": now, "rows": [question["row"] for question in asked], "woken": not busy},
             "last_sweep": now} if here and asked else {}
    if busy:
        return dict(kept, woken=dict(woken, **woken_now), **sweep), False
    return dict(kept, woken=dict(woken, **woken_now), wakes=wakes + [now], **sweep), True


def failed_again(entry, since):
    """A failure entry {fails, since} once one more run failed. since is when the first failure in the row began."""
    entry = entry if isinstance(entry, dict) else {}
    fails = entry["fails"] if isinstance(entry.get("fails"), int) else 0
    return {"fails": fails + 1, "since": entry["since"] if is_time(entry.get("since")) else since}


def started_health(health, now):
    """The health once a check starts at now. The last check counts as failed when it started and never ended, as
    when it ran out of time, and as working when it ended."""
    health = health if isinstance(health, dict) else {}
    last_start, last_end = health.get("started"), health.get("ended")
    kept = {key: health[key] for key in ("kinds", "raised", "ended") if key in health}
    if not is_time(last_start):
        return dict(kept, started=now)
    if is_time(last_end) and last_end >= last_start:
        return dict(kept, started=now)
    return dict(kept, started=now, check=failed_again(health.get("check"), last_start))


def looked_health(health, looked, now):
    """The health once look ran: a kind whose look failed counts one more failure, and a kind that worked drops out."""
    kinds = health.get("kinds") if isinstance(health.get("kinds"), dict) else {}
    return dict(health, kinds={entry.kind.name: failed_again(kinds.get(entry.kind.name), now)
                               for entry in looked if entry.found is None})


def read_failure(read):
    """The read's own failure entry from its store, or None while it works."""
    read = read if isinstance(read, dict) else {}
    fails = read.get("fails")
    return {"fails": fails, "since": read.get("failing_since")} \
        if isinstance(fails, int) and fails > 0 and is_time(read.get("failing_since")) else None


def failing(health, read, now):
    """{alarm name: failure entry} for each part that failed at least FAILING_TIMES in a row over FAILING_HOURS: the
    whole check (check), the read of the user's messages (orders) and each kind of due work (due-<kind>)."""
    kinds = health.get("kinds") if isinstance(health.get("kinds"), dict) else {}
    entries = {"check": health.get("check"), "orders": read_failure(read),
               **{f"due-{name}": entry for name, entry in kinds.items()}}
    return {name: entry for name, entry in entries.items()
            if isinstance(entry, dict) and isinstance(entry.get("fails"), int) and is_time(entry.get("since"))
            and entry["fails"] >= FAILING_TIMES and now - entry["since"] >= FAILING_HOURS * 3600}


# reading the board, the away state and the flags

def read_dict(path):
    found = board.read(path)
    return found if isinstance(found, dict) else {}


def current_flags():
    return resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]


def is_coordinator(session, flags):
    record = sessions.record(session) or {}
    return mail.runs(flags, handler.UPKEEP) and sessions.same_name(record.get("title"), mail.coordinator_name(flags))


def period_seconds(flags):
    low, high = EVERY_HOURS_RANGE
    hours = mail.number(flags, f"{handler.PERIODIC}.every_hours", EVERY_HOURS) or EVERY_HOURS
    return min(max(hours, low), high) * 3600


def presence(flags):
    """Whether the user is here, and when they last came back (0 if never), as away_guard sees it. With away_guard off
    the user never counts as here, so the sweep for old questions does not run."""
    if not mail.runs(flags, "away_guard"):
        return False, 0
    away = loaded("hub_coordinator_check_away", os.path.join(files.PARTS_DIR, "away_guard", "away.py"))
    options = away.Options.from_values(lambda flag_id: mail.value(flags, flag_id))
    came_back = read_dict(files.state_path(away.RETURN)).get("at")
    return away.current(options) is None, came_back if is_time(came_back) else 0


def questions_now(at):
    """The rows that wait on the user, as decide reads them. Whether a row counts as told is the coordinator's own
    rule (handler.row_told), so a row that holds up work wakes the coordinator until a dialog asked it."""
    last = read_dict(files.state_path(handler.NEEDS_YOU_STATE))
    rows, held = handler.waiting_rows(at)

    def question(row):
        holds = (row[0], row[1]["text"]) in held
        key = handler.row_key(*row)
        return {"key": json.dumps(["ask", *key]), "row": key, "holds": holds,
                "told": handler.row_told(last, key, holds),
                "since": needs_you.waiting_since(row[1], at)}
    return [question(row) for row in rows]


def log_error(step, error):
    files.append_text(files.state_path("errors.log"), f"{resolve.now()} due work {step}: {error!r}\n")


def alarm_id(item_key):
    return f"{ALARM_PREFIX}{item_key}"


def chat_of(session):
    return {"name": (sessions.record(session) or {}).get("title") or session, "session": session}


def late_text(item, chat):
    """The alarm's line, with the kind's plain name and what its result lacks, each from the kind's own text. A kind
    with late_to gives the result itself, naming each row with no result and the count of each result."""
    kind = due_work.kind_named(item["kind"])
    result = item.get("result") or due_work.text_at(kind.result, name=item["name"])
    return handler.part_text("due_alarm.md", kind=due_work.text_at(kind.title), chat=chat["name"],
                             since=clock.hour_minute(item["late_at"]), result=result)


def raise_late(late, coordinator):
    """One alarm for each due item that became late, with Try again and Skip."""
    for item in late:
        try:
            chat = chat_of(coordinator if item["chat"] == due_work.COORDINATOR else item["chat"])
            alarms.raise_alarm(alarm_id(item["id"]), ALARM_SOURCE, "late", ALARM_LEVEL, late_text(item, chat),
                               chat=chat, actions=("retry", "skip"), subject=item["id"])
        except (alarms.Refused, TimeoutError, OSError, KeyError, ValueError) as error:
            log_error("alarm", error)


def clear_alarms(item_keys):
    for item_key in item_keys:
        try:
            alarms.clear_alarm(alarm_id(item_key))
        except (TimeoutError, OSError) as error:
            log_error("alarm", error)


RESTART_SCRIPT = os.path.join(files.PARTS_DIR, "restart", "restart.py")


def verb_to_start(starts, last):
    """The one verb this check starts for its entries, "reload" or "run", or None for none. With both, the one the
    last run did not use goes first, so neither waits for ever. last is the verb of the last run, or None."""
    verbs = {entry.get("verb") for entry in starts} & {"reload", "run"}
    if len(verbs) < 2:
        return next(iter(verbs), None)
    return "run" if last == "reload" else "reload"


def start_runs(starts, session):
    """Start one restart run for the start entries, as its own process, while no restart or reload holds the lock (a
    run that waits for its calling chat has let it go, and does not count): a
    restart.py reload, or a restart.py run --due that the calling chat stays out of, unless a run entry is for the
    calling chat itself, which the run then stops last. With entries of both verbs, they take turns from check to
    check. A name that two live chats share by now is left out, since --only matches names."""
    if verb_to_start(starts, None) is None:
        return
    restart = loaded("hub_coordinator_check_restart", RESTART_SCRIPT)
    if restart.lock_holder():  # not a run that waits for its calling chat, which lets a second run in
        return
    verb = verb_to_start(starts, restart.running_verb())
    wanted = [entry["name"] for entry in starts if entry.get("verb") == verb]
    rows = sessions.listing(max_age=0)
    if rows is None:
        listing_failed = RuntimeError("the chat listing (claude agents --json) failed")
        due_work.log_failure(due_work.kind_named("restart"), listing_failed)  # counts under restart
        return
    live = [row for row in sessions.one_row_per_chat(rows) if isinstance(row, dict) and row.get("pid")]
    own = [name for name in wanted if len([row for row in live if sessions.same_name(row.get("name"), name)]) < 2]
    if own:  # one argument with =, so a name that starts with - can not read as an option; no shell, so O'NEIL is whole
        only = f"--only={','.join(own)}"
        own_run = any(entry.get("verb") == "run" and entry.get("session") == session and entry["name"] in own
                      for entry in starts)
        words = ["reload", only, "--caller", session] if verb == "reload" else \
            ["run", "--due", only, "--caller", session, *([] if own_run else ["--leave-caller"])]
        subprocess.Popen([sys.executable, "-I", RESTART_SCRIPT, *words], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def start_orders_read():
    """Start `orders read` as its own process, which the check does not wait for. While a read runs, a new one ends at
    once, and the next check starts the read again."""
    try:
        subprocess.Popen([sys.executable, "-I", ORDERS_SCRIPT, "read"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as error:
        log_error("orders read", error)


def start_notes_run():
    """Start `notes run` as its own process, so the copies in the notes folder catch up with edits made outside a
    tool call, and a copy the user deleted comes back. The check does not wait for it."""
    try:
        notes_folder.start_run()
    except OSError as error:
        log_error("notes run", error)


def orders_read_state(flags):
    """The read's own state from its store while coordinator.lost_orders is on, else None. Before the first read it
    is {}."""
    if not mail.runs(flags, board.ORDERS_FLAG):
        return None
    read = read_dict(files.state_path(board.ORDERS_STORE)).get("read")
    return read if isinstance(read, dict) else {}


def health_marked(change):
    """Apply change(health) -> health to the check's health under the lock, and return the new health."""
    path = files.state_path(handler.PERIODIC_STATE)
    with files.locked(handler.PERIODIC_LOCK):
        state = read_dict(path)
        health = change(state.get("health") if isinstance(state.get("health"), dict) else {})
        board.write(path, dict(state, health=health))
    return health


def failing_text(name, entry):
    """The failure alarm's line, with the part's plain name and when its failures began."""
    if name.startswith("due-"):
        kind = due_work.kind_named(name[len("due-"):])
        what = handler.part_text("failing_kind.md", kind=due_work.text_at(kind.title) if kind else name[len("due-"):])
    else:
        what = handler.part_text(f"failing_{name}.md")
    return handler.part_text("failing_alarm.md", what=what, since=zoned_time(entry["since"]).strftime("%a %H:%M"))


def raise_failing(found):
    """One alarm for each part in found, with no buttons, since only a fix of the part ends it."""
    for name, entry in found.items():
        try:
            alarms.raise_alarm(FAILING_PREFIX + name, alarms.COORDINATOR_SOURCE, "failing", "error",
                               failing_text(name, entry))
        except (alarms.Refused, TimeoutError, OSError, KeyError, ValueError) as error:
            log_error("alarm", error)


def ended_check(health, read, at, raised):
    """Save the end mark, with the parts that still fail, and end the failure alarm of each raised part that works
    again. The read ends its own alarm too, once it works."""
    still = failing(health, read, at)
    health_marked(lambda last: dict(last, ended=at, raised=sorted(still)))
    for name in sorted(set(raised) - set(still)):
        try:
            alarms.clear_alarm(FAILING_PREFIX + name)
        except (TimeoutError, OSError) as error:
            log_error("alarm", error)


def waits_while_typed(item, session):
    """The item, holding wait when it is a start item for the coordinator chat itself."""
    if item.get("route") != due_work.START or item.get("chat") != session:
        return item
    return dict(item, values={**item.get("values", {}), "wait": True})


def typed_waits(looked, session):
    """look's list, with the coordinator's own start items holding wait while the user types in its box."""
    return [dataclasses.replace(each, found={key: waits_while_typed(item, session) for key, item in each.found.items()})
            if each.found is not None else each for each in looked]


def check(session, busy=False, typed=False):
    flags = current_flags()
    if not is_coordinator(session, flags):
        return NOT_COORDINATOR
    at = board.now()
    health = health_marked(lambda last: started_health(last, at))
    read = orders_read_state(flags)
    raised = failing(health, read, at)
    raise_failing(raised)  # before any due work, so a check that runs out of time each time still says so
    if read is not None:
        start_orders_read()
    if mail.runs(flags, notes_folder.PART):
        start_notes_run()
    sweeps = mail.runs(flags, handler.PERIODIC)
    here, came_back = presence(flags)
    questions = questions_now(at) if sweeps else []
    path = files.state_path(handler.PERIODIC_STATE)
    found = due_work.look(flags, read_dict(path), at)
    looked = typed_waits(found, session) if typed else found
    with files.locked(handler.PERIODIC_LOCK):
        saved = read_dict(path)
        saved = dict(saved, health=looked_health(saved.get("health") if isinstance(saved.get("health"), dict)
                                                 else health, found, at))
        state, woke = decide(saved, at, here, came_back, questions, period_seconds(flags), busy) \
            if sweeps else (saved, False)
        decided = due_work.decide(looked, state, at, busy, session, woke=woke,
                                  most_wakes=handler.PERIODIC_WAKES_A_DAY, handed_at=time.time())
        for chat, text in decided.lines:  # before the save, so a lost save repeats a line and never drops it
            chat_notices.leave(chat, text)
        board.write(path, decided.state)
    raise_late(decided.alarms, session)
    clear_alarms(decided.cleared)
    start_runs(decided.starts, session)
    ended_check(decided.state.get("health") or {}, read, at, set(health.get("raised") or []) | set(raised))
    return {"coordinator": True, "prompt": wake_prompt(woke or decided.swept) if woke or decided.wake else None,
            "sends": [dict(send, text=newest.with_current_step(send["text"])) for send in decided.sends]}


def wake_prompt(swept):
    """The sweep's prompt when the wake is for a sweep, and the upkeep prompt when it is for a line of due work."""
    return handler.part_text("periodic_sweep.md" if swept else "upkeep_wake.md")


def changed_items(change):
    """Apply change(state) -> (state, reason) under the lock. Saves only when the change counts."""
    path = files.state_path(handler.PERIODIC_STATE)
    with files.locked(handler.PERIODIC_LOCK):
        state, reason = change(read_dict(path))
        if reason is None:
            board.write(path, state)
    return reason


def sent_step(argv):
    parser = argparse.ArgumentParser(prog="check sent")
    parser.add_argument("item")
    parser.add_argument("attempt", type=int)
    parser.add_argument("outcome", choices=(due_work.DELIVERED, "refused"))
    args = parser.parse_args(argv)
    reason = changed_items(lambda state: due_work.sent(state, args.item, args.attempt, args.outcome))
    if reason:
        print(f"hub's check did not save the report on {args.item} ({reason}).", file=sys.stderr)
    return 0


def decide_step(argv):
    parser = argparse.ArgumentParser(prog="check decide")
    parser.add_argument("item")
    parser.add_argument("choice", choices=(due_work.RUN, due_work.SKIP))
    args = parser.parse_args(argv)
    reason = changed_items(lambda state: due_work.pressed(state, args.item, args.choice, board.now()))
    clear_alarms([args.item])
    if reason:
        print(f"hub's check did not save the press on {args.item} ({reason}).", file=sys.stderr)
    return 0


def main(argv):
    verbs = {"sent": sent_step, "decide": decide_step}
    if argv[:1] and argv[0] in verbs:
        return verbs[argv[0]](argv[1:])
    parser = argparse.ArgumentParser(prog="check")
    parser.add_argument("--session", required=True)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--busy", action="store_true")
    parser.add_argument("--typed", action="store_true")
    args = parser.parse_args(argv)
    found = check(args.session, args.busy, args.typed)
    if args.json:
        print(json.dumps(found))
    elif found["prompt"]:
        print(found["prompt"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

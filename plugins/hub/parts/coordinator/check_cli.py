"""The periodic check in the coordinator chat, run as `check --session <its chat> --json`.

hub's mod runs it every five minutes while the coordinator chat is idle, and it uses no model. It prints
{"coordinator": bool, "prompt": str or null}, and the mod submits the prompt in that chat. In a chat that is not the
coordinator, or with the switch off, coordinator is false and the mod stops asking.

It wakes the chat only for something new. While the user is here, that is a stalled task or a question that has
waited every_hours, at most once per every_hours. That clock runs from the last sweep only, so a return does not
push it back, and a sweep that fell due while the user was away comes at the first check after the return. A
question the return already asked waits every_hours from that return. At any time, it is also a new question that
holds up work, which no line has shown yet, once it is three minutes old. The wait lets the asking chat's own message
come first.

A row that woke the chat comes back after every_hours, then after twice and four times as long. When the user comes
back, that starts over. A wake while the user is here leaves a mark, and the next coordinator prompt takes it
(handler.task_sweep). While a mark is open no other wake comes, and a mark older than the period counts as lost. The
check wakes the chat at most ten times a day. With away_guard off, hub can not tell whether the user is here, so only
the wake for a new question that holds up work runs.

The state is in coordinator_periodic.json, under coordinator_periodic.lock. decide holds the rules and is pure.
"""
import argparse
import importlib.util
import json
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import board, files, mail, needs_you, resolve, sessions  # noqa: E402

EVERY_HOURS = 4  # the default of task_sweep.periodic.every_hours
EVERY_HOURS_RANGE = (1, 24)
URGENT_SECONDS = 180  # how long a new question that holds up work waits, so its chat's own message comes first
KEEP_SECONDS = 7 * 86400  # how long a wake is remembered
DAY_SECONDS = 86400
NOT_COORDINATOR = {"coordinator": False, "prompt": None}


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


def decide(state, now, here, came_back, questions, stale, period):
    """The new state, and whether to wake the coordinator.

    questions holds one dict per waiting row, with key (for the wake record), row (the row's key in the handler),
    holds (it holds up work), told (handler.row_told) and since (when it began to wait). stale holds the keys of the
    stalled tasks. here says whether the user is at the desk, came_back is when they last came back, and period is
    every_hours in seconds."""
    current = {question["key"] for question in questions} | set(stale)
    woken = kept_woken(state, now, came_back, current)
    wakes = [at for at in state.get("wakes", []) if is_time(at) and now - at < KEEP_SECONDS] \
        if isinstance(state.get("wakes"), list) else []
    last_sweep = state["last_sweep"] if is_time(state.get("last_sweep")) else 0
    mark = open_mark(state, now, period)
    kept = {"wakes": wakes, "woken": woken, "last_sweep": last_sweep, **({"due": mark} if mark else {})}
    if mark or len([at for at in wakes if now - at < DAY_SECONDS]) >= handler.PERIODIC_WAKES_A_DAY:
        return kept, False

    def eligible(key):
        return key not in woken or now - woken[key]["at"] >= backoff_seconds(woken[key], period)

    sweep_time = here and now - last_sweep >= period
    ask_time = here and now - max(last_sweep, came_back) >= period
    urgent = [question for question in questions if question["holds"] and not question["told"]
              and now - question["since"] >= URGENT_SECONDS and question["key"] not in woken]
    asked = [question for question in questions
             if ask_time and now - question["since"] >= period and eligible(question["key"])]
    stalled = [key for key in stale if sweep_time and eligible(key)]
    keys = list(dict.fromkeys([question["key"] for question in urgent + asked] + stalled))
    if not keys:
        return kept, False
    woken_now = {key: {"at": now, "count": woken.get(key, {"count": 0})["count"] + 1} for key in keys}
    sweep = {"due": {"at": now, "rows": [question["row"] for question in asked], "stale": bool(stalled)},
             "last_sweep": now} if here and (asked or stalled) else {}
    return dict(kept, woken=dict(woken, **woken_now), wakes=wakes + [now], **sweep), True


# reading the board, the away state and the flags

def read_dict(path):
    found = board.read(path)
    return found if isinstance(found, dict) else {}


def current_flags():
    return resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]


def is_coordinator(session, flags):
    record = sessions.record(session) or {}
    return mail.runs(flags, handler.PERIODIC) and sessions.same_name(record.get("title"), mail.coordinator_name(flags))


def period_seconds(flags):
    low, high = EVERY_HOURS_RANGE
    hours = mail.number(flags, f"{handler.PERIODIC}.every_hours", EVERY_HOURS) or EVERY_HOURS
    return min(max(hours, low), high) * 3600


def presence(flags):
    """Whether the user is here, and when they last came back (0 if never), as away_guard sees it. With away_guard off
    the user never counts as here, so the sweeps for old questions and stalled tasks do not run."""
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


def stale_now(at, flags):
    return [json.dumps(["stale", session, task])
            for _, session, task, _ in handler.due_tasks(at, handler.sweep_hours(flags))]


def check(session):
    flags = current_flags()
    if not is_coordinator(session, flags):
        return NOT_COORDINATOR
    at = board.now()
    here, came_back = presence(flags)
    path = files.state_path(handler.PERIODIC_STATE)
    with files.locked(handler.PERIODIC_LOCK):
        state, wake = decide(read_dict(path), at, here, came_back, questions_now(at), stale_now(at, flags),
                             period_seconds(flags))
        board.write(path, state)
    return {"coordinator": True, "prompt": handler.part_text("periodic_sweep.md") if wake else None}


def main(argv):
    parser = argparse.ArgumentParser(prog="check")
    parser.add_argument("--session", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    found = check(args.session)
    if args.json:
        print(json.dumps(found))
    elif found["prompt"]:
        print(found["prompt"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

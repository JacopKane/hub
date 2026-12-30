"""Due work is the jobs hub owes a chat. A script finds them, and the periodic check hands them out without a model.

Each kind of due work is one row in KINDS. It names the switch that turns it on, a module with found(now) and
done(record, now), a route, a text, late_hours, again_hours, a title, a result, late_to and keeps_ended. found
returns the items due now, each a dict with key, chat (a session id, or COORDINATOR), since, values, an optional route
of its own, an optional name for its alarm (the key when it has none), an optional late_hours of its own, an optional
text_file to fill in place of the kind's text, an optional result for its alarm and, for a kind with keeps_ended, an
optional keep_until. done says whether the job an item asked for was done.

A kind with late_to COORDINATOR hands an item that is not done late_hours after it went out to the coordinator first,
as a line with due_late.md, and its alarm comes late_hours after that. The item's own late_hours, when it has one,
takes the kind's place at both steps. Its module also has late(record, now), which gives the chat's name, its
session, what the result lacks and whether the chat has closed. It may also give alarm_result, a shorter form of
what the result lacks for the alarm, since an alarm keeps only its first alarms.TEXT_CELLS cells. An item whose chat has closed goes to the coordinator
at once, and found marks a new one with closed. That line is the kind's closed_text, due_late.md unless the kind names
its own, which is filled with the record's values, the chat's name and its quoted session.

The check calls look before its lock, since found and done may read other files, and decide under it. decide is
pure. It takes what look found and the saved state, and returns the new state and what to hand out.

Every kind's job must be safe to do twice. A save that fails after a hand-out hands the item out again, and a line
for a chat is written just before the save, so a lost save repeats it and never drops it.
"""
import dataclasses
import hashlib
import importlib.util
import os
import shlex

from . import alarms, clock, files, mail, resolve

PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COORDINATOR = "coordinator"  # the chat an item names when it is for the coordinator chat, whichever session that is
DAY_SECONDS = 86400

MESSAGE = "message"  # the mod sends the text to the chat and reports it with `check sent`
NEXT_TURN = "next_turn"  # the text waits for the chat's next prompt
MARK = "mark"  # nothing is sent, since the item is a mark the next coordinator prompt takes (the task sweep)
START = "start"  # nothing is sent: the check starts a run for the item (a reload), and not while it holds wait
ROUTES = (MESSAGE, NEXT_TURN, MARK, START)

SENDING, REFUSED, OUT, LATE, AGAIN, DONE, SKIPPED = "sending", "refused", "out", "late", "again", "done", "skipped"
OPEN = (SENDING, REFUSED, OUT, LATE, AGAIN)
ENDED = (DONE, SKIPPED)
STATES = OPEN + ENDED
DELIVERED = "delivered"
RUN, SKIP = "run", "skip"
STATE = "coordinator_periodic.json"  # the periodic check's state, where the items are kept (handler.PERIODIC_STATE)


@dataclasses.dataclass(frozen=True)
class Kind:
    """One kind of due work. functions, text, title and result are paths under the plugin. An item not done
    late_hours, or the item's own, after it went out raises one alarm, and a done or skipped item that found still
    returns goes out again after again_hours. title is the kind's plain name and result what its alarm says is
    missing, filled with the item's name. late_to is COORDINATOR when a late item goes to the coordinator before it
    raises an alarm, and closed_text the line it gets once the item's chat has closed.
    keeps_ended keeps an ended record that found no longer returns until again_hours after it ended and until the
    item's keep_until, so the kind's found can still read it.
    follows makes an open record take its item's route, text, values, result and late_hours at each check. It keeps
    its first out_at, so one record keeps one alarm while its item moves between routes. A done record of such a kind
    goes out at once when its item comes back.
    A kind's module may have again(record, now), which says when an open ask in the next turn goes out again. It is
    asked only for a kind with follows, and only while the record's item is still found."""
    name: str
    part: str
    functions: str
    route: str
    text: str
    late_hours: float
    again_hours: float
    title: str
    result: str = "parts/coordinator/text/due_no_result.md"
    late_to: str = ""
    keeps_ended: bool = False
    follows: bool = False
    closed_text: str = "parts/coordinator/text/due_late.md"  # LATE_TEXT


@dataclasses.dataclass(frozen=True)
class Looked:
    """What look found for one kind. found holds its items by id, or None when found failed, so its records stay as
    they are. done holds the ids of its open records that done says are done. lates holds, for a kind with late_to,
    each other open record's late line, result and whether its chat has closed. again holds the ids of its open asks
    in the next turn that its module's again says go out again."""
    kind: Kind
    found: dict
    done: frozenset
    lates: dict = dataclasses.field(default_factory=dict)
    again: frozenset = frozenset()


@dataclasses.dataclass(frozen=True)
class Decided:
    """What decide returns. sends are messages for the mod, lines are (session, text) for chat notices, wake says
    whether to wake the coordinator and swept whether a sweep mark went out, alarms are the items that became late
    and cleared the ids whose alarm ends. starts are the runs the check starts, each {id, attempt, session, verb,
    name}."""
    state: dict
    sends: list
    lines: list
    wake: bool
    swept: bool
    alarms: list
    cleared: list
    starts: list = dataclasses.field(default_factory=list)


SWEEP_AGAIN_HOURS = 24  # the longest period (check_cli.EVERY_HOURS_RANGE), so a skipped mark stays ended until lost
LATE_TEXT = "parts/coordinator/text/due_late.md"  # the line a late item of a kind with late_to gives the coordinator

KINDS = [
    Kind("sweep", "coordinator.task_sweep.periodic", "parts/coordinator/due_sweep.py", MARK,
         "parts/coordinator/text/periodic_sweep.md", 2, SWEEP_AGAIN_HOURS, "parts/coordinator/text/due_sweep_title.md",
         "parts/coordinator/text/due_sweep_result.md"),
    Kind("stalled", "coordinator.task_sweep", "parts/coordinator/due_stalled.py", MESSAGE,
         "parts/coordinator/text/due_stalled.md", 2, 24, "parts/coordinator/text/due_stalled_title.md",
         late_to=COORDINATOR, keeps_ended=True),
    Kind("orders", "coordinator.lost_orders", "parts/coordinator/due_orders.py", MESSAGE,
         "parts/coordinator/text/due_orders.md", 24, 24, "parts/coordinator/text/due_orders_title.md",
         "parts/coordinator/text/due_orders_result.md"),
    Kind("restart", "restart.after_update", "parts/restart/due_restart.py", START,
         "parts/restart/text/restart_by_hand.md", 24, 24, "parts/restart/text/due_restart_title.md",
         "parts/restart/text/due_restart_result.md", follows=True),
    Kind("drive", "drive_wait", "parts/drive_wait/due_drive.py", MESSAGE, "parts/drive_wait/text/drive_back.md", 24,
         24, "parts/drive_wait/text/due_drive_title.md", late_to=COORDINATOR,
         closed_text="parts/drive_wait/text/drive_back_closed.md"),
]
FOLLOWED = ("result", "late_hours", "text_file")  # what an item may have of its own, which a record follows


def item_id(kind_name, key):
    """A short id for an item, safe as an alarm subject."""
    return hashlib.sha1(f"{kind_name}\0{key}".encode()).hexdigest()[:12]


def kind_named(name):
    """The kind with this name, or None."""
    return next((kind for kind in KINDS if kind.name == name), None)


def text_at(path, **values):
    """The text in a file under the plugin, on one line, with the step command and the values filled in."""
    with open(os.path.join(PLUGIN, path), encoding="utf-8") as handle:
        return files.fill_step(handle.read().strip()).format(**values)


def is_time(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_record(record):
    return isinstance(record, dict) and record.get("state") in STATES and isinstance(record.get("kind"), str) \
        and isinstance(record.get("attempt"), int) and is_time(record.get("out_at"))


def records_in(state):
    items = state.get("items") if isinstance(state, dict) else None
    return {key: dict(record) for key, record in items.items() if is_record(record)} if isinstance(items, dict) else {}


# looking: the impure edge, run before the lock

def loaded(kind):
    spec = importlib.util.spec_from_file_location(f"hub_due_work_{kind.name}", os.path.join(PLUGIN, kind.functions))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def late_line(kind, late, now):
    """The coordinator's line for a late item, with the session quoted for the shell, since a title such as O'NEIL
    breaks a quoted name and a name may belong to two chats."""
    return text_at(LATE_TEXT, kind=text_at(kind.title), chat=late["chat"], since=clock.hour_minute(now),
                   result=late["result"], session_in_shell=shlex.quote(late["session"]))


def closed_line(kind, record, late):
    """The coordinator's line for an item whose chat has closed, in the kind's own closed_text."""
    return text_at(kind.closed_text, **dict(record.get("values", {}), chat=late["chat"],
                                            session_in_shell=shlex.quote(late["session"])))


def late_of(kind, functions, record, now):
    """{text, result, closed} for an open record of a kind with late_to. A closed chat's record gets the kind's
    closed_text, and every other one the late line."""
    late = functions.late(record, now)
    own_text = late["closed"] and kind.closed_text != LATE_TEXT
    text = closed_line(kind, record, late) if own_text else late_line(kind, late, now)
    return {"text": text, "result": late["result"], "alarm_result": late.get("alarm_result", late["result"]),
            "closed": bool(late["closed"])}


def rendered(kind, functions, item, now):
    """The item with its text filled in, so a record keeps the text for a resend. A new item whose chat has closed
    gets its late line for the coordinator instead. A bad item raises."""
    if not (isinstance(item, dict) and isinstance(item.get("key"), str) and isinstance(item.get("chat"), str)
            and is_time(item.get("since")) and isinstance(item.get("values", {}), dict)
            and all(isinstance(item.get(key, ""), str) for key in ("name", "text_file", "result"))
            and ("late_hours" not in item or (is_time(item["late_hours"]) and item["late_hours"] > 0))
            and item.get("route", kind.route) in ROUTES):
        raise ValueError(f"an item of {kind.name} has the wrong shape")
    if kind.late_to and item.get("closed"):
        late = late_of(kind, functions, item, now)
        return dict(item, text=late["text"], result=late["result"])
    return dict(item, text=text_at(item.get("text_file", kind.text), **item.get("values", {})))


def looked_kind(kind, records, now):
    functions = loaded(kind)
    found = {item_id(kind.name, item["key"]): item
             for item in [rendered(kind, functions, each, now) for each in functions.found(now)]}
    open_records = {key: record for key, record in records.items()
                    if record["kind"] == kind.name and record["state"] in OPEN}
    done = frozenset(key for key, record in open_records.items() if functions.done(record, now))
    lates = {key: late_of(kind, functions, record, now) for key, record in open_records.items()
             if kind.late_to and key not in done}
    asks = getattr(functions, "again", None)
    again = frozenset(key for key, record in open_records.items()
                      if asks and key not in done and record["state"] == OUT and record["route"] == NEXT_TURN
                      and asks(record, now))
    return Looked(kind, found, done, lates, again)


def log_failure(kind, error):
    files.append_text(files.state_path("errors.log"), f"{resolve.now()} due work {kind.name}: {error!r}\n")


def look(flags, state, now):
    """What each running kind finds now. A kind whose found or done raises logs one line and is skipped."""
    records = records_in(state)

    def safely(kind):
        try:
            return looked_kind(kind, records, now)
        except Exception as error:  # a kind's own code must not stop the check or the other kinds
            log_failure(kind, error)
            return Looked(kind, None, frozenset())
    return [safely(kind) for kind in KINDS if mail.runs(flags, kind.part)]


# deciding: the pure core, run under the lock

def new_record(kind, item, now):
    closed = {"late_to": kind.late_to, "result": item.get("result", "")} if kind.late_to and item.get("closed") else {}
    kept = {"keep_until": item["keep_until"]} if "keep_until" in item else {}
    own = {key: item[key] for key in FOLLOWED if key in item}
    return {"kind": kind.name, "key": item["key"], "name": item.get("name", item["key"]), "chat": item["chat"],
            "route": item.get("route", kind.route), "text": item["text"], "values": item.get("values", {}),
            "since": item["since"], "state": OUT, "attempt": 0, "out_at": now, **closed, **kept, **own}


def start_entry(record, item_key, attempt):
    """The run the check starts for a start record, or None while the record's values hold wait."""
    if record.get("values", {}).get("wait"):
        return None
    return {"id": item_key, "attempt": attempt, "session": record["chat"],
            "verb": record.get("values", {}).get("verb", "reload"), "name": record.get("name", record["key"])}


def hand_out(record, item_key, coordinator, now, fresh, keep_out_at=False, handed_at=None):
    """Returns (record, sends, lines, due mark or None, wants a wake, start entry or None) for the record once handed
    out. A fresh mark is the coordinator's own due sweep, so handing it out only starts its clock, at the out_at that
    chain_start gave it. A start record sends nothing and stays OUT, and gives a start entry unless its values hold
    wait, also when it is the coordinator's. A record that went late to the coordinator is a line for the coordinator,
    whichever chat it names. A record for the coordinator is a line too, which wakes it unless it is an ask in its next
    turn.
    handed_at is the real time of this hand-out, which a kind's again compares with its chats' own times."""
    attempt = record["attempt"] + 1
    out_at = record["out_at"] if keep_out_at else now
    handed = dict(record, attempt=attempt, out_at=out_at, state=OUT, handed_at=now if handed_at is None else handed_at)
    if record["route"] == MARK:
        values = record.get("values", {})
        due = None if fresh else {"at": now, "rows": values.get("rows", [])}
        return handed, [], [], due, due is not None, None
    if record["route"] == START and record.get("late_to") != COORDINATOR:  # the coordinator's own too
        return handed, [], [], None, False, start_entry(record, item_key, attempt)
    if record["chat"] in (COORDINATOR, coordinator) or record.get("late_to") == COORDINATOR:
        # An ask in the coordinator's next turn waits for that turn, so only a message or a late line wakes it
        asked = record["route"] == NEXT_TURN and record.get("late_to") != COORDINATOR
        return handed, [], [(coordinator, record["text"])], None, not asked, None
    if record["route"] == MESSAGE:
        send = {"id": item_key, "attempt": attempt, "session": record["chat"], "text": record["text"]}
        return dict(handed, state=SENDING), [send], [], None, False, None
    return handed, [], [(record["chat"], record["text"])], None, False, None


def with_late(record, late):
    """The record with the late line and result look found now, for a hand-out to the coordinator."""
    return dict(record, text=late["text"], result=late["result"]) if late else record


def next_step(kind, item_key, record, item, done, now, late=None, again_ids=frozenset()):
    """What one record does this run, before any hand-out, as (step, record, keep_out_at). step is "keep", "drop" (with
    no record), "clear" for a record whose alarm ends, "late", or "out" for a hand-out. keep_out_at is True for a
    record handed out again, whose clock goes on from its first hand-out. late is look's entry for a kind with late_to: such a
    record goes to the coordinator first, at once when its chat has closed, and is late only after that.
    A sending, refused or out record of a kind with follows takes its found item's fields first. So it is late by the
    item's late_hours, is sent again on the item's route, and goes out again when that route changed. An ask in the
    next turn whose kind's again says yes goes out again."""
    status = record["state"]
    follows = kind.follows and item is not None and status in (SENDING, REFUSED, OUT)
    moved = follows and item.get("route", kind.route) != record["route"]
    record = current(kind, record, item) if follows else record
    if status in OPEN and item_key in done:
        return "clear" if status == LATE else "keep", dict(record, state=DONE, ended_at=now), False
    if status == LATE:
        expired = now - record.get("late_at", now) >= alarms.LIFETIME_HOURS * 3600  # an unpressed alarm is a Skip
        return ("clear", dict(record, state=SKIPPED, ended_at=now), False) if expired else ("keep", record, False)
    pending = status in (SENDING, REFUSED, OUT)
    overdue = now - record["out_at"] >= record.get("late_hours", kind.late_hours) * 3600
    if pending and kind.late_to and late and not record.get("late_to") and (overdue or late["closed"]):
        return "out", dict(with_late(record, late), late_to=kind.late_to), False
    if pending and overdue:
        alarm_result = {"result": late["alarm_result"]} if late else {}
        return "late", dict(record, state=LATE, late_at=now, **alarm_result), False
    if status in ENDED:
        again = now - record.get("ended_at", now) >= kind.again_hours * 3600
        if item is None:
            kept = kind.keeps_ended and (not again or now < record.get("keep_until", 0))
            return ("keep", record, False) if kept else ("drop", None, False)
        # a done start record whose item comes back goes out at once, as when a version lands right after a reload,
        # and so does any done record of a kind with follows
        if again or (status == DONE and (record["route"] == START or kind.follows)):
            return "out", dict(new_record(kind, item, now), attempt=record["attempt"]), False
        return "keep", record, False
    if status == AGAIN:
        if record["route"] == START and item is not None:
            return "out", current(kind, record, item), False
        return "out", with_late(record, late) if record.get("late_to") else record, False
    if status in (SENDING, REFUSED):
        return "out", record, True
    if moved:  # an out record whose item took another route, such as an ask in the next turn that becomes a message
        return "out", record, True
    if record["route"] == START and item is not None and not item.get("values", {}).get("wait"):
        return "out", current(kind, record, item), True  # handed out again at each check, from its first out_at
    if follows and record["route"] == NEXT_TURN and item_key in again_ids:
        return "out", record, True  # the kind says the ask comes again, still from its first out_at
    return "keep", record, False


def current(kind, record, item):
    """The record with its item's route, text and values now, so a hand-out sees today's wait. The item's own
    result, late_hours and text_file replace the record's."""
    kept = {key: value for key, value in record.items() if key not in FOLLOWED}
    return dict(kept, route=item.get("route", kind.route), text=item["text"], values=item.get("values", {}),
                **{key: item[key] for key in FOLLOWED if key in item})


def joined_mark(current, mark, woken):
    """The due mark once a mark goes out again. A mark that is still due, which no prompt took yet, stays, with the
    rows of both. Otherwise the new mark is due. woken says whether a prompt went out for it, so a mark that goes out
    while the chat is busy or the day's wakes are used up wakes it at an idle check."""
    if not (isinstance(current, dict) and is_time(current.get("at"))):
        return dict(mark, woken=woken)
    rows = current.get("rows") if isinstance(current.get("rows"), list) else []
    return dict(current, rows=rows + [row for row in mark["rows"] if row not in rows], woken=woken)


def chain_mark(record):
    """The newest sweep a late sweep's chain reached: its own, or a newer one that went out while it was late."""
    return record.get("chain_at", record["since"])


def moved_on(record, mark):
    """A late mark once its chain reaches a newer mark: it follows that mark and takes on its rows, so a Skip drops
    them and a Try again sends them."""
    values = record.get("values", {})
    rows = values.get("rows", []) if isinstance(values.get("rows"), list) else []
    newer = mark.get("rows") if isinstance(mark.get("rows"), list) else []
    taken_on = rows + [row for row in newer if row not in rows]
    return dict(record, chain_at=mark["at"], values=dict(values, rows=taken_on))


def chained(records, state):
    """Returns (records, ids that read as done, ids whose done look's own check must not decide) once the sweeps the
    state holds are known.

    The sweeps that go out while no prompt takes the one before form a chain with one clock and one alarm. A mark out
    that a newer mark, due or lost, replaced reads as done, so no alarm comes for it, and it keeps replaced_by, the
    newer mark's time, whose record then starts its clock from this one's. A late mark is the chain's alarm. It
    follows each newer mark as chain_at, takes on its rows, and reads as done only once a prompt took the mark it
    follows, so that mark is neither due nor lost. A mark the user pressed Try again on goes out again whatever look
    says of its own sweep. look reads done before the sweep leaves its new mark, so this reads the state the sweep
    just decided."""
    known = {mark["at"]: mark for mark in (state.get("lost"), state.get("due"))
             if isinstance(mark, dict) and is_time(mark.get("at"))}
    newest = max(known, default=None)
    marks = {key: record for key, record in records.items() if record["route"] == MARK}
    replaced = {key: dict(record, replaced_by=newest) for key, record in marks.items()
                if record["state"] == OUT and newest is not None and record["since"] < newest}
    late = {key: moved_on(record, known[newest]) if chain_mark(record) in known and newest > chain_mark(record)
            else record for key, record in marks.items() if record["state"] == LATE}
    taken = frozenset(key for key, record in late.items() if chain_mark(record) not in known)
    following = frozenset(key for key, record in marks.items() if record["state"] in (LATE, AGAIN))
    return dict(records, **replaced, **late), frozenset(replaced) | taken, following


def chain_start(record, records):
    """A new mark with the first out_at of the marks it replaced, so the chain keeps one clock. Another record stays
    as it is."""
    if record["route"] != MARK:
        return record
    return dict(record, out_at=min([record["since"]] + [old["out_at"] for old in records.values()
                                                       if old.get("replaced_by") == record["since"]]))


def followed(record, records):
    """Whether a new mark already has a late mark that follows it, which stands as its chain's one alarm."""
    return record["route"] == MARK and any(old["route"] == MARK and old["state"] == LATE
                                           and chain_mark(old) >= record["since"] for old in records.values())


def decide(kinds_items, state, now, busy, coordinator, woke=False, most_wakes=10, handed_at=None):
    """The new state and what to hand out. kinds_items is look's list, state the periodic check's saved state, busy
    says the coordinator chat is not idle, coordinator is its session, woke says the sweep already woke it this run,
    and most_wakes is the cap on wakes a day. handed_at is the real time, for a check whose clock is a stand-in."""
    state = state if isinstance(state, dict) else {}
    records, chain_done, following = chained(records_in(state), state)
    looked = {entry.kind.name: entry for entry in kinds_items if entry.found is not None}
    steps = {key: ((looked[record["kind"]].kind, next_step(looked[record["kind"]].kind, key, record,
                                                           looked[record["kind"]].found.get(key),
                                                           (looked[record["kind"]].done - following) | chain_done,
                                                           now, looked[record["kind"]].lates.get(key),
                                                           looked[record["kind"]].again))
                   if record["kind"] in looked else (None, ("keep", record, False)))
             for key, record in records.items()}
    new = [(entry.kind, key, chain_start(new_record(entry.kind, item, now), records))
           for entry in looked.values() for key, item in entry.found.items() if key not in records]
    fresh = [(kind, key, record) for kind, key, record in new if not followed(record, records)]
    handed = {key: hand_out(step[1], key, coordinator, now, False, keep_out_at=step[2], handed_at=handed_at)
              for key, (_, step) in steps.items() if step[0] == "out"}
    handed.update({key: hand_out(record, key, coordinator, now, True, keep_out_at=True, handed_at=handed_at)
                   for _, key, record in fresh})
    kept = {key: step[1] for key, (_, step) in steps.items() if step[0] in ("keep", "clear", "late")}
    kept.update({key: result[0] for key, result in handed.items()})
    marks = [result[3] for result in handed.values() if result[3]]
    wakes = [at for at in state.get("wakes", []) if is_time(at)] if isinstance(state.get("wakes"), list) else []
    wants_wake = any(result[4] for result in handed.values())
    wake = wants_wake and not busy and not woke and len([at for at in wakes if now - at < DAY_SECONDS]) < most_wakes
    # a mark that goes out again replaces the lost one, or joins the mark still due. When that is a newer mark, the
    # record that lost the old one then reads as done, and the newer mark keeps its own record. It counts as the last
    # sweep, so the check does not sweep again at once
    kept_state = {key: value for key, value in state.items() if not (marks and key == "lost")}
    due = {"due": joined_mark(state.get("due"), marks[-1], woken=wake or woke), "last_sweep": now} if marks else {}
    new_state = dict(kept_state, items=kept, **due, **({"wakes": wakes + [now]} if wake else {}))
    return Decided(
        state=new_state,
        sends=[send for result in handed.values() for send in result[1]],
        lines=[line for result in handed.values() for line in result[2]],
        wake=wake,
        swept=bool(marks),
        alarms=[{"id": key, "kind": kind.name, "name": step[1].get("name", step[1]["key"]), "chat": step[1]["chat"],
                 "out_at": step[1]["out_at"], "late_at": step[1]["late_at"], "text": step[1]["text"],
                 **({"result": step[1]["result"]} if step[1].get("result") else {})}
                for key, (kind, step) in steps.items() if step[0] == "late"],
        cleared=[key for key, (_, step) in steps.items() if step[0] == "clear"],
        starts=[result[5] for result in handed.values() if result[5]],
    )


def late_gone(item_key):
    """Whether the item behind a due alarm is gone: the periodic check's state holds no late item with this key.
    Reads without the check's lock, and a missing or broken state file counts as not gone."""
    from . import board

    state = board.read(files.state_path(STATE))
    if not isinstance(state, dict):
        return False
    return records_in(state).get(item_key, {}).get("state") != LATE


# the mod's report and the alarm's buttons, pure, run under the lock

def sent(state, item_key, attempt, outcome):
    """Returns (new state, None) once the mod reports a message delivered or refused, or (the state as it was, the
    reason) when the report does not count. Only the latest attempt of a message still being sent counts."""
    records = records_in(state)
    record = records.get(item_key)
    if record is None:
        return state, "no such item"
    if record["attempt"] != attempt:
        return state, "an older attempt"
    if record["state"] != SENDING:
        return state, "not being sent"
    changed = dict(record, state=OUT if outcome == DELIVERED else REFUSED)
    return dict(state, items=dict(records, **{item_key: changed})), None


def pressed(state, item_key, choice, now):
    """Returns (new state, None) once the user presses Try again (run) or Skip (skip) on a late item's alarm, or (the
    state as it was, the reason) when the press does not count. Skip on a mark that is still due drops the rows the
    skipped sweep carried, so no prompt and no idle wake takes them. For a sweep whose chain moved on, that mark is the
    newest one its chain follows, and the rows are those of each mark the chain reached. Other rows of that mark, such
    as rows a Try again joined to it, stay due, as a mark from now that the next check gives a record of its own and
    that no prompt went out for yet."""
    records = records_in(state)
    record = records.get(item_key)
    if record is None or record["state"] != LATE:
        return state, "not late"
    changed = dict(record, state=AGAIN) if choice == RUN else dict(record, state=SKIPPED, ended_at=now)
    due = state.get("due") if isinstance(state.get("due"), dict) else {}
    skipped = choice == SKIP and record.get("route") == MARK and due.get("at") == chain_mark(record)
    own = record.get("values", {}).get("rows", [])
    joined = [row for row in due.get("rows", []) if row not in own] if skipped and isinstance(due.get("rows"), list) \
        else []
    kept = {key: value for key, value in state.items() if not (skipped and key == "due")}
    left = {"due": dict(due, at=now, rows=joined, woken=False)} if joined else {}
    return dict(kept, items=dict(records, **{item_key: changed}), **left), None

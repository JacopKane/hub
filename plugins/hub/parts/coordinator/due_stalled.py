"""Stalled work as a kind of due work. A board row that stood still past its time (handler.sweep_age) goes to its
own chat in one round, with every open row of that chat that can fall due.

found groups the rows by chat and leaves out a chat whose round is still open, so a chat gets one round at a time.
An item's key is its chat and the rows that were due, each with its state, move time and wait, so a round of the same
rows that was done or skipped comes back only after again_hours while they stand still, and at their own time once
they moved. A skipped row stays out of the chat's rounds for again_hours while it stands still, also from a round
that another row starts. The item keeps each due row's state and times from when the round went out, and done
compares the rows with them, never with the time alone. A due row has a result when it moved (it ended, moved to
later, or went from queued to working), got a watched wait (it waits on another open row, or got a new wait outside
the board in the round) or became a question (it is, or waits on, a row that waits on the user). Checked alone is no
result. A row the round carried along before its time needs none, and its time counts from the round, unless the
round holds a row somebody waits for.

A row somebody waits for (waited) comes first in its round and says so. A round where such a row is due goes to the
coordinator WAITED_LATE_HOURS after it went out, and its alarm comes WAITED_LATE_HOURS after that. Every row due in
that round shares that time. Such a round restarts no carried row's clock. So a chat that answers its marked row
each hour still gets its other rows at their own time.

A chat that ended handler.CLEANUP_AFTER ago or more has closed, and hub opens it no more. So its rows go to the
coordinator at once as a late item, which settles them with the chat's session. A chat that is only down for its
restart keeps its round.

Every job here is a look at rows, so a round that goes out twice harms nothing.
"""
import importlib.util
import json
import os

from hub import board, due_work, files, resolve

KIND = "stalled"
STATE = "coordinator_periodic.json"  # handler.PERIODIC_STATE
ROW_CHARS = 60
RESULTS = ("moved", "later", "wait", "question")  # what counts as a result, unlike checked or nothing
COUNTED = (("moved", "moved"), ("later", "moved to later"), ("wait", "in a watched wait"), ("question", "a question"),
           ("checked", "checked"))
CLOSED = "its chat has closed"
WAITED = ", somebody waits for it"
WAITED_LATE_HOURS = 1  # how long a round with a row somebody waits for may stay open, at each later step


def loaded_handler():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handler.py")
    spec = importlib.util.spec_from_file_location("hub_coordinator_due_stalled_handler", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


handler = loaded_handler()


def current_flags():
    return resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]


def stalled_records():
    state = board.read(files.state_path(STATE))
    return [record for record in due_work.records_in(state if isinstance(state, dict) else {}).values()
            if record["kind"] == KIND and isinstance(record.get("values"), dict)]


def carried_rows(records):
    """{session: {row: when its last round carried it along}}, from each chat's newest round. A round with its own
    late_hours held a row somebody waits for, so it restarts no carried row's clock."""
    newest = {}
    plain = [record for record in records if "late_hours" not in record]
    for record in sorted(plain, key=lambda record: record["values"].get("round_at", 0)):
        newest[record["chat"]] = record["values"]
    return {session: {row: values.get("round_at", 0) for row in values.get("carried", [])}
            for session, values in newest.items()}


def closed_chats(found, now):
    """The sessions among found whose chat ended CLEANUP_AFTER ago or more, counted from its offline card. A chat
    with no card ended long ago, and one whose card is not offline runs again."""
    ended = board.chats_ended(set(found))
    cards = board.card_files() if ended else {}

    def ended_at(session):
        card = cards.get(session)
        if card is None:
            return 0
        return card["since"] if card["state"] == "offline" and isinstance(card.get("since"), (int, float)) else now
    return {session for session in ended if now - ended_at(session) >= handler.CLEANUP_AFTER}


def snapshot(task):
    outside = (task.get("after") or {}).get("outside") or {}
    return {"text": task["text"], "state": task["state"], "time": task["time"], "outside": outside.get("since", 0),
            "free": (task.get("waits") or {}).get("since", 0), **({"waited": True} if task.get("waited") else {}),
            **({"put_off": True} if task["state"] == "later" or (task.get("waits") or {}).get("left") else {})}


def row_text(age, task, wait):
    waited = WAITED if task.get("waited") else ""
    return f'"{board.clean(task["text"], ROW_CHARS)}" ({board.since(age)}{wait}{waited})'


def stand_still(saved):
    """A row's saved state, move time, outside wait, the time it got free of the steps it waited on, and its mark
    when somebody waits for it. These stay the same only while the row stands still. An older record without the
    free time reads it as 0. A row that gets the mark after its round was skipped counts as a new row, so it goes
    out again."""
    return [saved["text"], saved["state"], saved["time"], saved["outside"], saved.get("free", 0)] + (
        [True] if saved.get("waited") else [])


def item(session, rows, now, closed, hours):
    """The chat's round. Its key holds each due row's saved state, move time and wait, so a row that moved since an
    ended round is a new round, and only a round of rows that stood still waits for again_hours. Its record stays
    after the round ends until the rows it carried along can fall due, since their time counts from the round
    (carried_rows). A round with a row somebody waits for due gets its own late_hours, WAITED_LATE_HOURS."""
    due = [(age, task) for age, task, _, is_due in rows if is_due]
    carries = any(not is_due for *_, is_due in rows)
    waited = {"late_hours": WAITED_LATE_HOURS} if any(task.get("waited") for _, task in due) else {}
    return {"key": json.dumps([session, sorted(stand_still(snapshot(task)) for _, task in due)]), "chat": session,
            "since": now - max(age for age, _ in due), "name": board.chat_name(session), "closed": closed,
            "keep_until": now + max(hours.values()) * 3600 if carries else 0, **waited,
            "values": {"rows": ", ".join(row_text(age, task, wait) for age, task, wait, _ in rows),
                       "session": session, "round_at": now, "due": [snapshot(task) for _, task in due],
                       "carried": [task["text"] for _, task, _, is_due in rows if not is_due]}}


def found(now):
    """One item for each chat with a row past its time and no open round."""
    records = stalled_records()
    busy = {record["chat"] for record in records if record["state"] in due_work.OPEN}
    ledgers = {session: ledger for session, ledger in board.task_ledgers().items() if session not in busy}
    hours = handler.stand_still_hours(current_flags())
    skipped = skipped_rows(records, now)
    rows = {session: kept for session, kept
            in ((session, [row for row in found_rows
                           if tuple(stand_still(snapshot(row[1]))) not in skipped.get(session, set())])
                for session, found_rows in handler.due_tasks(ledgers, now, hours, carried_rows(records)).items())
            if any(is_due for *_, is_due in kept)}
    closed = closed_chats(rows, now)
    return [item(session, found_rows, now, session in closed, hours) for session, found_rows in rows.items()]


def skipped_rows(records, now):
    """{session: the rows that were due in its rounds skipped less than again_hours ago, each as stand_still saved
    them}. They stay out of the chat's rounds until then while they stand still, also when another row of the chat
    falls due and so the round's key changes. A skipped row that moved since is no longer among them."""
    again = due_work.kind_named(KIND).again_hours * 3600
    young = [record for record in records
             if record["state"] == due_work.SKIPPED and now - record.get("ended_at", now) < again]
    return {session: {tuple(stand_still(due)) for record in young if record["chat"] == session
                      for due in record["values"].get("due", [])}
            for session in {record["chat"] for record in young}}


waits_on_question = handler.waits_on_question


def result_of(due, task, ledgers, round_at):
    """What became of a row that was due when the round went out."""
    if task is None:
        return "moved"
    if due.get("put_off") and handler.put_off_at(task, ledgers):
        return "none"
    if task["state"] == "later":
        return "later"
    if task["state"] == "needs_you" or waits_on_question(task, ledgers):
        return "question"
    if not board.is_open(task) or (due["state"] == "queued" and task["state"] == "working") or (
            due.get("put_off") and task["time"] > due["time"]):
        return "moved"
    outside = (task.get("after") or {}).get("outside") or {}
    if (task.get("waits") or {}).get("left") or outside.get("since", 0) > max(due["outside"], round_at):
        return "wait"
    return "checked" if handler.checked_at(task) > round_at else "none"


def outside_wait(task):
    """What the row waits for outside the board now, or ""."""
    return (((task or {}).get("after") or {}).get("outside") or {}).get("text") or ""


def results(values):
    """(row, result, what it waits for outside the board now) for each row that was due in the round."""
    ledgers = board.task_ledgers()
    rows = {task["text"]: task for task in ledgers.get(values["session"], (0, []))[1]}
    return [(due["text"], result_of(due, rows.get(due["text"]), ledgers, values["round_at"]),
             outside_wait(rows.get(due["text"])))
            for due in values["due"]]


def done(record, now):
    return all(result in RESULTS for _, result, _ in results(record["values"]))


def lacking_text(name, wait):
    """The line for a row with no result, with its outside wait in the words the round used (handler.sweep_age)."""
    text = due_work.text_at(due_work.kind_named(KIND).result, name=board.clean(name, ROW_CHARS))
    return f"{text}, waits for {board.clean(wait, ROW_CHARS)}" if wait else text


def alarm_lacking_text(name, wait):
    """The alarm's shorter line for a row with no result. A row with an outside wait says only what it waits for, so
    the reason fits in the cells an alarm keeps."""
    if not wait:
        return lacking_text(name, wait)
    return f'"{board.clean(name, ROW_CHARS)}" waits for {board.clean(wait, ROW_CHARS)}'


def late(record, now):
    """The chat's name and session, what the result lacks with what each such row waits for outside the board, the
    count of each result, and whether it closed. alarm_result says the same in the alarm's shorter words."""
    values = record["values"]
    found_results = results(values)
    closed = bool(record.get("closed")) or values["session"] in closed_chats({values["session"]}, now)
    lacking = [(name, wait) for name, result, wait in found_results if result not in RESULTS]
    counts = [f"{count} {words}" for count, words in
              ((sum(result == name for _, result, _ in found_results), words) for name, words in COUNTED) if count]

    def joined(line_of):
        return ", ".join(([CLOSED] if closed else []) + [line_of(name, wait) for name, wait in lacking] + counts)

    return {"chat": board.chat_name(values["session"]), "session": values["session"], "closed": closed,
            "result": joined(lacking_text), "alarm_result": joined(alarm_lacking_text)}

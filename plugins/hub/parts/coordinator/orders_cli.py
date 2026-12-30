"""Give every message the user types one result, so no order is lost.

    orders read [--from <seconds since 1970>]
    orders list [--json]
    orders result <message id> none|done|cancelled|parked|open [--row <row>] [--chat <chat>] [--by <message id>]
                  [--proof <text>] [--first raised|asked] [--link <key>] [--correction]
                  [--asks <title>] [--answer <text>] [--waits-on <chat>] [--due <day> --due-text <text>]
                  [--asks-link '<label> <url>'] ...
                  [--feedback struggle|wish|goal|leaning|praise --group <words> --quote <words>] [--lesson <name>]
    orders row '<chat>: <row>' '<line>' ...
    orders words <message id>

read goes through the saved chats, projects/<folder>/<session>.jsonl, from a byte position saved for each file, and
keeps each new message of the user's own words that has no result yet. It reads line by line, so a chat file of any
size costs only its new lines. A last line with no line end is still being written, so it waits for the next read. A
file shorter than its saved position was replaced, and is read again from its start. Agents, other chats, scheduled
prompts, hub's own prompts, claude -p runs and private chats are left out. The first read sets the cutoff, from
--from or the time now. Older messages count as judged. Only one read runs at a time, and a second one ends at once.
A read that started and never ended, as when it crashed, counts as failed at the start of the next one.
For a message with a question mark, read also notes the chat's last text before the next prompt in that file as its
reply, through the file's reply_to, since a reply often lands one read later. Any prompt ends it, hub's own too. For
a question that waits on a chat, it notes the asking chat's newest text that names that chat as its news.

list prints the agent's brief and the slice, the oldest messages with no result, with the question, the option's meaning and the note
of a pick, and for a short reply what the chat said before it. It also prints the orders to look at again, whose row
ended, was parked or is missing since their last result, and the open and parked orders by id and row, so a cancel
typed days later can name the order it cancels. It prints a message's reply, the questions still waiting with their
news, the feedback groups, so a repeat reuses its group, and the open rows that have no line yet.

result saves one result and moves the row in the same step, through board task, which is safe to repeat. open writes
the row in the chat, or puts it back to queued. A parked row that waits for something outside the board is left as it
is. parked and cancelled need --by, the message with the user's words. done needs --proof that shows where the user
got the result, such as the calendar event, the sent message, the file or the job run that delivered it. A pull
request, a plan or a proposed job is not a proof. --first asked, for a message about something hub could have raised
and did not, and --correction, for a correction or a lasting preference, add one Learn row to the message's chat, or
to the coordinator's when that chat is gone, so hub-learn records the lesson. When a Learned line in the ledger of
the message's project folder already quotes the message, the row counts as done and nothing reaches the board.
--asks marks a question by its short title, with its answer or the chat it waits on, and --feedback marks what the
user struggles with, wants, aims for, leans toward or praises, with a group and a short quote. A result given again
keeps both parts and changes only the fields the call gives.

row saves the line a page shows for an open row, by chat and row name: the row's name as it is, or neutral words for
a topic the pages leave out. Each call drops the lines of rows that ended.

words prints one message's words, read again from its chat file. list then judges each Learn row once: followed when
a Learned or "Correction again" line quotes the message, not followed when the row was dropped, is gone, ended with
no such line, or is open LEARN_ROW_DAYS after it was added or after its last wait ended. A row that still waits
outside the board or for an open row is judged later.

The store, coordinator_orders.json in hub's state folder, holds message ids, byte positions, results and row names,
and none of the user's words. A question's title and answer, a feedback quote and a row's line are the agent's short
words. list reads the user's words again from the chat files. Every change of the store holds a short
lock. Exit 0 when done, 1 when refused, 2 for a wrong call, with the reason on stderr.
"""
import argparse
import datetime
import glob
import importlib.util
import json
import os
import re
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import alarms, board, closed_chats, files, needs_you, private_chats, resolve, scheduled_prompts, sessions  # noqa: E402
from hub import lessons, mail, prompts, signals, user_words  # noqa: E402

SWITCH = board.ORDERS_FLAG
STORE = board.ORDERS_STORE
STORE_LOCK = "coordinator_orders.lock"
STORE_LOCK_WAIT = 10  # seconds a change of the store waits for another one
READ_LOCK = "coordinator_orders_read.lock"
FAILING_ALARM = "coordinator:failing:orders"
RESULTS = ("none", "done", "cancelled", "parked", "open")
KEPT = ("open", "parked")  # the results whose row is looked at again
SLICE = 40  # messages one slice holds
SHORT_REPLY = 120  # a reply this short is shown with what the chat said before it
SAID_CHARS = 600  # what the chat said before a short reply is cut to this many characters
# A line is parsed only when it may hold the user's words, a question dialog or the chat's own text.
WANTED = (b'"user"', user_words.QUEUED.encode(), user_words.DIALOG.encode(), b'"assistant"')
LEFT_OUT_SOURCES = ("sdk", "system")
BOARD_CLI = os.path.join(files.PARTS_DIR, "chat_board", "board_cli.py")
TEXT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "text")
BRIEF_PARTS = ("due_orders_brief.md", "due_orders_first.md", "due_orders_correction.md")
LEARN_ROWS = SWITCH + ".learn_rows"
LESSONS = "learn.lessons"
LEDGER_NAME_FLAG = "context_budget.store_size.ledger"  # the flag ledger_cli names the ledger file by
# An open Learn row counts as not followed this many days after it was added, or after its last wait ended.
LEARN_ROW_DAYS = 7
FIRSTS = ("raised", "asked")
FEEDBACK_KINDS = ("struggle", "wish", "goal", "leaning", "praise")
ASKS_FIELDS = ("title", "answer", "waits_on", "due", "due_text")
FEEDBACK_FIELDS = ("kind", "group", "quote", "lesson")
FIELD_CHARS = 200  # a question's title or answer, a quote or a row's line is cut to this many characters

SWITCHED_OFF = f'The lost-orders check is off, so nothing was read. The user can turn it on by saying "turn on {SWITCH}".'
UNKNOWN_ID = "No message has the id {id}, so nothing was saved. orders list prints the ids."
NEEDS_BY = "A {result} result needs --by, the id of the message with the user's own words, so nothing was saved."
NEEDS_PROOF = ("A done result needs --proof that shows where the user got the result, such as the calendar event, the "
               "sent message, the file or the job run that delivered it. A pull request, a plan or a proposed job "
               "is not a proof, so the order stays open and nothing was saved.")
NEEDS_ROW = "An open result needs --row, the row's name, and --chat, the chat it goes to, so nothing was saved."
NO_SUCH_CHAT = "No chat named {name} is on the board, so nothing was saved. /hub board lists the chats."
NOT_SAVED = "The row did not change, so the result was not saved. Run orders result again."
BUSY = "Another step was saving a result, so nothing was saved. Run orders result again."
ROW_USAGE = "usage: orders row '<chat>: <row>' '<line>' ..., one line for each row, so nothing was saved."
CUTOFF_KEPT = "The cutoff is set already, so --from was left out."


class Refused(Exception):
    """A result the step does not save, with the line that says why."""


# the store

def store_path():
    return files.state_path(STORE)


def loaded():
    """The store, or a new one when it is missing or damaged, with every key in place."""
    try:
        data = files.read_object(store_path())
    except (OSError, ValueError):
        data = {}
    for key in ("files", "asked", "last_said", "reply_to", "messages", "results", "read", "row_lines"):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    return data


def saved(data):
    files.write_json(store_path(), data)


def store_locked():
    return files.locked(STORE_LOCK, wait=STORE_LOCK_WAIT)


def current_flags():
    return resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]


def switched_on():
    return bool(current_flags().get(SWITCH, {}).get("runs"))


def learn_rows_on(flags):
    return all(flags.get(flag_id, {}).get("runs") for flag_id in (SWITCH, LEARN_ROWS, LESSONS))


# reading the chat files

def seconds_of(stamp):
    """Seconds since 1970 for a record's ISO time, or None."""
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def chat_files():
    """The chat files at the top level of each project folder. An agent's own file sits deeper and is left out."""
    found = []
    for path in sorted(glob.glob(os.path.join(closed_chats.projects_folder(), "*", "*.jsonl"))):
        session = os.path.splitext(os.path.basename(path))[0]
        if session and not sessions.SAFE_ID.search(session):
            found.append((path, session))
    return found


def by_the_user(record):
    """Whether no other source wrote the record: no claude -p run, no prompt of hub's or the schedule's, no other
    chat. A record with no origin counts, since older typed records have none."""
    if record.get("entrypoint") == "sdk-cli" or record.get("promptSource") in LEFT_OUT_SOURCES:
        return False
    origin = record.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return False
    return record.get("turnOrigin") in (None, "human")


def has_text(record):
    content = (record.get("message") or {}).get("content")
    return isinstance(content, list) and any(isinstance(item, dict) and item.get("type") == "text"
                                             and str(item.get("text") or "").strip() for item in content)


def is_prompt(record):
    """Whether the record is a prompt from any source: a user record with text that is not a tool result, or a
    queued prompt. hub's own prompts and relays count, though by_the_user leaves them out."""
    if record.get("isSidechain") or record.get("isMeta") or record.get("isCompactSummary"):
        return False
    queued = record.get("attachment")
    if isinstance(queued, dict):
        return queued.get("type") == user_words.QUEUED and bool(str(queued.get("prompt") or "").strip())
    content = (record.get("message") or {}).get("content")
    return record.get("type") == "user" and (bool(content.strip()) if isinstance(content, str) else has_text(record))


def text_in(record):
    content = (record.get("message") or {}).get("content")
    return "".join(item.get("text") or "" for item in content if isinstance(item, dict)
                   and item.get("type") == "text") if isinstance(content, list) else ""


def waiting_asks(store, path):
    """{message id: (offset, chat)} for each question in this file that waits on a chat and has no answer yet."""
    return {message_id: (result.get("offset") or 0, result["asks"]["waits_on"])
            for message_id, result in store["results"].items()
            if result.get("file") == path and (result.get("asks") or {}).get("waits_on")
            and not result["asks"].get("answer") and result.get("result") != "cancelled"}


def answered_tools(record):
    content = (record.get("message") or {}).get("content")
    return [item.get("tool_use_id") for item in content if isinstance(item, dict) and item.get("type") == "tool_result"] \
        if isinstance(content, list) else []


def record_at(path, offset):
    """The record on the line that starts at that byte offset, or None."""
    if offset is None:
        return None
    try:
        with open(path, "rb") as handle:
            handle.seek(offset)
            return json.loads(handle.readline())
    except (OSError, ValueError):
        return None


def read_file(path, session, store, cutoff, skip_old=False):
    """Read one chat file from its saved position. Returns its new position, its open dialogs, the offset of the
    chat's last text, the new messages, whether the file was read again from its start, and the notes for questions:
    {reply_to, replies, news}. Raises OSError when the file can not be read. skip_old starts a file with no saved
    position at its end, for the read that sets the cutoff to now, since all it holds is older."""
    status = os.stat(path)
    position = store["files"].get(path)
    asked = dict(store["asked"].get(path) or {})
    last_said = store["last_said"].get(path)
    reply_to = store["reply_to"].get(path)
    waits = waiting_asks(store, path)
    if position is None and skip_old:
        return status.st_size, {}, None, {}, False, {"reply_to": None, "replies": {}, "news": {}}
    restarted = position is not None and position > status.st_size
    if position is None or restarted:
        position, asked, last_said, reply_to = 0, {}, None, None
    dialogs, found, replies, news = {}, {}, {}, {}
    scheduled = scheduled_prompts.noted_for(session)
    with open(path, "rb") as handle:
        handle.seek(position)
        offset = position
        for line in handle:
            if not line.endswith(b"\n"):
                break
            here, offset = offset, offset + len(line)
            if not any(mark in line for mark in WANTED):
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            if record.get("type") == "assistant":
                opened = user_words.dialogs_in(record)
                dialogs.update(opened)
                asked.update(dict.fromkeys(opened, here))
                if has_text(record):
                    last_said = here
                    if reply_to:
                        replies[reply_to] = here
                    said_text = text_in(record)
                    news.update({message_id: here for message_id, (asked_at, chat) in waits.items()
                                 if asked_at < here and chat in said_text})
                continue
            tools = [tool for tool in answered_tools(record) if tool in asked]
            for tool in tools:
                if tool not in dialogs:
                    dialogs.update(user_words.dialogs_in(record_at(path, asked[tool]) or {}))
            if is_prompt(record):
                reply_to = None
            if not by_the_user(record):
                continue
            message = user_words.own_message(record, dialogs, scheduled)
            if message is None or not message.get("id") or not "".join(message["texts"]).strip():
                continue
            moment = seconds_of(message.get("time"))
            if moment is None or moment < cutoff:
                continue
            found[message["id"]] = {"file": path, "offset": here, "time": moment, "session": session,
                                    "asked": asked[tools[0]] if tools else None, "before": last_said}
            if "?" in "".join(message["texts"]):
                reply_to = message["id"]
            for tool in tools:
                asked.pop(tool, None)
    return offset, asked, last_said, found, restarted, {"reply_to": reply_to, "replies": replies, "news": news}


def started_read(before, started):
    """The read's state once a read starts. When the last read started and never ended, as when it crashed or was
    stopped, it counts as failed. The check counts a check of its own that never ended the same way."""
    last_start, last_end = before.get("started"), before.get("ended")
    if not isinstance(last_start, (int, float)) or (isinstance(last_end, (int, float)) and last_end >= last_start):
        return dict(before, started=started)
    return dict(before, started=started, ok=False, fails=(before.get("fails") or 0) + 1,
                failing_since=before.get("failing_since") or last_start)


def read_command(arguments):
    if not switched_on():
        print(SWITCHED_OFF, file=sys.stderr)
        return 1
    try:
        with files.locked(READ_LOCK, wait=0):
            return read_all(arguments)
    except TimeoutError:
        return 0  # another read runs, and it takes the same lines


def read_all(arguments):
    started = board.now()
    with store_locked():
        data = loaded()
        skip_old = data.get("cutoff") is None and arguments.start is None
        if data.get("cutoff") is None:
            data["cutoff"] = float(arguments.start) if arguments.start is not None else started
        elif arguments.start is not None:
            print(CUTOFF_KEPT, file=sys.stderr)
        data["read"] = started_read(data["read"], started)
        saved(data)
    cutoff, done, failed = data["cutoff"], {}, []
    for path, session in chat_files():
        if private_chats.is_private(session):
            continue
        try:
            done[path] = read_file(path, session, data, cutoff, skip_old)
        except OSError:
            failed.append(path)
    ended = board.now()
    with store_locked():
        data = loaded()
        for path, (position, asked, last_said, found, restarted, noted) in done.items():
            if restarted:  # the file was replaced, so its old places are gone
                data["messages"] = {key: value for key, value in data["messages"].items() if value.get("file") != path}
            data["files"][path] = position
            data["asked"][path] = asked
            data["reply_to"][path] = noted["reply_to"]
            if last_said is not None:
                data["last_said"][path] = last_said
            data["messages"].update({key: value for key, value in found.items() if key not in data["results"]})
            for noted_key, field in (("replies", "reply"), ("news", "news")):
                for message_id, offset in noted[noted_key].items():
                    kept = data["results"].get(message_id) or data["messages"].get(message_id)
                    if kept is not None and kept.get("file") == path:
                        kept[field] = offset
        before = data["read"]
        fails = (before.get("fails") or 0) + 1 if failed else 0
        data["read"] = {"started": started, "ended": ended, "ok": not failed, "fails": fails,
                        "failing_since": (before.get("failing_since") or started) if failed else None,
                        "failed": len(failed)}
        saved(data)
    if not failed:
        alarms.clear_alarm(FAILING_ALARM)
    return 0


# the slice and the orders to look at again

def words_of(entry):
    """The user's words of a saved message, read again from its chat file: {words, question, option, note, said}."""
    record = record_at(entry.get("file"), entry.get("offset")) or {}
    dialog = record_at(entry.get("file"), entry.get("asked")) or {}
    message = user_words.own_message(record, user_words.dialogs_in(dialog)) if record else None
    reply = text_in(record_at(entry.get("file"), entry.get("reply")) or {})[:SAID_CHARS]
    if message is None:
        return {"words": "", "question": "", "option": "", "note": "", "said": "", "reply": reply, "readable": False}
    words = "\n".join(text for text in message["texts"] if text)
    said = ""
    if len(words) <= SHORT_REPLY and not message.get("question"):
        before = record_at(entry.get("file"), entry.get("before")) or {}
        content = (before.get("message") or {}).get("content")
        said = "".join(item.get("text") or "" for item in content if isinstance(item, dict)
                       and item.get("type") == "text") if isinstance(content, list) else ""
        said = said[-SAID_CHARS:]
    return {"words": words, "question": message.get("question") or "", "option": message.get("option") or "",
            "note": message.get("note") or "", "said": said, "reply": reply, "readable": True}


def shown(message_id, entry):
    session = entry.get("session") or ""
    return {"id": message_id, "chat": board.chat_name(session), "session": session, "time": entry.get("time"),
            **words_of(entry)}


def newest_row(tasks, name):
    """The row of that name in a chat's tasks, an open one first, else the newest, or None."""
    rows = [task for task in tasks if task.get("text") == name] or \
           [task for task in tasks if needs_you.same_name(task.get("text") or "", name)]
    open_rows = [task for task in rows if board.is_open(task)]
    return max(open_rows or rows, key=lambda task: task.get("time") or 0) if rows else None


def looks_again(result, row):
    """Whether a saved result needs one more look: its row ended, was parked or went missing since the result."""
    if row is None:
        return True
    since = (row.get("time") or 0) > (result.get("at") or 0)
    if result.get("result") == "parked":
        return since and row.get("state") != "later"
    if row.get("state") == "later":
        return since and not (row.get("after") or {}).get("outside")
    return since and not board.is_open(row)


def look_again(data, ledgers):
    found = []
    for message_id, result in sorted(data["results"].items(), key=lambda item: item[1].get("at") or 0):
        if result.get("result") not in KEPT or not result.get("row"):
            continue
        row = newest_row(ledgers.get(board.safe(result.get("session") or ""), (None, []))[1], result["row"])
        if looks_again(result, row):
            found.append(dict(shown(message_id, result), result=result["result"], row=result["row"],
                              state=row.get("state") if row else "missing"))
    return found


def oldest_first(data):
    """The messages with no result, as (id, entry), oldest first. A slice is the first SLICE of them."""
    return sorted(data["messages"].items(), key=lambda item: item[1].get("time") or 0)


def questions_waiting(data):
    """The questions with no answer that wait on a chat, oldest first, each with the asking chat's news."""
    return [{"id": message_id, "title": result["asks"].get("title") or "", "waits_on": result["asks"]["waits_on"],
             "news": text_in(record_at(result.get("file"), result.get("news")) or {})[:SAID_CHARS]}
            for message_id, result in sorted(data["results"].items(), key=lambda item: item[1].get("time") or 0)
            if (result.get("asks") or {}).get("waits_on") and not result["asks"].get("answer")
            and result.get("result") != "cancelled"]


def feedback_count(feedback):
    count = feedback.get("count")
    return count if isinstance(count, int) and count > 0 else 1


def feedback_groups(results):
    """[{kind, group, count, last}] for the feedback in the results, with the day of each group's newest one."""
    groups = {}
    for result in results.values():
        feedback = result.get("feedback") or {}
        if feedback.get("kind") and feedback.get("group"):
            key = (feedback["kind"], feedback["group"])
            count, last = groups.get(key, (0, 0))
            groups[key] = (count + feedback_count(feedback), max(last, result.get("time") or 0))
    return [{"kind": kind, "group": group, "count": count,
             "last": datetime.date.fromtimestamp(last).isoformat()}
            for (kind, group), (count, last) in sorted(groups.items(), key=lambda item: (-item[1][0], item[0]))]


def line_key(session, row):
    return board.safe(session) + "\t" + row


def open_rows(ledgers):
    """(session, row) for every open row on the board."""
    return [(session, task.get("text") or "") for session, (_, tasks) in sorted(ledgers.items())
            for task in tasks if board.is_open(task) and task.get("text")]


def rows_not_read(data, ledgers):
    return [{"chat": board.chat_name(session), "session": session, "row": row} for session, row in open_rows(ledgers)
            if line_key(session, row) not in data["row_lines"]]


def listing(data):
    waiting = oldest_first(data)
    ledgers = board.task_ledgers()
    kept = [(message_id, result) for message_id, result in data["results"].items() if result.get("result") in KEPT]
    return {"waiting": len(waiting), "slice": [shown(message_id, entry) for message_id, entry in waiting[:SLICE]],
            "look_again": look_again(data, ledgers),
            "open": [{"id": message_id, "result": result["result"], "row": result.get("row") or "",
                      "chat": board.chat_name(result.get("session") or ""), "session": result.get("session") or ""}
                     for message_id, result in sorted(kept, key=lambda item: item[1].get("time") or 0)],
            "questions_waiting": questions_waiting(data), "feedback_groups": feedback_groups(data["results"]),
            "rows_not_read": rows_not_read(data, ledgers), "read": data["read"]}


def plain_message(message):
    moment = datetime.datetime.fromtimestamp(message["time"] or 0).strftime("%Y-%m-%d %H:%M")
    lines = [f'{message["id"]}  {message["chat"]}  {moment}']
    for label in ("said", "question", "option", "words", "note", "reply"):
        if message.get(label):
            lines.append(f"  {label}: " + message[label].replace("\n", "\n    "))
    if message.get("row"):
        lines.append(f'  row: {message["row"]} ({message.get("state")}), result {message.get("result")}')
    return "\n".join(lines)


def text_of(name):
    with open(os.path.join(TEXT_DIR, name), encoding="utf-8") as handle:
        return handle.read().strip()


def brief():
    """The agent's brief, which the plain list prints first."""
    return files.fill_step("\n".join(text_of(name) for name in BRIEF_PARTS))


def list_command(arguments):
    listed = listing(loaded())
    if arguments.json:
        print(json.dumps(listed, ensure_ascii=False))
    else:
        print_list(listed)
    sys.stdout.flush()
    judge_learn_rows()
    return 0


def print_list(listed):
    parts = [brief(), f'{listed["waiting"]} messages with no result.'] + \
        [plain_message(message) for message in listed["slice"]]
    if listed["look_again"]:
        parts += ["Orders to look at again:"] + [plain_message(message) for message in listed["look_again"]]
    if listed["open"]:
        parts += ["Open and parked orders:"] + [f'{order["id"]}  {order["result"]}  "{order["row"]}" ({order["chat"]})'
                                                 for order in listed["open"]]
    if listed["questions_waiting"]:
        parts += ["Questions still waiting:"] + [
            f'{found["id"]}  "{found["title"]}" waits on {found["waits_on"]}' + (f'\n  news: {found["news"]}'
                                                                                 if found["news"] else "")
            for found in listed["questions_waiting"]]
    if listed["feedback_groups"]:
        parts += ["Feedback groups:"] + [f'{found["kind"]}  "{found["group"]}"  {found["count"]}, last {found["last"]}'
                                         for found in listed["feedback_groups"]]
    if listed["rows_not_read"]:
        parts += ["Rows not read yet:"] + [f'"{found["chat"]}: {found["row"]}"' for found in listed["rows_not_read"]]
    print("\n\n".join(parts))


# saving a result

def board_cli():
    spec = importlib.util.spec_from_file_location("hub_board_cli", BOARD_CLI)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def row_step(verb, row, session):
    if board_cli().main(["task", verb, row, "--session", session]) != 0:
        raise Refused(NOT_SAVED)


def moved_row(arguments, entry, session):
    """Move the row the result names. Returns the row's name, or "" for a result with no row."""
    row = board.clean(arguments.row) if arguments.row else entry.get("row") or ""
    if not row or not session:
        if arguments.result == "open":
            raise Refused(NEEDS_ROW)
        return row
    found = newest_row(board.ledger(session), row)
    if arguments.result == "open":
        waits_outside = found is not None and found.get("state") == "later" and (found.get("after") or {}).get("outside")
        if not waits_outside:
            row_step("add", row, session)
    elif arguments.result == "parked":
        row_step("later", row, session)
    elif found is not None and board.is_open(found) and arguments.result in ("done", "cancelled"):
        row_step("done" if arguments.result == "done" else "drop", row, session)
    return row


# Learn rows

def last_quotes(line):
    """Each way to read the quote that ends the line, from each " before its last one, since the user's own words may
    hold double quotes too. Empty when the line does not end in a quote."""
    end = line.rstrip()
    if not end.endswith('"'):
        return []
    last = len(end) - 1
    return [end[start + 1:last] for start, char in enumerate(end[:last]) if char == '"']


def quotes_in(line):
    """(day, [the quoted words]) of a Learned line's proofs or a "Correction again" line's last quote, else None."""
    learned = lessons.LEARNED.match(line)
    if learned:
        return lessons.day(learned.group(1)), re.findall(r'"([^"]*)"', learned.group(6))
    again = lessons.CORRECTION.match(line)
    last = last_quotes(line) if again and again.group(1) == "again" else []
    return (lessons.day(again.group(2)), last) if last else None


def quotes_message(ledger_text, words, since):
    """Whether a Learned or "Correction again" line dated on or after since quotes the start of the message's words.
    A proof holds the user's words from their start, cut at lessons.VALUE_CHARS, so a few words from the middle of a
    message do not count. A message that started a skill is also compared by the words after the skill's tags."""
    said = [lessons.squeezed(text) for text in (words, skill_words(words)) if text]

    def quotes(found):
        on_day, proofs = found
        cut = [lessons.squeezed(proof.rstrip("…")) for proof in proofs]
        return on_day is not None and on_day >= since and any(
            proof and text.startswith(proof) for proof in cut for text in said)

    found = [quotes_in(line.strip()) for line in ledger_text.split("\n")]
    return any(said) and any(quotes(item) for item in found if item)


def skill_words(words):
    """The words behind a skill the message started, as the chat reads them, else ""."""
    behind = prompts.COMMAND_WORDS.search(words) if words.lstrip().startswith(prompts.SKILL_START) else None
    return behind[1].strip() if behind else ""


def ledger_name(flags):
    return os.path.basename(str((flags.get(LEDGER_NAME_FLAG) or {}).get("value") or "ledger.md"))


def ledger_folders(entry, session):
    """The project folders of the message's chat file and of the chat the row is in."""
    pattern = os.path.join(glob.escape(closed_chats.projects_folder()), "*", glob.escape(session or "") + ".jsonl")
    transcripts = glob.glob(pattern) if session else []
    return {os.path.dirname(path) for path in [entry.get("file") or "", *transcripts] if path}


def ledger_text(folder, flags):
    """The ledger's text in that project folder, or None when it is missing or can not be read as text."""
    try:
        return files.read_text(os.path.join(folder, ledger_name(flags)))
    except (OSError, ValueError):
        return None


def lesson_recorded(entry, session, flags):
    """Whether a ledger line quotes the message, so its lesson is recorded. A ledger that can not be read counts as
    one with no such line, so the other folders and rows are still read."""
    words = words_of(entry)["words"]
    since = datetime.date.fromtimestamp(entry.get("time") or 0)
    texts = [ledger_text(folder, flags) for folder in ledger_folders(entry, session)]
    return any(text and quotes_message(text, words, since) for text in texts)


def row_chat(entry, flags):
    """The message's chat while it is on the board, else the coordinator's chat."""
    session = entry.get("session") or ""
    if session in board.card_files() or session in board.task_ledgers():
        return session
    found = board_cli().chat_sessions(mail.coordinator_name(flags))
    return found[0] if found else session


def learn_fields(arguments, entry, before, flags):
    """The Learn row's fields of a result. A row already named keeps its fields, so a second call adds nothing."""
    first = arguments.first or before.get("first")
    correction = bool(arguments.correction or before.get("correction"))
    kept = {key: before[key] for key in ("learn_row", "learn_session", "learn_at", "learn_done", "learn_told")
            if key in before}
    fields = {"first": first, "link": board.clean(arguments.link, 80) if arguments.link else before.get("link"),
              "correction": correction, **kept}
    if kept.get("learn_row") or not (first == "asked" or correction) or not learn_rows_on(flags):
        return fields
    name = board.clean(text_of("learn_row.md").format(id=board.clean(arguments.id, 80)))
    session = row_chat(entry, flags)
    if lesson_recorded(entry, session, flags):
        return dict(fields, learn_row=name, learn_session=session, learn_at=board.now(), learn_done=True)
    row_step("add", name, session)
    return dict(fields, learn_row=name, learn_session=session, learn_at=board.now(), learn_done=False)


def chat_rows(ledgers, session):
    """The chat's rows in board.task_ledgers(), with their waits marks, or none."""
    return ledgers.get(board.safe(session), (None, []))[1]


def waits_on_open_row(row, ledgers):
    """Whether a row this row waits for is still open. The links stay in the row's after field once their rows
    end."""
    links = (row.get("after") or {}).get("steps") or []
    steps = [newest_row(ledgers.get(link.get("session"), (None, []))[1], link.get("text") or "") for link in links]
    return any(step is not None and board.is_open(step) for step in steps)


def learn_signal(result, flags, at):
    """followed, not_followed or None for one Learn row, by its chat's ledger and its row on the board. A row that
    still waits outside the board or for an open row is judged later. Its LEARN_ROW_DAYS count from the last time a
    wait ended, such as when a row it waited for was done or its wait was cleared. The board's waits mark holds that
    time."""
    if lesson_recorded(result, result.get("learn_session"), flags):
        return "followed"
    ledgers = board.task_ledgers()
    row = newest_row(chat_rows(ledgers, result.get("learn_session") or ""), result["learn_row"])
    if row is None or not board.is_open(row):
        return "not_followed"
    if board.waits_outside(row) or waits_on_open_row(row, ledgers):
        return None
    waits = row.get("waits") or {}
    ended = [moment for moment in [waits.get("since"), *((row.get("after") or {}).get("cleared") or {}).values()]
             if board.is_number(moment)]
    since = max([result.get("learn_at") or at, *ended])
    return "not_followed" if at - since >= LEARN_ROW_DAYS * 86400 else None


def to_judge(data):
    return [(message_id, result) for message_id, result in sorted(data["results"].items())
            if result.get("learn_row") and not result.get("learn_done") and not result.get("learn_told")]


def judge_learn_rows():
    """Log each Learn row's signal once, under the store lock. A busy lock or a failed write logs nothing more now,
    and the rows left are judged at a later list."""
    try:
        flags = current_flags()
        if not learn_rows_on(flags):
            return
        with files.locked(STORE_LOCK, wait=0):
            data, at = loaded(), board.now()
            told = []
            try:
                for message_id, result in to_judge(data):
                    signal = learn_signal(result, flags, at)
                    if signal:
                        signals.log(LEARN_ROWS, "learn_row", signal)
                        told.append((message_id, signal))
            finally:
                if told:
                    data["results"].update({message_id: dict(data["results"][message_id], learn_told=signal)
                                            for message_id, signal in told})
                    saved(data)
    except (OSError, TimeoutError, ValueError):
        return


def words_command(arguments):
    data = loaded()
    entry = {**data["results"], **data["messages"]}.get(arguments.id)
    if entry is None or private_chats.is_private(entry.get("session") or ""):
        print(UNKNOWN_ID.format(id=board.clean(arguments.id, 80)), file=sys.stderr)
        return 1
    print(plain_message(shown(arguments.id, entry)))
    return 0


def session_of(arguments, entry):
    if arguments.chat is None:
        return entry.get("session") if entry.get("row") or arguments.row else ""
    found = board_cli().chat_sessions(arguments.chat)
    if not found:
        raise Refused(NO_SUCH_CHAT.format(name=board.clean(arguments.chat, 40)))
    return found[0]


def changed_part(stored, given):
    """The stored part with the fields the call gives, or None when neither has any."""
    part = dict(stored or {}, **{key: value for key, value in given.items() if value is not None})
    return part or None


def short(text):
    return board.clean(text, FIELD_CHARS) if text is not None else None


def marked_parts(arguments, before):
    """The question and feedback parts of a result, kept from the stored result and changed only where the call
    gives a field."""
    asks = changed_part(before.get("asks"), {
        "title": short(arguments.asks), "answer": short(arguments.answer), "waits_on": short(arguments.waits_on),
        "due": short(arguments.due), "due_text": short(arguments.due_text),
        "links": [short(link) for link in arguments.asks_link] if arguments.asks_link else None})
    feedback = changed_part(before.get("feedback"), {
        "kind": arguments.feedback, "group": short(arguments.group), "quote": short(arguments.quote),
        "lesson": short(arguments.lesson)})
    return {key: value for key, value in (("asks", asks), ("feedback", feedback)) if value}


def row_command(arguments):
    """Save the line a page shows for each row, and drop the lines of rows that ended."""
    pairs = arguments.pairs
    if len(pairs) % 2 or not pairs:
        print(ROW_USAGE, file=sys.stderr)
        return 2
    lines = {}
    for named, line in zip(pairs[::2], pairs[1::2]):
        chat, _, row = named.partition(": ")
        found = board_cli().chat_sessions(chat.strip()) if row.strip() else []
        if not found:
            print(NO_SUCH_CHAT.format(name=board.clean(chat, 40)), file=sys.stderr)
            return 1
        lines[line_key(found[0], board.clean(row))] = short(line)
    try:
        with store_locked():
            data = loaded()
            still_open = {line_key(session, row) for session, row in open_rows(board.task_ledgers())}
            data["row_lines"] = {key: value for key, value in {**data["row_lines"], **lines}.items()
                                 if key in still_open}
            saved(data)
    except TimeoutError:
        print(BUSY, file=sys.stderr)
        return 1
    return 0


def result_command(arguments):
    if arguments.result in ("parked", "cancelled") and not arguments.by:
        print(NEEDS_BY.format(result=arguments.result), file=sys.stderr)
        return 2
    if arguments.result == "done" and not board.clean(arguments.proof or ""):
        print(NEEDS_PROOF, file=sys.stderr)
        return 2
    try:
        with store_locked():
            data = loaded()
            known = {**data["results"], **data["messages"]}
            entry = known.get(arguments.id)
            for message_id in [arguments.id, *([arguments.by] if arguments.by else [])]:
                if message_id not in known:
                    raise Refused(UNKNOWN_ID.format(id=board.clean(message_id, 80)))
            session = session_of(arguments, entry)
            # The Learn row comes first, so a refused add leaves the result's own row as it was.
            learn = learn_fields(arguments, entry, data["results"].get(arguments.id) or {}, current_flags())
            row = moved_row(arguments, entry, session)
            location = {key: entry.get(key) for key in ("file", "offset", "time", "asked", "before", "reply", "news")}
            before = data["results"].get(arguments.id) or {}
            data["results"][arguments.id] = dict(location, result=arguments.result, at=board.now(), by=arguments.by,
                                                 proof=board.clean(arguments.proof) if arguments.proof else None,
                                                 row=row, session=session or entry.get("session") or "", **learn,
                                                 **marked_parts(arguments, before))
            data["messages"].pop(arguments.id, None)
            saved(data)
    except Refused as refusal:
        print(str(refusal), file=sys.stderr)
        return 1
    except TimeoutError:
        print(BUSY, file=sys.stderr)
        return 1
    return 0


def parser():
    top = argparse.ArgumentParser(prog="orders", description="Give every message the user types one result.")
    steps = top.add_subparsers(dest="step", required=True)
    read = steps.add_parser("read", help="read the new lines of the saved chats")
    read.add_argument("--from", dest="start", type=float, help="the cutoff, seconds since 1970, only on the first read")
    shown_list = steps.add_parser("list", help="print the slice, the orders to look at again and the open orders")
    shown_list.add_argument("--json", action="store_true")
    result = steps.add_parser("result", help="save one result and move its row")
    result.add_argument("id")
    result.add_argument("result", choices=RESULTS)
    result.add_argument("--row")
    result.add_argument("--chat")
    result.add_argument("--by")
    result.add_argument("--proof")
    result.add_argument("--first", choices=FIRSTS)
    result.add_argument("--link")
    result.add_argument("--correction", action="store_true")
    result.add_argument("--asks")
    result.add_argument("--answer")
    result.add_argument("--waits-on")
    result.add_argument("--due")
    result.add_argument("--due-text")
    result.add_argument("--asks-link", action="append")
    result.add_argument("--feedback", choices=FEEDBACK_KINDS)
    result.add_argument("--group")
    result.add_argument("--quote")
    result.add_argument("--lesson")
    row = steps.add_parser("row", help="save the line a page shows for each row")
    row.add_argument("pairs", nargs="*")
    words = steps.add_parser("words", help="print one message's words, read again from its chat file")
    words.add_argument("id")
    return top


def main(argv):
    arguments = parser().parse_args(argv)
    return {"read": read_command, "list": list_command, "result": result_command, "row": row_command,
            "words": words_command}[arguments.step](arguments)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Drive waits as a kind of due work. A wait whose drive is mounted now goes to its chat as one message, which hands
back the work. When that chat has closed, it goes to the coordinator instead, with drive_back_closed.md, which names
the chat and its session.

An item's key is the wait's id, so a wait goes out once. Its job is done once the wait is gone, which `wait done` and
`wait remove` do. Every job here is a message that says what to do when the work already went on, so a message that
goes out twice harms nothing.
"""
import importlib.util
import os
import shlex

from hub import board, drive_waits, due_work

KIND = "drive"
TEXT = os.path.join("parts", "drive_wait", "text")
CLOSED_TEXT = os.path.join(TEXT, "drive_back_closed.md")
RESULT_TEXT = os.path.join(TEXT, "due_drive_result.md")


def loaded_stalled():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "coordinator", "due_stalled.py")
    spec = importlib.util.spec_from_file_location("hub_drive_wait_due_stalled", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def closed_chats(sessions, now):
    """The sessions whose chat has closed, by the same rule as stalled rows."""
    return loaded_stalled().closed_chats(set(sessions), now) if sessions else set()


def values_of(wait):
    return {"id": wait["id"], "volume": wait["volume"], "work": wait["work"], "row": wait["row"],
            "session": wait["session"], "volume_in_shell": shlex.quote(wait["volume"]),
            "work_in_shell": shlex.quote(wait["work"]), "row_in_shell": shlex.quote(wait["row"]),
            "chat": board.chat_name(wait["session"]), "session_in_shell": shlex.quote(wait["session"])}


def item(wait, closed):
    """The wait's item: a message to its chat, or a line for the coordinator once that chat has closed."""
    to_coordinator = {"chat": due_work.COORDINATOR, "text_file": CLOSED_TEXT} if closed else {"chat": wait["session"]}
    return {"key": wait["id"], "since": wait.get("since", 0), "name": f'{wait["volume"]}: {wait["work"]}',
            "values": values_of(wait), **to_coordinator}


def found(now):
    """One item for each wait whose drive is mounted now. The volumes are read only when a wait is open."""
    open_waits = drive_waits.waits()
    volumes = drive_waits.mounted() if open_waits else []
    ready = [wait for wait in open_waits if drive_waits.fires_on(wait, volumes)]
    closed = closed_chats({wait["session"] for wait in ready}, now)
    return [item(wait, wait["session"] in closed) for wait in ready]


def done(record, now):
    return not isinstance(drive_waits.wait_of(record["key"]), dict)


def late(record, now):
    """The chat's name and session, what is not done yet with the drive and the work, and whether the chat closed. A
    record that already went to the coordinator is not a closed chat's any more."""
    values = record["values"]
    for_coordinator = record["chat"] == due_work.COORDINATOR
    closed = not for_coordinator and values["session"] in closed_chats({values["session"]}, now)
    return {"chat": values["chat"], "session": values["session"], "closed": closed,
            "result": due_work.text_at(RESULT_TEXT, volume=values["volume"], work=values["work"])}

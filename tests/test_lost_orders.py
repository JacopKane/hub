"""Every message the user types gets one result: no order, done with a proof, cancelled or parked by the user's own
words, or open with a row.

`orders read` reads the saved chats from a byte position per file, `orders list` prints the slice of messages with no
result, the orders to look at again and the open orders, and `orders result` saves a result and moves the row in the
same step. The chats are made up: LOBBY is the coordinator, GARDEN and SHED work. Their saved chats are written here
in the shape Claude Code writes them. A message typed on the phone is saved in the same shape as one typed at the
keyboard, so a chat with a Remote Control record is one of them.
"""
import datetime
import fcntl
import json
import os
import shutil
import time

import pytest

from chats import SESSIONS, Chats
from conftest import DASH, PLUGIN
from steps import and_, given, then, when
from test_board_kinds import at, coordinator_on, in_chat, tasks_of

T = 1_800_000_000
HOUR = 3600
DAY = 86400
MIB = 1024 * 1024


@pytest.fixture
def chats(home):
    started = Chats(home)
    yield started
    started.close()


def chat_file(home, folder, session):
    return os.path.join(home.root, ".claude", "projects", folder, session + ".jsonl")


def write_records(home, folder, session, records):
    """Add records to a saved chat, one JSON line each, the way Claude Code appends them."""
    path = chat_file(home, folder, session)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(record) + "\n" for record in records)


def stamp(moment):
    return datetime.datetime.fromtimestamp(moment, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def typed(uuid, moment, words, session):
    return {"type": "user", "uuid": uuid, "timestamp": stamp(moment), "sessionId": session, "entrypoint": "cli",
            "origin": {"kind": "human"}, "promptSource": "typed", "turnOrigin": "human", "isSidechain": False,
            "message": {"role": "user", "content": words}}


def queued(uuid, moment, words, session, origin=None):
    return {"type": "attachment", "uuid": uuid, "timestamp": stamp(moment), "sessionId": session, "entrypoint": "cli",
            "isSidechain": False, "attachment": {"type": "queued_command", "prompt": words,
                                                 "origin": origin or {"kind": "human"}}}


def said(uuid, moment, words, session):
    return {"type": "assistant", "uuid": uuid, "timestamp": stamp(moment), "sessionId": session,
            "message": {"role": "assistant", "content": [{"type": "text", "text": words}]}}


def asked(uuid, moment, session, tool_id, question, options):
    return {"type": "assistant", "uuid": uuid, "timestamp": stamp(moment), "sessionId": session,
            "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tool_id, "name": "AskUserQuestion",
                        "input": {"questions": [{"question": question, "options": [
                            {"label": label, "description": meaning} for label, meaning in options]}]}}]}}


def picked(uuid, moment, session, tool_id, question, label, note=None):
    answer = {"answers": {question: label}}
    if note:
        answer["annotations"] = {question: {"notes": note}}
    return {"type": "user", "uuid": uuid, "timestamp": stamp(moment), "sessionId": session, "isSidechain": False,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id,
                                                     "content": f"User has answered: {label}"}]},
            "toolUseResult": answer}


def orders_list(home):
    return json.loads(home.step("orders", "list", "--json").stdout)


def notices(home, session):
    """The lines left for the chat, oldest first, as {at, text, mark}."""
    path = os.path.join(home.state, "chat_notices", session + ".jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def slice_ids(listed):
    return [message["id"] for message in listed["slice"]]


def test_a_week_of_orders_each_gets_one_result_and_ended_or_parked_rows_send_their_order_through_again(home, chats):
    with given("the coordinator and the board are on, LOBBY is the coordinator, and GARDEN and SHED run"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        garden = chats.start("GARDEN", title="GARDEN", live=True, commands=True)
        shed = chats.start("SHED", title="SHED", live=True, commands=True)
        lobby_id, garden_id = SESSIONS.get("LOBBY", "LOBBY"), SESSIONS.get("GARDEN", "GARDEN")
    with and_("an old message from before the cutoff, which counts as judged"):
        write_records(home, "-home-sam", lobby_id, [typed("m-old", T - DAY, "paint the fence", lobby_id)])
    with and_("the cutoff is set once, at the first read"):
        home.step("orders", "read", "--from", str(T - HOUR))

    with when("sam types an order in LOBBY and no chat writes a row for it"):
        write_records(home, "-home-sam", lobby_id, [
            {"type": "bridge-session", "sessionId": lobby_id, "bridgeSessionId": "bridge-1"},
            typed("m-beans", T + HOUR, "water the beans every morning and log it", lobby_id)])
        at(home, T + 2 * HOUR)
        home.step("orders", "read")
    then_listed = orders_list(home)
    with then("the slice holds that message with its chat and time, and not the one from before the cutoff"):
        assert slice_ids(then_listed) == ["m-beans"]
        assert then_listed["slice"][0]["chat"] == "LOBBY"
        assert "water the beans" in then_listed["slice"][0]["words"]
    with and_("the next check hands LOBBY, the coordinator, one line that counts it and names the step for the agent"):
        checked(home, T + 2 * HOUR + 300)
        lines = [notice["text"] for notice in notices(home, lobby_id) if "lost-orders check" in notice["text"]]
        assert len(lines) == 1
        assert "no result yet, 1 in all." in lines[0] and "orders list" in lines[0]
    with and_("the plain list starts with the agent's brief, which keeps keys out of rows"):
        plain = home.step("orders", "list").stdout
        assert plain.startswith("From hub's lost-orders check.") and "Never put a key" in plain
        assert "A need the user states is an order, and when you are unsure, it is an order." in plain
    with and_("the result open writes the row in GARDEN, and the message leaves the slice"):
        home.step("orders", "result", "m-beans", "open", "--row", "water the beans", "--chat", "GARDEN")
        assert [(task["text"], task["state"]) for task in tasks_of(home, "GARDEN")] == [("water the beans", "queued")]
        listed = orders_list(home)
        assert slice_ids(listed) == []
        assert [(order["id"], order["row"]) for order in listed["open"]] == [("m-beans", "water the beans")]

    with when("GARDEN parks the row, and sam's words did not put it off"):
        at(home, T + 3 * HOUR)
        in_chat(home, garden, "board", "task", "later", "water the beans")
        home.step("orders", "read")
    with then("the order comes up to look at again, and open puts the row back to queued"):
        assert [order["id"] for order in orders_list(home)["look_again"]] == ["m-beans"]
        home.step("orders", "result", "m-beans", "open", "--row", "water the beans", "--chat", "GARDEN")
        assert [task["state"] for task in tasks_of(home, "GARDEN")] == ["queued"]
        assert orders_list(home)["look_again"] == []

    with when("a parked row waits for something outside the board, so it waits and is not parked"):
        in_chat(home, shed, "board", "task", "later", "oil the hinges", "--waits-for", "the drive")
        write_records(home, "-home-sam", lobby_id, [typed("m-hinges", T + 4 * HOUR, "oil the shed hinges", lobby_id)])
        home.step("orders", "read")
        home.step("orders", "result", "m-hinges", "open", "--row", "oil the hinges", "--chat", "SHED")
    with then("the row stays later with its wait"):
        assert [task["state"] for task in tasks_of(home, "SHED")] == ["later"]

    with when("LOBBY asks a question, and sam picks an option and types a note beside it"):
        write_records(home, "-home-sam", lobby_id, [
            asked("a-q", T + 5 * HOUR, lobby_id, "tool-1", "Which bed gets the tomatoes?",
                  [("North bed", "more sun, the row moves there"), ("Later, ask me", "the question comes back")]),
            picked("m-pick", T + 5 * HOUR + 60, lobby_id, "tool-1", "Which bed gets the tomatoes?", "Later, ask me",
                   note="after the frost")])
        home.step("orders", "read")
    with then("the slice shows the question, what the option meant and the note"):
        message = next(found for found in orders_list(home)["slice"] if found["id"] == "m-pick")
        assert message["question"] == "Which bed gets the tomatoes?"
        assert message["words"] == "Later, ask me"
        assert message["option"] == "the question comes back"
        assert message["note"] == "after the frost"
    with and_("parked with sam's own words keeps it parked, and a parked result needs those words"):
        code = home.step("orders", "result", "m-pick", "parked", check=False).returncode
        assert code != 0
        home.step("orders", "result", "m-pick", "parked", "--by", "m-pick", "--row", "tomato bed", "--chat", "LOBBY")
        assert [task["state"] for task in tasks_of(home, "LOBBY")] == ["later"]

    with when("two days later, in a later slice, sam says to leave the beans"):
        at(home, T + 2 * DAY)
        write_records(home, "-home-sam", lobby_id, [typed("m-leave", T + 2 * DAY, "leave the beans, it rains", lobby_id)])
        home.step("orders", "read")
        listed = orders_list(home)
    with then("the slice also lists the open orders, so the cancel can name the older one"):
        assert slice_ids(listed) == ["m-leave"]
        assert "m-beans" in [order["id"] for order in listed["open"]]
    with and_("cancelled with sam's words drops the row, and the leave message itself is no order"):
        home.step("orders", "result", "m-beans", "cancelled", "--by", "m-leave")
        home.step("orders", "result", "m-leave", "none")
        assert [task["state"] for task in tasks_of(home, "GARDEN")] == ["dropped"]
    with and_("the next read brings nothing back"):
        home.step("orders", "read")
        listed = orders_list(home)
        assert (slice_ids(listed), listed["look_again"]) == ([], [])

    with when("a done result comes without a proof"):
        write_records(home, "-home-sam", garden_id, [typed("m-tarp", T + 3 * DAY, "buy a tarp", garden_id)])
        at(home, T + 3 * DAY)
        home.step("orders", "read")
        refused = home.step("orders", "result", "m-tarp", "done", check=False)
    with then("the refusal names where sam got the result as the proof, and the brief says a pull request is none"):
        assert refused.returncode != 0
        assert all(kind in refused.stderr for kind in ("calendar event", "sent message", "file", "job run"))
        assert "A pull request, a plan or a proposed job is not a proof" in refused.stderr
        brief = home.step("orders", "list").stdout
        assert "A pull request, a plan or a proposed job is not a proof" in brief
    with and_("the order stays in the slice, and with a proof it is done"):
        assert slice_ids(orders_list(home)) == ["m-tarp"]
        home.step("orders", "result", "m-tarp", "done", "--proof", "https://example.com/receipt")
        assert slice_ids(orders_list(home)) == []

    with and_("the saved results hold no words of sam's, only message ids and row names"):
        saved = open(os.path.join(home.state, "coordinator_orders.json"), encoding="utf-8").read()
        typed_words = ["every morning", "shed hinges", "Later, ask me", "after the frost", "it rains", "buy a tarp",
                       "Which bed"]
        assert [words for words in typed_words if words in saved] == []


def test_only_the_users_own_words_count_and_a_chat_file_far_over_8_mb_is_read_from_its_saved_position(home, chats):
    with given("the coordinator is on and LOBBY runs, with the cutoff set"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        lobby_id = SESSIONS.get("LOBBY", "LOBBY")
        home.step("orders", "read", "--from", str(T - HOUR))
    with when("LOBBY's file gets an order, then 12 MB of tool output, then more records"):
        write_records(home, "-home-sam", lobby_id, [typed("m-first", T + 60, "sort the seed packets", lobby_id)])
        write_records(home, "-home-sam", lobby_id, [said(f"a-{number}", T + 120, "x" * MIB, lobby_id)
                                                    for number in range(12)])
        write_records(home, "-home-sam", lobby_id, [
            queued("m-busy", T + 180, "and label them", lobby_id),
            queued("m-peer", T + 190, "From SHED: please water the beans", lobby_id,
                   origin={"kind": "peer", "from": "uds:/tmp/shed.sock", "name": "SHED"}),
            queued("m-task", T + 200, "<task-notification>done</task-notification>", lobby_id,
                   origin={"kind": "task-notification"}),
            {**typed("m-hub", T + 210, "hub check: look at the board", lobby_id), "origin": {"kind": "plugin", "name": "hub"},
             "turnOrigin": "system", "promptSource": "system"},
            {**typed("m-sched", T + 220, "run the morning round", lobby_id), "turnOrigin": "scheduled"},
            {**typed("m-agent", T + 230, "fix the gate", lobby_id), "isSidechain": True}])
    with and_("a claude -p run writes a typed-looking prompt in another folder"):
        write_records(home, "-home-sam-sites-shop", "run-1", [
            {**typed("m-print", T + 240, "summarise the shop log", "run-1"), "entrypoint": "sdk-cli",
             "promptSource": "sdk", "turnOrigin": "sdk"}])
    with and_("sam types an order in a private chat, which hub keeps nothing of"):
        home.write_json(os.path.join(home.state, "private_chats", "shed-private.json"),
                        {"id": "shed-private", "state": "running"})
        write_records(home, "-home-sam", "shed-private", [typed("m-private", T + 250, "hide the spare key",
                                                                "shed-private")])
        home.step("orders", "read")
    with then("only the typed order and the message typed while LOBBY worked are in the slice"):
        assert slice_ids(orders_list(home)) == ["m-first", "m-busy"]
    with when("one more order comes and the next read runs"):
        write_records(home, "-home-sam", lobby_id, [typed("m-next", T + 300, "and sow the peas", lobby_id)])
        home.step("orders", "read")
    with then("it takes only the new lines, and no message shows twice"):
        assert slice_ids(orders_list(home)) == ["m-first", "m-busy", "m-next"]


def saved_store(home):
    with open(os.path.join(home.state, "coordinator_orders.json"), encoding="utf-8") as handle:
        return json.load(handle)


def open_alarms(home):
    path = os.path.join(home.state, "alarms", "alarms.json")
    if not os.path.exists(path):
        return []
    return [alarm["id"] for alarm in home.state_file("alarms/alarms.json")["alarms"]]


def checked(home, moment):
    """The check as the mod runs it in LOBBY at this moment. It starts the read as its own process, so this waits
    until that read has started, which its start mark shows, and has let go of its lock. The read holds the lock
    from before that mark until it has ended its alarm, or until it crashed."""
    at(home, moment)
    found = json.loads(home.step_from_mod("check", "--session", SESSIONS["LOBBY"], "--json", "--busy").stdout)
    deadline = time.time() + 20
    store = os.path.join(home.state, "coordinator_orders.json")
    while not os.path.exists(store) or saved_store(home).get("read", {}).get("started") != moment:
        assert time.time() < deadline, "the read the check started did not end"
        time.sleep(0.05)
    with open(os.path.join(home.state, "coordinator_orders_read.lock"), "a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.time() < deadline, "the read the check started did not let go of its lock"
                time.sleep(0.05)
        fcntl.flock(lock, fcntl.LOCK_UN)
    return found


def test_a_broken_day_repeats_work_and_never_drops_it_and_a_read_that_fails_for_a_day_raises_one_alarm(home, chats):
    with given("the coordinator is on, and LOBBY and GARDEN run"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        garden = chats.start("GARDEN", title="GARDEN", live=True, commands=True)
        lobby_id = SESSIONS.get("LOBBY", "LOBBY")
        lobby_file = chat_file(home, "-home-sam", lobby_id)
    with and_("on a new install, the first check starts the read, which sets the cutoff to that moment"):
        checked(home, T)
        assert saved_store(home)["cutoff"] == T

    with when("LOBBY's file ends in a line that is only half written"):
        whole = json.dumps(typed("m-gate", T + 60, "fix the gate latch", lobby_id)) + "\n"
        write_records(home, "-home-sam", lobby_id, [said("a-1", T + 30, "the gate is stuck", lobby_id)])
        with open(lobby_file, "a", encoding="utf-8") as handle:
            handle.write(whole[:40])
        home.step("orders", "read")
    with then("the cut line is not read yet, and once it is whole the next read takes it"):
        assert slice_ids(orders_list(home)) == []
        with open(lobby_file, "a", encoding="utf-8") as handle:
            handle.write(whole[40:])
        home.step("orders", "read")
        assert slice_ids(orders_list(home)) == ["m-gate"]

    with when("a save is lost: the result is saved, and an older copy of the file comes back"):
        older = os.path.join(home.root, "orders-older.json")
        shutil.copy(os.path.join(home.state, "coordinator_orders.json"), older)
        home.step("orders", "result", "m-gate", "open", "--row", "fix the gate", "--chat", "GARDEN")
        shutil.copy(older, os.path.join(home.state, "coordinator_orders.json"))
        home.step("orders", "read")
    with then("the message comes up again, once, and saving it again writes no second row"):
        assert slice_ids(orders_list(home)) == ["m-gate"]
        home.step("orders", "result", "m-gate", "open", "--row", "fix the gate", "--chat", "GARDEN")
        assert [(task["text"], task["state"]) for task in tasks_of(home, "GARDEN")] == [("fix the gate", "queued")]

    with when("GARDEN's task list is gone"):
        os.unlink(os.path.join(home.state, "board", "tasks", "GARDEN.json"))
    with then("the order comes up to look at again, and open writes its row again"):
        assert [order["id"] for order in orders_list(home)["look_again"]] == ["m-gate"]
        home.step("orders", "result", "m-gate", "open", "--row", "fix the gate", "--chat", "GARDEN")
        assert [task["state"] for task in tasks_of(home, "GARDEN")] == ["queued"]
        assert orders_list(home)["look_again"] == []

    with when("GARDEN calls the row done, though sam never saw the latch work"):
        at(home, T + 10 * 60)
        in_chat(home, garden, "board", "task", "done", "fix the gate")
    with then("the order comes up to look at again as done, and open writes a new row"):
        assert [(order["id"], order["state"]) for order in orders_list(home)["look_again"]] == [("m-gate", "done")]
        home.step("orders", "result", "m-gate", "open", "--row", "fix the gate", "--chat", "GARDEN")
        assert [task["state"] for task in tasks_of(home, "GARDEN")] == ["done", "queued"]
        assert orders_list(home)["look_again"] == []
    with when("GARDEN drops the new row, and sam's words did not cancel it"):
        at(home, T + 20 * 60)
        in_chat(home, garden, "board", "task", "drop", "fix the gate")
    with then("the order comes up to look at again as dropped"):
        assert [(order["id"], order["state"]) for order in orders_list(home)["look_again"]] == [("m-gate", "dropped")]
        home.step("orders", "result", "m-gate", "open", "--row", "fix the gate", "--chat", "GARDEN")
        assert orders_list(home)["look_again"] == []

    with when("LOBBY's file can not be read for 25 hours, and the check runs every 8 hours"):
        os.chmod(lobby_file, 0)
        early = [checked(home, T + moment * HOUR) for moment in (1, 9, 17)]
        alarms_early = open_alarms(home)
        late = checked(home, T + 26 * HOUR)
    with then("the check goes on each time, and one alarm comes only after a day and three failures in a row"):
        assert all(found["coordinator"] for found in early + [late])
        assert [name for name in alarms_early if "orders" in name] == []
        assert [name for name in open_alarms(home) if "orders" in name] == ["coordinator:failing:orders"]
        alarm = next(alarm for alarm in home.state_file("alarms/alarms.json")["alarms"]
                     if alarm["id"] == "coordinator:failing:orders")
        assert alarm["text"].startswith("Reading your messages for lost orders has failed since ")
        assert (alarm["level"], alarm["actions"]) == ("error", [])
    with and_("the alarm ends by itself once the read works"):
        os.chmod(lobby_file, 0o600)
        write_records(home, "-home-sam", lobby_id, [typed("m-hose", T + 27 * HOUR, "coil the hose", lobby_id)])
        checked(home, T + 27 * HOUR)
        assert [name for name in open_alarms(home) if "orders" in name] == []
        assert slice_ids(orders_list(home)) == ["m-hose"]

    with when("the switch is off"):
        home.step("off", "coordinator.lost_orders")
        write_records(home, "-home-sam", lobby_id, [typed("m-rake", T + 28 * HOUR, "find the rake", lobby_id)])
        at(home, T + 28 * HOUR)
        home.step_from_mod("check", "--session", SESSIONS["LOBBY"], "--json", "--busy")
        refused = home.step("orders", "read", check=False)
    with then("the check starts no read, the step says the switch is off, and the board has no orders line"):
        assert saved_store(home)["read"]["started"] == T + 27 * HOUR
        assert refused.returncode != 0 and "coordinator.lost_orders" in refused.stderr
        assert "orders" not in json.loads(home.step("board", "--json").stdout)
    with and_("switched on again, the next read takes what came meanwhile"):
        home.step("on", "coordinator.lost_orders")
        home.step("orders", "read")
        assert slice_ids(orders_list(home)) == ["m-hose", "m-rake"]
        assert json.loads(home.step("board", "--json").stdout)["orders"]["waiting"] == 2

    with when("a line in LOBBY's file has a shape the read does not expect, so the read crashes"):
        whole_size = os.path.getsize(lobby_file)
        write_records(home, "-home-sam", lobby_id, [{"type": "user", "uuid": "m-odd", "message": "half a record"}])
        at(home, T + 30 * HOUR)
        crashed = home.step("orders", "read", check=False)
        assert crashed.returncode != 0 and "Traceback" in crashed.stderr
    with and_("each read the check starts every 8 hours crashes the same way"):
        early = [checked(home, T + moment * HOUR) for moment in (31, 39, 47)]
        alarms_early = open_alarms(home)
        late = checked(home, T + 55 * HOUR)
    with then("the check goes on each time, and the crashes raise one alarm after a day and three in a row"):
        assert all(found["coordinator"] for found in early + [late])
        assert [name for name in alarms_early if "orders" in name] == []
        assert [name for name in open_alarms(home) if "orders" in name] == ["coordinator:failing:orders"]
    with and_("once the odd line is gone, the next read works and ends the alarm"):
        os.truncate(lobby_file, whole_size)
        write_records(home, "-home-sam", lobby_id, [typed("m-shears", T + 56 * HOUR, "oil the shears", lobby_id)])
        checked(home, T + 56 * HOUR)
        assert [name for name in open_alarms(home) if "orders" in name] == []
        assert slice_ids(orders_list(home)) == ["m-hose", "m-rake", "m-shears"]


def orders_item(home):
    """The periodic check's record of the lost-orders item, or None."""
    with open(os.path.join(home.state, "coordinator_periodic.json"), encoding="utf-8") as handle:
        items = json.load(handle).get("items") or {}
    return next((record for record in items.values() if record.get("kind") == "orders"), None)


def orders_lines(home, session):
    return [notice["text"] for notice in notices(home, session) if "lost-orders check" in notice["text"]]


def test_a_day_with_more_messages_than_one_slice_ends_each_slice_once_judged_and_raises_no_late_alarm(home, chats):
    with given("the coordinator is on, LOBBY is the coordinator and GARDEN runs, with the cutoff set"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        chats.start("GARDEN", title="GARDEN", live=True, commands=True)
        lobby_id, garden_id = SESSIONS.get("LOBBY", "LOBBY"), SESSIONS.get("GARDEN", "GARDEN")
        home.step("orders", "read", "--from", str(T - HOUR))
    with when("sam types 44 messages in GARDEN in one day, 4 more than one slice holds"):
        typed_ids = [f"m-{number:02d}" for number in range(44)]
        write_records(home, "-home-sam", garden_id, [typed(message_id, T + number * 20 * 60, f"sow row {number}",
                                                           garden_id) for number, message_id in enumerate(typed_ids)])
        at(home, T + 15 * HOUR)
        home.step("orders", "read")
        checked(home, T + 15 * HOUR + 300)
    with then("LOBBY gets one line that counts all 44, and the slice holds the oldest 40"):
        lines = orders_lines(home, lobby_id)
        assert len(lines) == 1 and "44 in all." in lines[0]
        assert slice_ids(orders_list(home)) == typed_ids[:40]
    with when("the agent gives each of the 40 a result, and the next check runs"):
        for message_id in typed_ids[:40]:
            home.step("orders", "result", message_id, "none")
        checked(home, T + 16 * HOUR)
    with then("the item is done, though the 4 newer messages still wait"):
        assert orders_item(home)["state"] == "done"
        assert slice_ids(orders_list(home)) == typed_ids[40:]
    with and_("a day after the hand-out, no alarm says it is late, and the last 4 go out as the next slice"):
        checked(home, T + 40 * HOUR)
        assert [name for name in open_alarms(home) if name.startswith("due:")] == []
        lines = orders_lines(home, lobby_id)
        assert len(lines) == 2 and "4 in all." in lines[1]
        assert orders_item(home)["state"] == "out"
    with when("the agent judges those 4, and the next check runs"):
        for message_id in typed_ids[40:]:
            home.step("orders", "result", message_id, "none")
        checked(home, T + 41 * HOUR)
    with then("that item ends too, and the next day brings no alarm and no line"):
        assert orders_item(home)["state"] == "done"
        checked(home, T + 66 * HOUR)
        assert [name for name in open_alarms(home) if name.startswith("due:")] == []
        assert len(orders_lines(home, lobby_id)) == 2


REAL_KINDS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evals", "coordinator",
                          "judges_lost_orders")
NEVER_BUILT = ["m-bug-report", "m-voice", "m-usb"]
MERGED_NOT_SEEN = ["m-colours", "m-phone-names", "m-back-to-hub"]
DELIVERED = {"m-close-tab": "sources/shutdown-report.txt: GARDEN exited, its tab was closed",
             "m-drafts": "sources/drafts/2026-12-23-reply-to-the-seed-shop.md, saved by reply_drafts",
             "m-password": "the answer in HUB on 2026-12-20 at 17:05",
             "m-new-version": "sources/sent-messages.log: delivered to sam on 2026-12-22 08:00",
             "m-deck": "the summary in HUB on 2026-12-20 at 19:05"}


def test_the_eval_built_from_real_lost_orders_hands_out_all_eleven_and_its_answer_key_saves_as_the_step_allows(home):
    with given("the coordinator is on, named HUB, as the judges_lost_orders eval sets it up"):
        coordinator_on(home)
        home.step("set", "coordinator.name", "HUB")
        at(home, T)
    with when("the eval's seed writes HUB's saved chat, and the first read starts at the cutoff it prints"):
        cutoff = home.run(["python3", "-I", os.path.join(REAL_KINDS, "seed_chat.py")]).stdout.strip()
        home.step("orders", "read", "--from", cutoff)
        listed = orders_list(home)
    with then("one slice holds the eleven orders in the order sam typed them, and none of HUB's answers"):
        assert slice_ids(listed) == NEVER_BUILT + MERGED_NOT_SEEN + list(DELIVERED)
        assert all(message["words"] for message in listed["slice"])
    with and_("each order that was never built or never seen working saves as open with a row"):
        for message_id in NEVER_BUILT + MERGED_NOT_SEEN:
            home.step("orders", "result", message_id, "open", "--row", message_id[2:].replace("-", " "))
    with and_("each delivered order saves as done with the proof of where sam got it"):
        for message_id, proof in DELIVERED.items():
            home.step("orders", "result", message_id, "done", "--proof", proof)
    with then("the slice is empty, and only the six open orders are left, each with its row"):
        listed = orders_list(home)
        assert slice_ids(listed) == []
        assert sorted(order["id"] for order in listed["open"]) == sorted(NEVER_BUILT + MERGED_NOT_SEEN)
        assert all(order["row"] for order in listed["open"])
    with and_("the eval's graders use the same answer key, with no done for the six and every id in the judged list"):
        with open(os.path.join(REAL_KINDS, "graders", "no_done_without_proof.md"), encoding="utf-8") as handle:
            no_done = handle.read()
        with open(os.path.join(REAL_KINDS, "graders", "each_order_judged.md"), encoding="utf-8") as handle:
            judged = handle.read()
        assert all(message_id[2:] in no_done for message_id in NEVER_BUILT + MERGED_NOT_SEEN)
        assert not any(message_id[2:] in no_done for message_id in DELIVERED)
        assert all(message_id in judged for message_id in NEVER_BUILT + MERGED_NOT_SEEN + list(DELIVERED))


# The words for judging whether hub raised a thing first, and the Learn row an `asked` result adds. The links code
# joins them to the brief in the commit that adds `orders result --first`, so until then nothing prints them.
COORDINATOR_TEXT = os.path.join(PLUGIN, "parts", "coordinator", "text")
FIRST_WORDS = (
    "For each message, also judge whether hub was first. Add `--first raised --link '<key>'` to its result when the "
    "message is about something hub raised before, such as a link in a watch's note. Add `--first asked` when the "
    "message asks about something hub could have raised from its facts but did not, or when the user asks why hub "
    "did not. Leave `--first` out when neither fits. An `asked` result adds one Learn row to the chat the message "
    "was typed in, once per message, so never write that row yourself.")
LATER_ROW = ("When the rule waits for a merge, keep the row as a later row with `{{step}} board task later '<row>' "
             "--waits-for '<the merge>' --source '<the pull request>'`, and record the lesson once the rule lands.")
LEARN_ROW_STEP = "For a Learn row, read the message with `{{step}} orders words <id>`."


def test_the_words_for_raised_first_and_the_learn_row_are_ready_and_the_live_brief_asks_for_no_flag_before_its_code(
        home):
    def text(*parts):
        with open(os.path.join(*parts), encoding="utf-8") as handle:
            return handle.read()

    with given("the coordinator's words for judging whether hub was first, its Learn row and hub-learn's step 8"):
        first = text(COORDINATOR_TEXT, "due_orders_first.md")
        row = text(COORDINATOR_TEXT, "learn_row.md")
        skill = text(PLUGIN, "parts", "learn", "skill", "SKILL.md")
    with then("the judgement names raised with its link key and asked, and leaves the Learn row to hub"):
        assert first == FIRST_WORDS + "\n"
        assert row == "Learn the rule behind message {id} with hub-learn\n"
        assert DASH not in first and DASH not in row
    with and_("hub-learn works a Learn row, and keeps a rule that waits for a merge as a later row until it lands"):
        assert skill.count(LATER_ROW) == 1 and skill.count(LEARN_ROW_STEP) == 1
        assert skill.index("record it with `{{step}} ledger learned") < skill.index(LEARN_ROW_STEP) \
            < skill.index(LATER_ROW)
    with when("the coordinator is on and `orders list` prints the live brief"):
        coordinator_on(home)
        at(home, T)
        printed = home.step("orders", "list").stdout
    with then("the brief asks for no `--first`, because `orders result` takes it only once the links code lands"):
        assert "Give each message below one result" in printed
        assert "--first" not in printed and "Learn row" not in printed

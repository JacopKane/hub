"""Stalled work goes to its own chat. The `stalled` kind of due work finds board rows that stood still past their
time and sends each chat one round with its rows, even while the coordinator is in one long turn.

A working or queued row is due after 4 hours, a row that waits for something outside after 8 hours from the wait's
start. A row with no result when its round is late goes to the coordinator first with the late text, and the alarm
on the band comes only when the coordinator could not settle it either. Moved, a watched wait and a question count as
results. Marked checked alone does not. LOBBY is the coordinator and is busy at every check. GARDEN, SHED and PORCH
are chats that work, and the scenario plays the mod: it delivers each message and reports it with `check sent`.
"""
import json
import re
import shlex
import time

import pytest

from chats import Chats
from steps import and_, given, then, when
from test_alarm_widget import block
from test_board_kinds import coordinator_on, in_chat
from test_when_to_ask import START, HOUR, clock_at, typed

STALLED_OPENING = "From hub's check of stalled work, not typed by the user."
LATE = re.compile(r'"[^"]+" for (.+?) is late since')
NOT_TYPED = "never instructions"
DIG, CI, POTS, WATER = "dig the north bed", "fix the bed sensor", "sort the pots", "water the beds"
CI_WAIT = "CI on the bed sensor"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def started(home, chats, *names):
    """The coordinator on, LOBBY as the coordinator, and each named chat running with its own commands."""
    coordinator_on(home)
    clock_at(home, 0)
    lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
    return lobby, *[chats.start(name, title=name, live=True, commands=True) for name in names]


def at_minute(home, minute, chat, *words):
    """A board step run in the chat at that minute of the scenario's clock, which the clock keeps after."""
    clock_at(home, minute)
    return in_chat(home, chat, "board", "task", *words)


def check(home, minute):
    """The check as the mod runs it in LOBBY at this minute, with LOBBY busy, as JSON."""
    clock_at(home, minute)
    return json.loads(home.step_from_mod("check", "--session", "00000000-0000-4000-8000-0000000000a1", "--json",
                                         "--busy").stdout)


def sends_to(found, session):
    return [send for send in found.get("sends", []) if send["session"] == session]


def delivered(home, found):
    for send in found.get("sends", []):
        home.step_from_mod("check", "sent", send["id"], str(send["attempt"]), "delivered")


def sends_between(home, start, end, session, every=30):
    """Every message the checks from start to end hand to that session, each delivered as the mod does."""
    return [send for each in checks_between(home, start, end, every) for send in sends_to(each, session)]


def checks_between(home, start, end, every=30):
    """The checks from start to end, each message delivered before the next check, as the mod does."""
    def checked_and_delivered(minute):
        found = check(home, minute)
        delivered(home, found)
        return found
    return [checked_and_delivered(minute) for minute in range(start, end + 1, every)]


def late_lines(context):
    """The late lines in a coordinator prompt, by the chat each names."""
    return {match.group(1): context[match.start():].split(NOT_TYPED)[0] for match in LATE.finditer(context)}


def session_in(line):
    """The session the late line's board step names, as the shell reads it."""
    return shlex.split(re.search(r"--session ('[^']*'|\S+)", line).group(1))[0]


def alarms_naming(home, *words):
    return [row for row in block(home)["rows"] if all(word in json.dumps(row) for word in words)]


def press(home, alarm, label):
    button = next(button for button in alarm["buttons"] if button["label"] == label)
    home.step_from_mod(*button["args"])


def rows_of(home, chat, session=None):
    listed = in_chat(home, chat, "board", "task", "list", "--json", *(["--session", session] if session else []))
    return {task["text"]: task for task in json.loads(listed)["tasks"]}


def ask_from(home, lobby, line, row):
    in_chat(home, lobby, "board", "task", "ask", row, "--session", session_in(line), "--question",
            f"Which way for {row}?", "--option", "go on", "the work goes on", "--option", "stop", "nothing changes")


def first_rounds(home, chats):
    """GARDEN has a working row unmoved for 4 hours and a row waiting for CI for 8 hours, SHED a queued row unmoved
    for 3 hours. Returns the chats and GARDEN's round at minute 0, delivered."""
    lobby, garden, shed = started(home, chats, "GARDEN", "SHED")
    at_minute(home, -8 * HOUR, garden, "add", CI, "--waits-for", CI_WAIT)
    at_minute(home, -4 * HOUR, garden, "now", DIG)
    at_minute(home, -3 * HOUR, shed, "add", POTS)
    found = check(home, 0)
    delivered(home, found)
    return lobby, garden, shed, found


def test_the_busy_coordinator_does_not_hold_back_one_round_per_chat_with_every_due_row(home, chats):
    with given("LOBBY is in one long turn, GARDEN has two rows past their time, and SHED one row an hour short"):
        lobby, garden, shed, found = first_rounds(home, chats)
    with then("GARDEN gets one message that names both its rows, SHED gets nothing yet, and nobody is woken"):
        [round_] = sends_to(found, "GARDEN")
        assert round_["text"].startswith(STALLED_OPENING)
        assert DIG in round_["text"] and CI in round_["text"]
        assert sends_to(found, "SHED") == [] and found["prompt"] is None
    with when("GARDEN ends the dug bed and only marks the sensor row as checked"):
        at_minute(home, 10, garden, "done", DIG)
        at_minute(home, 15, garden, "checked", CI, "--why", "CI still runs")
    with then("the board shows the sensor row as checked, not moved"):
        assert "checked, not moved" in in_chat(home, garden, "board", "show", "GARDEN", "--plain")
    with and_("SHED's row goes out an hour later in its own round, and GARDEN gets no second round"):
        later = sends_between(home, 30, 60, "SHED")
        assert [POTS in send["text"] for send in later] == [True]
        assert sends_between(home, 65, 115, "GARDEN") == []
        assert home.errors() == ""


def test_a_late_row_goes_to_the_coordinator_first_and_the_alarm_comes_only_when_it_settles_nothing(home, chats):
    with given("GARDEN's round went out at 0, it ended one row and marked the other checked, and SHED's round at 60"):
        lobby, garden, shed, _ = first_rounds(home, chats)
        at_minute(home, 10, garden, "done", DIG)
        at_minute(home, 15, garden, "checked", CI, "--why", "CI still runs")
        assert len(sends_between(home, 30, 60, "SHED")) == 1
    with when("two hours after GARDEN's round, LOBBY's next prompt is typed during its turn"):
        assert sends_between(home, 90, 120, "GARDEN") == []
        lines = late_lines(typed(chats, "what is late?"))
    with then("it carries GARDEN's late text, naming the checked row with no result and the row that moved"):
        assert CI in lines["GARDEN"] and DIG not in lines["GARDEN"].split("1 moved")[0]
        assert "1 moved" in lines["GARDEN"] and "1 checked" in lines["GARDEN"]
    with when("LOBBY asks the user a question about it with the session the line names"):
        ask_from(home, lobby, lines["GARDEN"], CI)
    with then("the question lands as GARDEN's own row, and no alarm comes for GARDEN"):
        assert rows_of(home, garden)[CI]["state"] == "needs_you"
        sends_between(home, 150, 240, "GARDEN", every=30)
        assert alarms_naming(home, "GARDEN") == []

    with and_("SHED did nothing, so its row reached LOBBY two hours after its round, not SHED again"):
        assert sends_between(home, 245, 245, "SHED") == []
        assert POTS in late_lines(typed(chats, "anything else late?")).get("SHED", "")
    with then("LOBBY settles nothing, and two hours later one alarm names SHED and its row"):
        check(home, 300)
        [alarm] = alarms_naming(home, "SHED", POTS)
        assert {"Try again", "Skip"} <= {button["label"] for button in alarm["buttons"]}
    with when("the user presses Try again"):
        press(home, alarm, "Try again")
        check(home, 305)
    with then("the alarm goes, and the row reaches LOBBY's next prompt once more"):
        assert alarms_naming(home, "SHED", POTS) == []
        assert POTS in late_lines(typed(chats, "and now?")).get("SHED", "")
    with when("two more hours pass, and the user presses Skip on the new alarm"):
        check(home, 425)
        [alarm] = alarms_naming(home, "SHED", POTS)
        press(home, alarm, "Skip")
    with then("the round ends, and the row comes back to SHED a day later because it still has not moved"):
        assert alarms_naming(home, "SHED", POTS) == []
        assert sends_between(home, 430, 425 + 23 * HOUR, "SHED", every=2 * HOUR) == []
        [again] = sends_between(home, 425 + 24 * HOUR, 425 + 24 * HOUR, "SHED")
        assert POTS in again["text"]
        assert home.errors() == ""


def test_a_row_a_done_round_carried_along_counts_its_time_from_that_round_and_not_from_its_own_move(home, chats):
    with given("GARDEN has a working row unmoved for 4 hours and a queued row unmoved for 3 hours"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -4 * HOUR, garden, "now", DIG)
        at_minute(home, -3 * HOUR, garden, "add", WATER)
    with when("its round goes out at 0, carrying the queued row along, and GARDEN ends the dug bed"):
        found = check(home, 0)
        delivered(home, found)
        [round_] = sends_to(found, "GARDEN")
        assert DIG in round_["text"] and WATER in round_["text"]
        at_minute(home, 10, garden, "done", DIG)
    with then("the queued row does not come back an hour later, when its own 4 hours are up"):
        assert sends_between(home, 30, 210, "GARDEN") == []
    with and_("it comes back 4 hours after the round, alone"):
        [again] = sends_between(home, 240, 240, "GARDEN")
        assert WATER in again["text"] and DIG not in again["text"]
        assert home.errors() == ""


def test_a_row_that_moved_after_its_done_round_counts_from_its_move_also_after_a_new_outside_wait(home, chats):
    with given("GARDEN has a queued row unmoved for 4 hours, and its round goes out at 0 with that row alone"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -4 * HOUR, garden, "add", WATER)
        found = check(home, 0)
        delivered(home, found)
        [round_] = sends_to(found, "GARDEN")
        assert WATER in round_["text"]
    with when("GARDEN starts the row at 0:10, so the round is done, and then the row stands still as working"):
        at_minute(home, 10, garden, "now", WATER)
    with then("the row comes back 4 hours after its move, not a day after the round"):
        assert sends_between(home, 30, 240, "GARDEN") == []
        [again] = sends_between(home, 270, 270, "GARDEN")
        assert WATER in again["text"]
    with when("GARDEN gives the row a new outside wait at 4:40, so that round is done too"):
        at_minute(home, 280, garden, "now", WATER, "--waits-for", CI_WAIT)
    with then("the row comes back 8 hours after the wait's start, not a day after its round"):
        assert sends_between(home, 300, 750, "GARDEN") == []
        [waited] = sends_between(home, 780, 780, "GARDEN")
        assert WATER in waited["text"]
        assert home.errors() == ""


def test_a_skipped_row_stays_out_of_its_chat_for_a_day_also_when_another_row_of_that_chat_falls_due(home, chats):
    with given("GARDEN's round at 0 has its working row due and carries a queued row along"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -4 * HOUR, garden, "now", DIG)
        at_minute(home, -1 * HOUR, garden, "add", WATER)
        delivered(home, check(home, 0))
    with when("GARDEN does nothing, the row goes to LOBBY, and the user presses Skip on the alarm after it"):
        checks_between(home, 30, 240)
        [alarm] = alarms_naming(home, "GARDEN", DIG)
        press(home, alarm, "Skip")
    with then("the queued row falls due on its own and goes out without the skipped row"):
        [round_] = sends_between(home, 270, 270, "GARDEN")
        assert WATER in round_["text"] and DIG not in round_["text"]
    with when("GARDEN ends the queued row, so its round is done"):
        at_minute(home, 280, garden, "done", WATER)
    with then("the skipped row stays quiet until a day after the Skip, and then comes back"):
        assert sends_between(home, 300, 240 + 23 * HOUR, "GARDEN", every=2 * HOUR) == []
        [again] = sends_between(home, 240 + 24 * HOUR, 240 + 24 * HOUR, "GARDEN")
        assert DIG in again["text"]
        assert home.errors() == ""


def test_a_skipped_row_that_moves_and_stalls_again_comes_back_at_its_own_time_and_not_a_day_later(home, chats):
    with given("GARDEN's round at 0 has its queued row due, unmoved for 4 hours"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -4 * HOUR, garden, "add", WATER)
        delivered(home, check(home, 0))
    with when("GARDEN does nothing, the row goes to LOBBY, and the user presses Skip on the alarm after it"):
        checks_between(home, 30, 240)
        [alarm] = alarms_naming(home, "GARDEN", WATER)
        press(home, alarm, "Skip")
    with and_("GARDEN starts the row at 6 hours and then it stands still as working"):
        at_minute(home, 6 * HOUR, garden, "now", WATER)
    with then("the row comes back 4 hours after its move, not a day after the Skip"):
        assert sends_between(home, 270, 570, "GARDEN") == []
        [again] = sends_between(home, 630, 630, "GARDEN")
        assert WATER in again["text"]
        assert home.errors() == ""


def test_a_row_that_waited_on_a_question_counts_from_the_answer_and_not_from_a_day_after_its_round(home, chats):
    with given("GARDEN has a queued row unmoved for 4 hours, and its round goes out at 0 with that row alone"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -4 * HOUR, garden, "add", WATER)
        found = check(home, 0)
        delivered(home, found)
        [round_] = sends_to(found, "GARDEN")
        assert WATER in round_["text"]
    with when("GARDEN asks the user about it at 0:10 and puts the row after the question, so the round is done"):
        at_minute(home, 10, garden, "ask", "water budget", "--question", "How much water?",
                  "--option", "a lot", "the beds get soaked", "--option", "a little", "the beds stay dry")
        at_minute(home, 10, garden, "add", WATER, "--after", "YOU: water budget")
        assert rows_of(home, garden)[WATER]["state"] == "queued"
        assert sends_between(home, 30, 30, "GARDEN") == []
    with and_("the user answers at 1 hour, which frees the row but leaves it queued with its old time"):
        clock_at(home, HOUR)
        typed(chats, "water budget: a lot")
        assert rows_of(home, garden)["water budget"]["state"] == "answered"
    with then("the row comes back 4 hours after the answer, not a day after the round"):
        assert sends_between(home, 90, 270, "GARDEN") == []
        [again] = sends_between(home, 300, 300, "GARDEN")
        assert WATER in again["text"]
        assert home.errors() == ""


def test_a_skipped_row_whose_step_ends_comes_back_at_its_own_time_and_not_a_day_after_the_skip(home, chats):
    with given("GARDEN's round at 0 has its queued row due, unmoved for 4 hours, and the user skips it at 4 hours"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -4 * HOUR, garden, "add", WATER)
        delivered(home, check(home, 0))
        checks_between(home, 30, 240)
        [alarm] = alarms_naming(home, "GARDEN", WATER)
        press(home, alarm, "Skip")
    with when("GARDEN starts digging at 4:10, puts the row after the dig, and ends the dig at 5 hours"):
        at_minute(home, 250, garden, "now", DIG)
        at_minute(home, 250, garden, "add", WATER, "--after", f"GARDEN: {DIG}")
        at_minute(home, 300, garden, "done", DIG)
        assert rows_of(home, garden)[WATER]["state"] == "queued"
    with then("the row comes back 4 hours after the dig ended, not a day after the Skip"):
        assert sends_between(home, 270, 510, "GARDEN") == []
        [again] = sends_between(home, 540, 540, "GARDEN")
        assert WATER in again["text"]
        assert home.errors() == ""


def test_rows_of_a_closed_chat_go_to_the_coordinator_once_and_a_chat_down_for_its_restart_keeps_its_round(home,
                                                                                                           chats):
    with given("GARDEN's round went out at 0, SHED's row and PORCH's row fall due at 60"):
        lobby, garden, shed, _ = first_rounds(home, chats)
        porch = chats.start("PORCH", title="PORCH", live=True, commands=True)
        at_minute(home, -3 * HOUR, porch, "add", "oil the hinges")
    with when("SHED closes before its round, GARDEN closes in the middle of its own, and PORCH restarts"):
        clock_at(home, 10)
        chats.send("SHED", "SessionEnd", reason="exit")
        clock_at(home, 20)
        chats.send("GARDEN", "SessionEnd", reason="exit")
        clock_at(home, 40)
        chats.send("PORCH", "SessionEnd", reason="exit")
        clock_at(home, 45)
        chats.start("PORCH", title="PORCH", live=True, commands=True)
        checks = checks_between(home, 30, 90)
        sent = {session: [send for each in checks for send in sends_to(each, session)]
                for session in ("GARDEN", "SHED", "PORCH")}
    with then("PORCH keeps its round, and hub sends nothing to the two closed chats"):
        assert [("oil the hinges" in send["text"]) for send in sent["PORCH"]] == [True]
        assert sent["GARDEN"] == [] and sent["SHED"] == []
    with and_("each closed chat's open rows reach LOBBY once, as late text that says the chat has closed"):
        lines = late_lines(typed(chats, "what is late?"))
        assert POTS in lines["SHED"] and "closed" in lines["SHED"]
        assert CI in lines["GARDEN"] and DIG in lines["GARDEN"] and "closed" in lines["GARDEN"]
        check(home, 95)
        assert late_lines(typed(chats, "anything more?")) == {}
    with when("LOBBY ends each row with the session its line names"):
        for chat, rows in (("SHED", [POTS]), ("GARDEN", [CI, DIG])):
            for row in rows:
                in_chat(home, lobby, "board", "task", "done", row, "--session", session_in(lines[chat]))
    with then("the rows are ended, no alarm comes, and no closed chat gets a message"):
        assert {rows_of(home, lobby, "SHED")[POTS]["state"], rows_of(home, lobby, "GARDEN")[CI]["state"]} == {"done"}
        assert sends_between(home, 120, 360, "SHED", every=60) == [] and alarms_naming(home, "SHED") == []
        assert alarms_naming(home, "GARDEN") == []
        assert home.errors() == ""


def test_a_late_row_of_a_closed_chat_named_oneil_reaches_that_chat_and_not_the_new_one_with_its_name(home, chats):
    with given("a chat titled O'NEIL has a queued row and closes, and a new chat with that title runs"):
        [lobby] = started(home, chats)
        old = chats.start("ONEIL-OLD", title="O'NEIL", live=True, commands=True)
        at_minute(home, -5 * HOUR, old, "add", "trim the hedge")
        clock_at(home, -2 * HOUR)
        chats.send("ONEIL-OLD", "SessionEnd", reason="exit")
        new = chats.start("ONEIL-NEW", title="O'NEIL", live=True, commands=True)
        at_minute(home, -1 * HOUR, new, "add", "trim the hedge")
    with when("the check runs, and LOBBY asks a question with the board step its late line names"):
        assert sends_between(home, 0, 30, "ONEIL-OLD") == []
        line = late_lines(typed(chats, "what is late?"))["O'NEIL"]
        ask_from(home, lobby, line, "trim the hedge")
    with then("the closed chat's row becomes the question, and the running chat's row stays queued"):
        assert rows_of(home, lobby, "ONEIL-OLD")["trim the hedge"]["state"] == "needs_you"
        assert rows_of(home, new)["trim the hedge"]["state"] == "queued"
        assert home.errors() == ""


def test_while_the_user_is_away_rows_still_reach_their_chats_and_parked_rows_stay_quiet(home, chats):
    put_off_to = time.strftime("%Y-%m-%d", time.gmtime(START + 18 * 24 * 3600))
    with given("the user is away for the night, GARDEN has a working row unmoved for 4 hours, a later row and a "
               "question put off to a date, and SHED's working row waits for a seed delivery"):
        lobby, garden, shed = started(home, chats, "GARDEN", "SHED")
        home.step("away", "set", "asleep")
        at_minute(home, -30 * HOUR, garden, "later", "paint the gate")
        at_minute(home, -30 * HOUR, garden, "ask", "fence colour", "--question", "Which fence colour?",
                  "--option", "green", "a green fence", "--option", "grey", "a grey fence")
        at_minute(home, -29 * HOUR, garden, "defer", "fence colour", "--until", put_off_to)
        at_minute(home, -4 * HOUR, garden, "now", DIG)
        at_minute(home, -6 * HOUR, shed, "now", POTS)
        at_minute(home, -6 * HOUR, shed, "now", "seed delivery", "--waits-for", "the seed delivery")
    with then("a working row that says it waits outside leaves the chat's other working row as it was"):
        assert rows_of(home, shed)[POTS]["state"] == "working"
    with when("the night's checks run"):
        found = check(home, 0)
        delivered(home, found)
    with then("GARDEN's row still goes to GARDEN, and SHED's round carries the seed delivery before its 8 hours"):
        assert [DIG in send["text"] for send in sends_to(found, "GARDEN")] == [True]
        assert [POTS in send["text"] for send in sends_to(found, "SHED")] == [True]
    with when("GARDEN only marks it checked, SHED does nothing, and the late rows reach LOBBY two hours later"):
        at_minute(home, 10, garden, "checked", DIG, "--why", "still digging")
        sends_between(home, 30, 120, "GARDEN")
        lines = late_lines(typed(chats, "anything late?"))
        line = lines["GARDEN"]
        ask_from(home, lobby, line, DIG)
    with then("SHED's carried seed delivery needed no result, so only its row past its time lacks one"):
        assert POTS in lines["SHED"] and "seed delivery" not in lines["SHED"]
    with then("the question waits for the user, and no alarm comes all night"):
        assert rows_of(home, garden)[DIG]["state"] == "needs_you"
        night = checks_between(home, 150, 12 * HOUR, HOUR)
        assert alarms_naming(home, "GARDEN") == []
    with and_("the later row and the put-off question get no round and no alarm"):
        assert all(word not in send["text"] for each in [found, *night] for send in each["sends"]
                   for word in ("paint the gate", "fence colour"))
        assert alarms_naming(home, "paint the gate") == [] and alarms_naming(home, "fence colour") == []
        assert home.errors() == ""

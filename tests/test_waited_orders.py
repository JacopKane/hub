"""An order somebody waits for moves one hour at each step. When the coordinator marks a board row with --waited, the
row goes to its chat after it stood still 1 hour, to the coordinator 1 hour later, and to the band as one alarm 1 hour
after that. Other rows keep their 4 hours, and a round for a marked row never restarts the clock of the rows it
carries along. LOBBY is the coordinator and is busy at every check. GARDEN and SHED are chats that work, and the
scenario plays the mod, as tests/test_stalled_work.py does.
"""
import time

import pytest

from chats import Chats
from steps import and_, given, then, when
from test_stalled_work import (alarms_naming, at_minute, check, checks_between, delivered, late_lines, press, rows_of,
                               sends_between, sends_to, started)
from test_when_to_ask import START, HOUR, typed

SEED, DIG, WATER, POTS = "seed order", "dig the north bed", "water the beds", "sort the pots"
TRAYS = "label the seed trays"
MERGE = "merge the base branch"
WAITED = "somebody waits for it"
CI_WAIT = "CI on the bed sensor"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def sent_at(checks, minutes, session):
    """[(minute, message)] for each message the checks at those minutes handed to that session."""
    return [(minute, send) for minute, found in zip(minutes, checks) for send in sends_to(found, session)]


def test_an_order_somebody_waits_for_reaches_its_chat_after_an_hour_then_the_coordinator_then_the_alarm(home,
                                                                                                        chats):
    with given("GARDEN has a working row unmoved for 2 hours and a queued row unmoved for 3 hours"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -3 * HOUR, garden, "add", WATER)
        at_minute(home, -2 * HOUR, garden, "now", DIG)
    with when("LOBBY marks a new row of GARDEN's as an order somebody waits for"):
        at_minute(home, 0, lobby, "add", SEED, "--session", garden.session, "--waited")
    with then("the checks in the first hour send GARDEN nothing"):
        for minute in (5, 30, 55):
            found = check(home, minute)
            assert sends_to(found, "GARDEN") == []
            delivered(home, found)
    with when("the check runs an hour after the mark"):
        found = check(home, 60)
        delivered(home, found)
    with then("GARDEN gets one round with the order first, the queued row due at its own 4 hours, and the dig carried"):
        [round_] = sends_to(found, "GARDEN")
        text = round_["text"]
        assert f'"{SEED}" (1h, {WAITED})' in text
        assert text.index(SEED) < text.index(WATER) < text.index(DIG)
    with when("GARDEN does nothing for the next hour"):
        checks_between(home, 90, 115, every=25)
        before = late_lines(typed(chats, "anything late?"))
        found = check(home, 120)
        lines = late_lines(typed(chats, "and now?"))
    with then("LOBBY's late line comes an hour after the round, not two, and names both due rows but not the dig"):
        assert "GARDEN" not in before
        assert SEED in lines["GARDEN"] and WATER in lines["GARDEN"] and DIG not in lines["GARDEN"]
    with and_("one alarm names GARDEN and the order an hour after LOBBY got it, with Try again and Skip"):
        checks_between(home, 150, 175, every=25)
        assert alarms_naming(home, "GARDEN") == []
        check(home, 180)
        [alarm] = alarms_naming(home, "GARDEN", SEED)
        assert {"Try again", "Skip"} <= {button["label"] for button in alarm["buttons"]}
        assert home.errors() == ""


def test_a_waited_order_that_waits_for_ci_comes_after_its_own_setting_not_eight_hours_and_a_move_settles_it(home,
                                                                                                           chats):
    with given("the user sets the hour for orders somebody waits for to 2, and GARDEN marks a row that waits for CI"):
        lobby, garden = started(home, chats, "GARDEN")
        home.step("set", "coordinator.task_sweep.waited_hours", "2")
        at_minute(home, 0, garden, "add", SEED, "--waited", "--waits-for", CI_WAIT)
    with then("GARDEN gets nothing in the first 2 hours, and its round comes at 2 hours, not 8"):
        assert sends_between(home, 25, 115, "GARDEN") == []
        [round_] = sends_between(home, 120, 120, "GARDEN")
        assert SEED in round_["text"] and WAITED in round_["text"] and CI_WAIT in round_["text"]
    with when("GARDEN ends the order ten minutes later"):
        at_minute(home, 130, garden, "done", SEED)
    with then("LOBBY gets no late line, no alarm comes, and the row is done"):
        checks_between(home, 135, 255)
        assert late_lines(typed(chats, "anything late?")) == {}
        checks_between(home, 285, 360, every=25)
        assert alarms_naming(home, "GARDEN") == []
        assert rows_of(home, garden)[SEED]["state"] == "done"
        assert home.errors() == ""


def test_the_mark_stays_through_writes_moves_and_later_and_a_plain_row_keeps_its_own_time(home, chats):
    with given("GARDEN marks a new row as an order somebody waits for, and SHED adds a plain row"):
        lobby, garden, shed = started(home, chats, "GARDEN", "SHED")
        at_minute(home, 0, garden, "add", SEED, "--waited")
        at_minute(home, 0, shed, "add", POTS)
    with when("GARDEN parks an unrelated row, which writes its whole task list again"):
        at_minute(home, 10, garden, "later", TRAYS)
    with then("the order still carries the mark"):
        assert rows_of(home, garden)[SEED]["waited"] is True
    with when("GARDEN starts the order at 30 minutes"):
        at_minute(home, 30, garden, "now", SEED)
    with then("the mark stays, and the hour counts from the move"):
        assert rows_of(home, garden)[SEED]["state"] == "working" and rows_of(home, garden)[SEED]["waited"] is True
        found = check(home, 60)
        assert sends_to(found, "GARDEN") == [] and sends_to(found, "SHED") == []
        delivered(home, found)
        [round_] = sends_between(home, 90, 90, "GARDEN")
        assert SEED in round_["text"] and WAITED in round_["text"]
    with when("the user puts the order off, and GARDEN parks it and quotes the user's words"):
        at_minute(home, 100, garden, "later", SEED)
        at_minute(home, 100, garden, "checked", SEED, "--why", "the user said: 'after the frost'")
    with then("the parked order keeps the mark and goes quiet, with no round, late line or alarm"):
        assert rows_of(home, garden)[SEED]["state"] == "later" and rows_of(home, garden)[SEED]["waited"] is True
        minutes = list(range(120, 461, 20))
        checks = checks_between(home, 120, 460, every=20)
        assert [send for _, send in sent_at(checks, minutes, "GARDEN") if SEED in send["text"]] == []
        assert alarms_naming(home, SEED) == []
        lines = late_lines(typed(chats, "anything late?"))
        assert all(SEED not in line for line in lines.values())
    with and_("SHED's plain row went out at its own 4 hours, and reached LOBBY 2 hours after its round"):
        assert [minute for minute, _ in sent_at(checks, minutes, "SHED")] == [240]
        assert POTS in lines["SHED"]
        assert home.errors() == ""


def test_a_plain_row_still_comes_due_at_its_own_time_while_a_marked_row_goes_out_each_hour(home, chats):
    with given("GARDEN has a working row unmoved since 100 minutes ago, and LOBBY marks a new order for GARDEN"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -100, garden, "now", DIG)
        at_minute(home, 0, lobby, "add", SEED, "--session", garden.session, "--waited")
    with when("the check runs an hour later"):
        found = check(home, 60)
        delivered(home, found)
    with then("GARDEN's first round names the order and carries the dig row"):
        [first] = sends_to(found, "GARDEN")
        assert first["text"].index(SEED) < first["text"].index(DIG)
    with when("GARDEN answers with a new watched wait, and the next check counts the round as done"):
        at_minute(home, 65, garden, "add", SEED, "--waits-for", "the seed shop reply")
        found = check(home, 70)
        assert sends_to(found, "GARDEN") == []
    with then("the order goes out again an hour after its wait began, and the dig row is carried again"):
        assert sends_between(home, 95, 120, "GARDEN", every=25) == []
        [second] = sends_between(home, 125, 125, "GARDEN")
        assert SEED in second["text"] and DIG in second["text"]
    with when("GARDEN answers with another new wait, and the check at 135 counts that round as done"):
        at_minute(home, 130, garden, "add", SEED, "--waits-for", "the second seed shop reply")
        assert sends_between(home, 135, 135, "GARDEN") == []
    with then("the dig row comes due 4 hours after its own last move, and the order is carried along"):
        [third] = sends_between(home, 140, 140, "GARDEN")
        assert f'"{DIG}" (4h)' in third["text"]
        assert SEED in third["text"]
        assert home.errors() == ""


def test_a_row_whose_round_was_skipped_goes_out_at_the_next_check_once_hub_marks_it_without_a_move(home, chats):
    with given("GARDEN's queued row went out at 0, reached LOBBY, and the user pressed Skip on its alarm"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -4 * HOUR, garden, "add", WATER)
        delivered(home, check(home, 0))
        checks_between(home, 30, 240)
        [alarm] = alarms_naming(home, "GARDEN", WATER)
        press(home, alarm, "Skip")
    with then("the skipped row stays out of GARDEN's rounds"):
        assert sends_between(home, 245, 245, "GARDEN") == []
    with when("the user says somebody waits for it, and LOBBY marks the row"):
        at_minute(home, 250, lobby, "add", WATER, "--session", garden.session, "--waited")
    with then("the mark does not move the row"):
        row = rows_of(home, garden)[WATER]
        assert row["waited"] is True and row["state"] == "queued" and row["time"] == START - 4 * HOUR * 60
    with and_("the row goes to GARDEN at the next check, as one somebody waits for"):
        [round_] = sends_between(home, 255, 255, "GARDEN")
        assert WATER in round_["text"] and WAITED in round_["text"]
        assert home.errors() == ""


def test_an_order_its_chat_parks_or_holds_for_a_merge_by_its_own_choice_comes_back_until_the_users_words_are_quoted(
        home, chats):
    later_day = time.strftime("%Y-%m-%d", time.localtime(START + 3 * 86400))
    with given("LOBBY marks two orders of GARDEN's as ones somebody waits for, and SHED has the base branch to merge"):
        lobby, garden, shed = started(home, chats, "GARDEN", "SHED")
        at_minute(home, 0, shed, "add", MERGE)
        at_minute(home, 0, lobby, "add", SEED, "--session", garden.session, "--waited")
        at_minute(home, 0, lobby, "add", TRAYS, "--session", garden.session, "--waited")
    with when("GARDEN, by its own choice, gives the seed order a later day and holds the trays until the merge"):
        at_minute(home, 10, garden, "later", SEED, "--due", later_day)
        at_minute(home, 10, garden, "add", TRAYS, "--after", f"SHED: {MERGE}")
    with and_("GARDEN parks a plain row and holds a third order on a question to the user"):
        at_minute(home, 10, garden, "later", POTS)
        at_minute(home, 10, garden, "ask", "frost date", "--question", "When is the last frost?", "--option",
                  "date given", "the beds get water", "--option", "no date yet", "the beds wait")
        at_minute(home, 10, garden, "add", WATER, "--waited", "--after", "YOU: frost date")
    with then("the checks in the first hour after the put-off send GARDEN nothing"):
        assert sends_between(home, 15, 65, "GARDEN", every=25) == []
    with when("the check runs an hour after the put-off"):
        found = check(home, 70)
        delivered(home, found)
    with then("GARDEN gets one round with both put-off orders, each marked as one somebody waits for"):
        [round_] = sends_to(found, "GARDEN")
        assert f'"{SEED}" (1h, put off, {WAITED})' in round_["text"]
        assert f'"{TRAYS}" (1h, put off, {WAITED})' in round_["text"]
    with and_("the plain parked row and the order that waits on the user's answer stay out of it"):
        assert POTS not in round_["text"] and WATER not in round_["text"]
    with when("GARDEN does nothing for the next hour"):
        checks_between(home, 95, 130, every=35)
        lines = late_lines(typed(chats, "anything late?"))
    with then("LOBBY's late line an hour after the round names both orders"):
        assert SEED in lines["GARDEN"] and TRAYS in lines["GARDEN"]
    with when("the user says the seeds wait for the frost, and GARDEN quotes them and starts the trays stacked"):
        at_minute(home, 140, garden, "checked", SEED, "--why", "the user said: 'the seeds wait for the frost'")
        at_minute(home, 140, garden, "now", TRAYS)
    with then("no alarm names either order, and no later round does, while the seeds stay parked with their day"):
        checks = checks_between(home, 145, 400, every=25)
        assert rows_of(home, garden)[TRAYS]["state"] == "working"
        assert alarms_naming(home, SEED) == [] and alarms_naming(home, TRAYS) == []
        sent = [send["text"] for found in checks for send in sends_to(found, "GARDEN")]
        assert [text for text in sent if SEED in text or TRAYS in text] == []
        seed = rows_of(home, garden)[SEED]
        assert seed["state"] == "later" and seed["due"] == later_day and seed["waited"] is True
        assert home.errors() == ""

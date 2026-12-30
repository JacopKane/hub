"""A finished PR that cannot merge climbs to the coordinator and the band, and each step names why. Its chat marks
the row with --waited and a wait that starts with "merge:", as the own_repos text asks. The check then brings the
row to its chat after 1 hour. The chat keeps the wait and marks it checked, which is no result, so the round reaches
the coordinator 1 hour later and the band alarm 1 hour after that. LOBBY is the coordinator and is busy at every
check. GARDEN is a chat that works, and the scenario plays the mod, as tests/test_stalled_work.py does.
"""
import pytest

from chats import Chats
from steps import and_, given, then, when
from test_stalled_work import alarms_naming, at_minute, check, checks_between, delivered, late_lines, sends_to, started
from test_when_to_ask import HOUR, typed

MERGE_ROW, DIG = "merge the seed tray PR", "dig the north bed"
REASON = "merge: waits for the user's yes, because it loosens a check on the seed tray script"  # past 60 characters
SHOWN = REASON[:59] + "…"  # as the late line clips it


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def test_a_finished_pr_that_cannot_merge_reaches_its_chat_the_coordinator_and_the_alarm_each_naming_the_reason_even_after_a_checked_with_a_quote_and_a_long_reason_while_a_plain_row_reads_as_before(  # noqa: E501
        home, chats):
    with given("GARDEN has a plain working row unmoved for 3 hours"):
        lobby, garden = started(home, chats, "GARDEN")
        at_minute(home, -3 * HOUR, garden, "now", DIG)
    with when("GARDEN's finished PR cannot merge, and GARDEN marks its row with the reason as the text asks"):
        at_minute(home, 0, garden, "add", MERGE_ROW, "--waits-for", REASON, "--waited")
    with then("an hour later GARDEN gets one round that names the reason and says somebody waits for it"):
        checks_between(home, 5, 55, every=25)
        found = check(home, 60)
        delivered(home, found)
        [round_] = sends_to(found, "GARDEN")
        assert MERGE_ROW in round_["text"] and "waits for merge:" in round_["text"]
        assert "somebody waits for it" in round_["text"]
    with when("the PR still cannot merge, so GARDEN keeps the wait and marks the row checked"):
        at_minute(home, 65, garden, "checked", MERGE_ROW, "--why", "the user has not said yes yet")
    with then("LOBBY's late line an hour after the round names the row with its reason, clipped"):
        checks_between(home, 90, 115, every=25)
        check(home, 120)
        line = late_lines(typed(chats, "anything late?"))["GARDEN"]
        assert f'"{MERGE_ROW}" has no result, waits for {SHOWN}' in line, line
    with and_("the plain row with no outside wait reads as before"):
        assert f'"{DIG}" has no result,' in line and f'"{DIG}" has no result, waits for' not in line, line
    with and_("the alarm an hour later names the reason too"):
        checks_between(home, 150, 175, every=25)
        check(home, 180)
        [alarm] = alarms_naming(home, "GARDEN", MERGE_ROW)
        assert "waits for merge: waits for the user" in str(alarm), alarm
        assert home.errors() == ""

"""One dialog meets the question parts in a fixed order."""
import os

import pytest

from chats import SESSIONS, Chats
from dialogs import SESSION_LOBBY, ask, prompt, question, set_clock, state_lines
from steps import given, then, when

BARE = [{"label": "Yes", "description": ""}, {"label": "No", "description": ""}]


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def away(home):
    set_clock(home, "2026-03-02T08:00:00Z")
    prompt(home, "Add the layout test.")
    set_clock(home, "2026-03-02T09:01:00Z")


def test_question_check_refuses_a_thin_dialog_before_away_guard_notes_or_logs_it(home):
    with given("question_check and away_guard are on, and Alex is away"):
        home.install()
        home.step("on", "question_check")
        home.step("on", "away_guard")
        away(home)
    with when("LOBBY opens an urgent dialog without context"):
        result = ask(home, [question("Ship it?", BARE)], session=SESSION_LOBBY,
                     metadata={"source": "urgent: the release breaks at 09:00"})
    with then("question_check refuses it, and away_guard neither notes nor logs it"):
        assert result.refused and "question_check" in result.reason
        assert "may answer late" not in result.context
        assert state_lines(home, "away_urgent.jsonl") == []
    with when("LOBBY opens a thin dialog with no urgent mark"):
        result = ask(home, [question("Ship it?", BARE)], session=SESSION_LOBBY)
    with then("question_check's reason comes, with no away note"):
        assert result.refused and "question_check" in result.reason and "may answer late" not in result.context
    with when("LOBBY sends the full dialog"):
        result = ask(home, [question()], session=SESSION_LOBBY)
    with then("it reaches Alex, and away_guard adds its note that he may answer late"):
        assert not result.refused and "may answer late" in result.context


def test_a_live_coordinator_leaves_dialogs_to_the_question_parts(home, chats):
    with given("the coordinator named LOBBY, question_check and away_guard are on, LOBBY is live, and Alex is away"):
        home.install()
        for part in ("coordinator", "question_check", "away_guard"):
            home.step("on", part)
        home.step("set", "coordinator.name", "LOBBY")
        lobby = chats.start("LOBBY", title="LOBBY", live=True, inbox=True)
        chats.start("WEB", title="WEB")
        chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("WEB", pid=os.getpid())])
        away(home)
    with when("WEB opens a dialog without context while LOBBY is live"):
        result = ask(home, [question("Ship it?", BARE)], session=SESSIONS["WEB"])
    with then("question_check refuses it, and the coordinator adds nothing"):
        assert result.refused and "question_check" in result.reason and "LOBBY" not in result.reason
    with when("WEB sends the full dialog"):
        result = ask(home, [question()], session=SESSIONS["WEB"])
    with then("it opens in WEB, and away_guard adds its note that he may answer late"):
        assert not result.refused and "may answer late" in result.context


"""One dialog meets the question parts in a fixed order."""
import json
import os

import pytest

from chats import SESSIONS, Chats
from dialogs import SESSION_LOBBY, ask, prompt, question, set_clock, state_lines
from steps import and_, given, then, when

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


def test_while_alex_is_away_every_dialog_reaches_him_with_the_note_a_thin_one_too(home):
    with given("away_guard is on, Alex is away, and his settings file still turns the old dialog check on"):
        home.install()
        home.step("on", "away_guard")
        home.switch_on("question_check")
        away(home)
    with when("LOBBY opens an urgent dialog without context"):
        result = ask(home, [question("Ship it?", BARE)], session=SESSION_LOBBY,
                     metadata={"source": "urgent: the release breaks at 09:00"})
    with then("it reaches Alex with the note that he may answer late, and no urgent log is written"):
        assert result.ran and result.reason == "" and "may answer late" in result.context
        assert state_lines(home, "away_urgent.jsonl") == []
    with when("LOBBY opens a thin dialog with no urgent mark"):
        result = ask(home, [question("Ship it?", BARE)], session=SESSION_LOBBY)
    with then("it reaches him the same way"):
        assert result.ran and "may answer late" in result.context
    with when("LOBBY sends the full dialog"):
        result = ask(home, [question()], session=SESSION_LOBBY)
    with then("it reaches him with the same note"):
        assert result.ran and "may answer late" in result.context
    with and_("away_guard noted each of the three dialogs"):
        noted = [line for line in home.signals() if "away_guard.hold_not_urgent" in json.dumps(line)]
        assert len(noted) == 3, noted


def test_a_live_coordinator_refuses_a_dialog_in_another_chat_before_away_guard_notes_it(home, chats):
    with given("the coordinator named LOBBY and away_guard are on, LOBBY is live, and Alex is away"):
        home.install()
        for part in ("coordinator", "away_guard"):
            home.step("on", part)
        home.step("set", "coordinator.name", "LOBBY")
        lobby = chats.start("LOBBY", title="LOBBY", live=True, inbox=True)
        chats.start("WEB", title="WEB")
        chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("WEB", pid=os.getpid())])
        away(home)
    with when("WEB opens a dialog without context while LOBBY is live"):
        result = ask(home, [question("Ship it?", BARE)], session=SESSIONS["WEB"])
    with then("the coordinator refuses it first and sends it to LOBBY, and away_guard adds nothing"):
        assert result.refused and "LOBBY" in result.reason
        assert "may answer late" not in result.context


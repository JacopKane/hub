"""The texts for the periodic check in the coordinator chat.

hub's mod will run a small check in the coordinator chat on a timer. It uses no model, and when it finds something new
on the board it submits one prompt in that chat. These scenarios pin what that prompt tells the coordinator, and that
it never counts as the user's words, before the logic that sends it exists. LOBBY is the coordinator, and GARDEN is a
chat that asks.
"""
import json
import os
import re

import pytest

from chats import SESSIONS, Chats
from conftest import DASH, PLUGIN
from steps import and_, given, then, when
from test_when_to_ask import DIALOG, HOUR, ask, away_status, clock_at, rows_in, start_chats, typed

TEXT = os.path.join(PLUGIN, "parts", "coordinator", "text")
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
# A sentence that opens with a short label and a colon, such as "Note: text", which the writing rules refuse.
LABEL_COLON = re.compile(r"(?:^|[.!?] )[A-Za-z][A-Za-z ]{0,30}: ")
LEAD = "The hub plugin sent a message: "  # the words Claude Code puts before a prompt a plugin submits


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def periodic_prompt():
    with open(os.path.join(TEXT, "periodic_sweep.md"), encoding="utf-8") as handle:
        return handle.read()


def sentences(text):
    return re.split(r"(?<=[.?]) (?=[A-Z])", text.strip())


def test_the_periodic_prompt_says_who_sent_it_and_leaves_the_rows_to_hubs_own_lines():
    with given("the prompt the periodic check submits in the coordinator chat"):
        text = periodic_prompt()
    with then("it is one plain line with no value to fill in, no dash, no home path and no label with a colon"):
        assert text.endswith("\n") and "\n" not in text[:-1]
        assert "{" not in text and DASH not in text and not PRIVATE_PATH.search(text)
        assert not LABEL_COLON.search(text) and "HUB" not in text and "  " not in text
    with and_("it opens with the mark that keeps it from counting as typed"):
        assert text.startswith("From hub's periodic check, not typed by the user.")
    with and_("it says why it came, and the coordinator acts on hub's lines in this turn, as on any prompt"):
        lines = sentences(text)
        assert "hub's mod sent this prompt because the board may hold a question for you." in text
        assert "stalled" not in text
        assert "Act in this turn on the lines hub adds to it, as on any other prompt." in lines
    with and_("it is no order from the user and no sign that they are back"):
        assert "It is not an order from the user and no sign that they are back." in lines
    with and_("a check that found nothing left costs one line"):
        assert lines[-1] == ("When those lines name nothing, or you already handled what they name, end the turn "
                             "with one line.")
    with and_("it names no row, chat or time itself, so it never goes stale"):
        assert not re.search(r"\d", text) and "GARDEN" not in text


@pytest.mark.parametrize("frame", ["", LEAD], ids=["the prompt alone", "with Claude Code's lead"])
def test_the_periodic_prompt_in_the_coordinators_own_chat_never_ends_the_users_time_away(home, chats, frame):
    def user_prompted():
        with open(os.path.join(home.state, "sessions", SESSIONS["LOBBY"] + ".json"), encoding="utf-8") as handle:
            return json.load(handle).get("user_prompted")

    with given("the user types good night in LOBBY, and GARDEN asks about the seed order, which holds up nothing"):
        garden = start_chats(home, chats)
        typed(chats, "good night")
        ask(home, garden, "seed order")
    with and_("three hours pass with no word from the user"):
        clock_at(home, 3 * HOUR)
        typed_before = user_prompted()
        assert away_status(home) != "not away"
    with when("hub's mod submits the periodic prompt in LOBBY"):
        context = typed(chats, frame + periodic_prompt())
    with then("it is no return, so no line names the seed order for a dialog, and the user is still away"):
        assert rows_in(context, DIALOG) == [] and "away clear" not in context
        assert away_status(home) != "not away" and user_prompted() == typed_before
    with when("the user types at last"):
        clock_at(home, 3 * HOUR + 5)
        back = typed(chats, "good morning")
    with then("their own prompt is the return, and it names the seed order for a dialog"):
        assert rows_in(back, DIALOG) == ["seed order"] and away_status(home) == "not away"
        assert user_prompted() > typed_before and home.errors() == ""

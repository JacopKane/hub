"""The coordinator's question guard, Claude Code only.

While a chat with the coordinator's name is live, a question dialog in any
other chat is refused, and the reason sends the whole question to the
coordinator. The coordinator is named LOBBY here, and each chat is the hook
input it would send, fed to the real dispatcher in a temporary HOME. The
chat listing is a fake `claude agents --json`, and an inbox is a real socket.
"""
import os

import pytest

from chats import Chats
from steps import and_, given, then, when

QUESTION = {"questions": [{"question": "Which colour?", "header": "Colour", "multiSelect": False,
                           "options": [{"label": "Blue", "description": "Calm"},
                                       {"label": "Red", "description": "Loud"}]}]}
GUARD = "coordinator.question_guard"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def coordinator_on(home):
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")


def refusal(home, address):
    with open(os.path.join(home.plugin, "parts", "coordinator", "text", "question_guard.md")) as handle:
        return handle.read().strip().format(name="LOBBY", address=address, urgent="[urgent]")


def live_lobby_and_web(home, chats):
    lobby = chats.start("LOBBY", title="LOBBY", live=True, inbox=True)
    chats.start("WEB", title="WEB")
    chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("WEB", pid=os.getpid())])
    return lobby


def coordinator_note(home):
    lines = home.step("doctor").stdout.splitlines()
    return [line for line in lines if line.split(": ", 2)[1:2] == ["coordinator"]]


def test_while_the_coordinator_is_live_a_dialog_in_another_chat_goes_to_it(home, chats):
    with given("hub is installed as it ships, the coordinator is named LOBBY, and LOBBY is live with an inbox"):
        coordinator_on(home)
        lobby = live_lobby_and_web(home, chats)
    with then("the question guard is on by default"):
        assert home.show("--all")["flags"][GUARD]["runs"]
    with when("WEB opens a question dialog"):
        asked = chats.tool("WEB", "AskUserQuestion", QUESTION)
    with then("it is refused, with the line that gives LOBBY's address and asks for the whole question"):
        assert asked.refused
        assert asked.reason == refusal(home, "uds:" + lobby.address)
    with and_("the refusal is logged as the guard's blocked signal"):
        assert any(line.get("flag") == GUARD and line.get("signal") == "blocked" for line in home.signals())
    with when("LOBBY opens its own dialog, and a subagent in WEB opens one"):
        own = chats.tool("LOBBY", "AskUserQuestion", QUESTION)
        subagent = chats.tool("WEB", "AskUserQuestion", QUESTION, agent_id="agent-2")
    with then("both open, since the coordinator asks the user itself and a subagent is left alone"):
        assert own.ran and subagent.ran
    with when("LOBBY's process ends, though the listing still shows it"):
        lobby.end()
        after = chats.tool("WEB", "AskUserQuestion", QUESTION)
    with then("WEB's dialog opens"):
        assert after.ran


def test_with_no_coordinator_running_or_a_failed_listing_every_dialog_opens(home, chats):
    with given("hub is installed with the coordinator named LOBBY, but no chat has that name"):
        coordinator_on(home)
        chats.start("WEB", title="WEB")
        chats.set_listing([chats.row("WEB", pid=os.getpid())])
    with when("WEB opens a question dialog"):
        asked = chats.tool("WEB", "AskUserQuestion", QUESTION)
    with then("it opens, and nobody lists the chats, since the coordinator's hooks sleep"):
        assert asked.ran and asked.reason == ""
        assert chats.listing_calls() == 0
    with given("LOBBY is live, but the chat listing fails"):
        lobby = chats.start("LOBBY", title="LOBBY", live=True, inbox=True)
        chats.set_listing([chats.row("LOBBY", pid=lobby.pid)], exit_code=3)
    with when("WEB opens a question dialog"):
        asked = chats.tool("WEB", "AskUserQuestion", QUESTION)
    with then("it opens, and one line in the doctor log names the failed listing"):
        assert asked.ran
        lines = chats.doctor_log()
        assert len(lines) == 1 and "claude agents --json" in lines[0]
    with and_("the doctor says that question dialogs in other chats open as usual"):
        assert "question dialogs in other chats open as usual" in coordinator_note(home)[0]


def test_the_guard_turned_off_stays_off_after_a_reload_and_an_update(home, chats):
    with given("the coordinator named LOBBY is live, and the user turned the question guard off"):
        coordinator_on(home)
        live_lobby_and_web(home, chats)
        home.step("off", GUARD)
    with when("another flag is changed, which loads and writes the settings again, and hub applies an update"):
        home.step("set", "coordinator.delegate_nudge.every", "1")
        home.step("apply")
    with then("the settings file still holds the guard off, and it does not run"):
        assert home.settings()["flags"][GUARD]["value"] == "off"
        assert not home.show("--all")["flags"][GUARD]["runs"]
    with when("WEB opens a question dialog"):
        asked = chats.tool("WEB", "AskUserQuestion", QUESTION)
    with then("it opens"):
        assert asked.ran and asked.reason == ""
    with and_("the doctor says the guard is off, so dialogs in other chats open as usual"):
        assert "The question guard is off, so question dialogs in other chats open as usual." in \
            coordinator_note(home)[0]
    with when("the user turns the guard on again, and WEB asks again"):
        home.step("on", GUARD)
        again = chats.tool("WEB", "AskUserQuestion", QUESTION)
    with then("the dialog is refused again"):
        assert again.refused and "LOBBY" in again.reason

"""The urgent notice, Claude Code only.

Claude Code holds a message back from a chat while that chat has a question
dialog open. When a chat sends the live coordinator an urgent message then,
the sender's own hook shows one Mac notification that names the sending chat
and the coordinator, and never the message words. The coordinator is named
LOBBY here, and each chat is the hook input it would send, fed to the real
dispatcher in a temporary HOME. The only fake is the recording osascript the
fixture puts first on PATH, so no real notification shows.
"""
import json
import os
import platform

import pytest

from chats import Chats
from steps import and_, given, then, when

QUESTION = {"questions": [{"question": "Which colour?", "header": "Colour", "multiSelect": False,
                           "options": [{"label": "Blue", "description": "Calm"},
                                       {"label": "Red", "description": "Loud"}]}]}
NOTICE = "coordinator.urgent_notice"
URGENT_TRAIN = "[urgent] sam's train leaves at 09:10"
TIMED_SLOT = "alex's booking slot ends in 10 minutes"
SENT = {"success": True, "message": "Message sent."}


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def coordinator_on(home):
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")


def send_message(chats, name, to, message, response=SENT, **extra):
    return chats.send(name, "PostToolUse", "SendMessage", {"to": to, "message": message, "summary": "a note"},
                      tool_response=response, **extra)


def open_dialog(chats, name, call):
    return chats.tool(name, "AskUserQuestion", QUESTION, tool_use_id=call)


def open_dialog_in(chats, home, window, call):
    """The window opens a question dialog from inside its own process, as Claude Code runs the hook."""
    data = chats.input(window.name, "PreToolUse", "AskUserQuestion", QUESTION, tool_use_id=call)
    code, out, err = window.hook("PreToolUse", data)
    assert code == 0, out + err
    assert home.errors() == ""


def close_dialog(chats, name, call):
    return chats.send(name, "PostToolUse", "AskUserQuestion", QUESTION, tool_use_id=call, tool_response={})


def notifications(home):
    """The notifications the recording osascript got, with the coordinator's name as their title."""
    path = os.path.join(home.root, "fake-tools", "calls.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        calls = [json.loads(line) for line in handle if line.strip()]
    return [" ".join(call["args"]) for call in calls
            if call["tool"] == "osascript" and "display notification" in " ".join(call["args"])
            and 'with title "LOBBY"' in " ".join(call["args"])]


def noted(home):
    return [line for line in home.signals() if line.get("flag") == NOTICE and line.get("signal") == "noted"]


def on_this_mac(count):
    """macOS shows the notification; elsewhere hub shows none and calls nothing."""
    return count if platform.system() == "Darwin" else 0


def test_an_urgent_or_timed_message_to_the_coordinator_while_it_has_a_question_open_shows_one_notice(home, chats):
    with given("hub as it ships, the coordinator named LOBBY live in two windows with an inbox each, and GARDEN "
               "and SHED running"):
        coordinator_on(home)
        first = chats.start("LOBBY", title="LOBBY", live=True, inbox=True, commands=True, window="one")
        chats.start("LOBBY", title="LOBBY", live=True, inbox=True, window="two")
        chats.start("GARDEN", title="GARDEN")
        chats.start("SHED", title="SHED")
        chats.set_listing([chats.row("LOBBY", pid=first.pid), chats.row("GARDEN", pid=os.getpid()),
                           chats.row("SHED", pid=os.getpid())])
    with then("the urgent notice is on by default"):
        assert home.show("--all")["flags"][NOTICE]["runs"]
    with when("LOBBY's first window opens a question dialog, and GARDEN sends an urgent message to that window's "
              "inbox"):
        open_dialog_in(chats, home, first, "toolu_dialog_one")
        listing_before = chats.listing_calls()
        send_message(chats, "GARDEN", "uds:" + first.address, URGENT_TRAIN)
    with then("hub notes it once, and on macOS one notification with the Basso sound names GARDEN and LOBBY"):
        assert len(noted(home)) == 1
        shown = notifications(home)
        assert len(shown) == on_this_mac(1)
        for notice in shown:
            assert "GARDEN" in notice and "Basso" in notice
    with and_("the notification holds none of the message words, and hub read no chat listing for it"):
        for notice in shown:
            assert "train" not in notice and "09:10" not in notice and "sam" not in notice
        assert chats.listing_calls() == listing_before
    with when("GARDEN sends a plain message, SHED sends an urgent one to GARDEN, an agent in GARDEN sends an urgent "
              "one to LOBBY, a send to LOBBY fails, and LOBBY sends an urgent one itself"):
        send_message(chats, "GARDEN", "LOBBY", "the shop repo tests pass")
        send_message(chats, "SHED", "GARDEN", "[URGENT] robin waits on the build")
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN, agent_id="agent-7")
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN, response={"success": False, "message": "No such chat."})
        send_message(chats, "LOBBY", "GARDEN", URGENT_TRAIN)
    with then("none of them gives a new notice"):
        assert len(noted(home)) == 1
        assert len(notifications(home)) == on_this_mac(1)
    with when("SHED sends LOBBY, by name, a message about a step that runs out"):
        send_message(chats, "SHED", "LOBBY", TIMED_SLOT)
    with then("one more notice names SHED, without the message words"):
        assert len(noted(home)) == 2
        shown = notifications(home)
        assert len(shown) == on_this_mac(2)
        for notice in shown[1:]:
            assert "SHED" in notice and "booking" not in notice and "10 minutes" not in notice
    with when("LOBBY's dialog closes, and GARDEN sends an urgent message again"):
        close_dialog(chats, "LOBBY", "toolu_dialog_one")
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("no new notice, since LOBBY reads the message at once"):
        assert len(noted(home)) == 2
        assert len(notifications(home)) == on_this_mac(2)
    with when("LOBBY's main thread shows a permission prompt, and GARDEN sends an urgent message"):
        chats.send("LOBBY", "PermissionRequest", tool_name="Bash", tool_input={"command": "make"})
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("one more notice, since the prompt holds the message back as a dialog does"):
        assert len(noted(home)) == 3
        assert len(notifications(home)) == on_this_mac(3)


def test_an_urgent_message_to_one_window_of_the_coordinator_gives_no_notice_for_a_question_in_its_other_window(
        home, chats):
    with given("hub as it ships, the coordinator named LOBBY live in two windows with an inbox each, and GARDEN "
               "running"):
        coordinator_on(home)
        first = chats.start("LOBBY", title="LOBBY", live=True, inbox=True, commands=True, window="one")
        second = chats.start("LOBBY", title="LOBBY", live=True, inbox=True, commands=True, window="two")
        chats.start("GARDEN", title="GARDEN")
        chats.set_listing([chats.row("LOBBY", pid=first.pid), chats.row("GARDEN", pid=os.getpid())])
    with when("LOBBY's second window opens a question dialog, and GARDEN sends an urgent message to the first "
              "window's inbox"):
        open_dialog_in(chats, home, second, "toolu_dialog_two")
        send_message(chats, "GARDEN", "uds:" + first.address, URGENT_TRAIN)
    with then("no notice, since the first window has no dialog open and reads the message at once"):
        assert noted(home) == []
        assert notifications(home) == []
    with when("GARDEN sends the urgent message to the second window's inbox"):
        send_message(chats, "GARDEN", "uds:" + second.address, URGENT_TRAIN)
    with then("one notice, since the dialog in that window holds the message back"):
        assert len(noted(home)) == 1
        assert len(notifications(home)) == on_this_mac(1)
    with when("GARDEN sends the urgent message to LOBBY by name"):
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("one more notice, since a name does not say which window gets the message"):
        assert len(noted(home)) == 2
        assert len(notifications(home)) == on_this_mac(2)


def test_the_notice_stays_quiet_for_a_crashed_coordinator_a_prompt_from_an_agent_the_switches_off_or_no_coordinator(
        home, chats):
    with given("hub as it ships, the coordinator named LOBBY, and an earlier LOBBY chat that opened a question and "
               "then crashed, so its record and its question stay"):
        coordinator_on(home)
        old = chats.start("ATTIC", title="LOBBY", live=True, inbox=True)
        assert open_dialog(chats, "ATTIC", "toolu_dialog_old").ran
        old.end()
    with and_("a new LOBBY chat live with an inbox, and GARDEN running"):
        lobby = chats.start("LOBBY", title="LOBBY", live=True, inbox=True)
        chats.start("GARDEN", title="GARDEN")
        chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("GARDEN", pid=os.getpid())])
    with when("GARDEN sends LOBBY an urgent message"):
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("no notice, since the open question belongs to a chat that no longer runs"):
        assert noted(home) == []
        assert notifications(home) == []
    with when("an agent in LOBBY shows a permission prompt, and GARDEN sends an urgent message"):
        chats.send("LOBBY", "PermissionRequest", tool_name="Bash", tool_input={"command": "make"}, agent_id="agent-7")
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("no notice, since an agent's prompt does not hold LOBBY's messages back"):
        assert noted(home) == []
    with when("LOBBY opens its own dialog, and GARDEN sends an urgent message"):
        assert open_dialog(chats, "LOBBY", "toolu_dialog_new").ran
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("one notice"):
        assert len(noted(home)) == 1
        assert len(notifications(home)) == on_this_mac(1)
    with when("the urgent notice is switched off, and GARDEN sends an urgent message"):
        home.step("off", NOTICE)
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("no new notice"):
        assert len(noted(home)) == 1
    with when("it is switched on again, and GARDEN sends an urgent message"):
        home.step("on", NOTICE)
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("one more notice"):
        assert len(noted(home)) == 2
        assert len(notifications(home)) == on_this_mac(2)
    with when("the task list is switched off, and GARDEN sends an urgent message"):
        home.step("off", "task_list")
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("no new notice, since hub cannot see the dialog without the task list"):
        assert len(noted(home)) == 2
    with when("the task list is on again, LOBBY's process ends, and GARDEN sends an urgent message"):
        home.step("on", "task_list")
        lobby.end()
        listing_before = chats.listing_calls()
        send_message(chats, "GARDEN", "LOBBY", URGENT_TRAIN)
    with then("no new notice, and no listing call, since the hooks sleep while no coordinator runs"):
        assert len(noted(home)) == 2
        assert len(notifications(home)) == on_this_mac(2)
        assert chats.listing_calls() == listing_before

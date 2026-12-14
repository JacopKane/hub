"""The coordinator's rule broadcast, in Claude Code.

While a chat with the coordinator's name runs, a main chat that sends an
agent a message with a new rule in it is reminded to add the rule to its own
section of the project ledger and to pass it to every other running agent.
A message to another chat or session, a subagent's message, and every
message while no coordinator runs get nothing. It used to sit under the
live notes part as live_notes.broadcast, and an old install keeps the value
it set there.
"""
import json

import pytest

from chats import Chats
from steps import and_, given, then, when

FLAG = "coordinator.broadcast"
REMINDER = ("If this message carries a new rule, correction or fact others need, add one dated line to the chat's own "
            "section of the project ledger, then send it to every other running agent it could touch. Say in your "
            "reply which agents got it.")
SENT = {"success": True, "message": "Message sent to worker-1"}
RULE = "From now on, never push to main."


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def message(text, to="worker-1"):
    return {"to": to, "message": text, "summary": "A note"}


def sent(chats, name, text=RULE, to="worker-1", tool_response=None, **extra):
    return chats.send(name, "PostToolUse", "SendMessage", message(text, to=to),
                      tool_response=SENT if tool_response is None else tool_response, **extra)


def lobby_runs(chats):
    lobby = chats.start("LOBBY", title="LOBBY", live=True, inbox=True)
    chats.start("WEB", title="WEB")
    chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("WEB", pid=lobby.pid)])
    return lobby


def flag_row(model, flag_id):
    for family in model.get("families", []):
        for part in family["parts"]:
            for row in [part, *part.get("children", [])]:
                if row["id"] == flag_id:
                    return row
    return None


def test_a_rule_sent_to_an_agent_reminds_the_main_chat_only_while_the_coordinator_runs(home, chats):
    with given("hub as it ships, with the coordinator named LOBBY, and no chat of that name running yet"):
        home.install()
        home.step("set", "coordinator.name", "LOBBY")
        chats.start("WEB", title="WEB")
    with when("WEB sends its agent a new rule"):
        asleep = sent(chats, "WEB")
    with then("nothing is added, since the coordinator's hooks sleep"):
        assert asleep.context == ""
    with given("LOBBY starts and runs"):
        lobby_runs(chats)
    with when("WEB and LOBBY each send their agent a new rule"):
        from_web = sent(chats, "WEB")
        from_lobby = sent(chats, "LOBBY", "Correction: the tests run in Docker, never on the host.")
    with then("each sender gets the ledger reminder, once"):
        assert from_web.context.count(REMINDER) == 1, from_web.context
        assert from_lobby.context.count(REMINDER) == 1, from_lobby.context
    with when("WEB sends a rule to another chat's inbox and to a Remote Control session, a subagent sends a "
              "rule to another agent, and WEB sends a message with no rule in it"):
        inbox = sent(chats, "WEB", to="uds:/tmp/hubchats/docs.sock")
        remote = sent(chats, "WEB", to="DOCS",
                      tool_response={"success": True, "message": "Sent to the Remote Control session DOCS"})
        subagent = sent(chats, "WEB", agent_id="agent-1", agent_type="builder")
        plain = sent(chats, "WEB", "Thanks, that looks good.")
    with then("none of them gets the reminder"):
        for result in (inbox, remote, subagent, plain):
            assert REMINDER not in result.context, result.context
    with when("the user asks hub to show every flag"):
        model = json.loads(home.step("screen", "--json", "--all").stdout)
    with then("the reminder is listed as a coordinator switch, on by default"):
        row = flag_row(model, FLAG)
        assert row is not None and row["value"] == "on" and row["by"] == "default", row
    with when("the user turns it off, and WEB sends its agent a new rule"):
        home.step("off", FLAG)
        switched_off = sent(chats, "WEB")
    with then("the rule goes out with no reminder"):
        assert REMINDER not in switched_off.context
    with when("the user turns it on again, LOBBY ends, and WEB sends its agent a new rule"):
        home.step("on", FLAG)
        chats.send("LOBBY", "SessionEnd", reason="prompt_input_exit")
        ended = sent(chats, "WEB")
    with then("nothing is added, since no chat with the coordinator's name runs"):
        assert ended.context == ""
    with and_("no step logged an error"):
        assert home.errors() == ""


@pytest.mark.parametrize("old_part, old_value", [("on", "off"), ("on", "on"), ("on", None), ("off", None),
                                                 ("off", "on")])
def test_an_older_install_keeps_the_broadcast_value_it_set_under_live_notes(home, chats, old_part, old_value):
    with given(f"settings from an older hub that turned live_notes {old_part} and set live_notes.broadcast to "
               f"{old_value}"):
        home.install()
        home.step("set", "coordinator.name", "LOBBY")
        data = home.settings()
        data["flags"]["live_notes"] = {"value": old_part, "by": "model"}
        if old_value is not None:
            data["flags"]["live_notes.broadcast"] = {"value": old_value, "by": "user"}
        home.write_json(home.user_file, data)
    with when("the switch step changes another flag, so hub writes the settings again"):
        home.step("set", "coordinator.delegate_nudge.every", "4")
    with then("the old id is gone, and the user's value sits under the coordinator's switch. An off of the whole "
              "part counts as off, because the broadcast did not run then"):
        expected = {"value": "off", "by": "model"} if old_part == "off" else {"value": old_value, "by": "user"}
        flags = home.settings()["flags"]
        assert not [name for name in flags if name.split(".")[0] == "live_notes"], flags
        if expected["value"] is None:
            assert FLAG not in flags
        else:
            assert flags[FLAG] == expected
    with and_("the full model shows the switch with that value"):
        row = flag_row(json.loads(home.step("screen", "--json", "--all").stdout), FLAG)
        assert row is not None and row["value"] == (expected["value"] or "on"), row
    with when("LOBBY runs and WEB sends its agent a new rule"):
        lobby_runs(chats)
        result = sent(chats, "WEB")
    with then("the reminder comes only when the old value was not off"):
        assert (REMINDER in result.context) == (expected["value"] != "off"), result.context
        assert home.errors() == ""

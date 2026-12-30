"""hub's start text and one-time start work reach main chats only.

Claude Code runs the SessionStart hooks inside a subagent too, when the
subagent compacts its own context. The hook input then carries the agent's
agent_id. For such a call the eight slot hooks print nothing. The dispatcher
also leaves the tuner's setup text, notices and tune list, and a waiting skill
reload, for the next main chat. Every
scenario runs each SessionStart command of hooks.json as a process in a
temporary HOME. Only the hook input on stdin is made up, and its shape was
recorded from Claude Code.
"""
import json
import os
import shlex
import sys

from conftest import load_fixture
from steps import and_, given, then, when
from test_setup_and_tuner import ANSWERS, dash_check_on_by_setup, decide, on_day, seed_signals, setup

TIER_TABLE = "Pick an agent by its tier."
SETUP_FIRST = "hub setup"
TUNE = "tuner decide"


def start_commands(home, event="SessionStart"):
    """Each command of the installed hooks.json for one event, as an argument list run with this Python."""
    with open(os.path.join(home.plugin, "hooks", "hooks.json")) as handle:
        entries = json.load(handle)["hooks"].get(event, [])
    commands = [hook["command"].replace("${CLAUDE_PLUGIN_ROOT}", home.plugin)
                for entry in entries for hook in entry["hooks"]]
    return [[sys.executable, *shlex.split(command)[1:]] for command in commands]


def start(home, hook_input):
    """Run every SessionStart command one after another with this input, as Claude Code does.

    Returns what the chat gets: the joined start text, the system messages, and whether skills reload.
    """
    outputs = [home.run(command, stdin=json.dumps(hook_input)).stdout for command in start_commands(home)]
    assert not home.errors(), home.errors()
    answers = [json.loads(output) for output in outputs if output.strip()]
    specific = [answer.get("hookSpecificOutput", {}) for answer in answers]
    return {"text": "\n\n".join(part["additionalContext"] for part in specific if part.get("additionalContext")),
            "messages": [answer["systemMessage"] for answer in answers if answer.get("systemMessage")],
            "reload": any(part.get("reloadSkills") for part in specific)}


def nothing(started):
    return started == {"text": "", "messages": [], "reload": False}


def main_chat_input(home, source, **extra):
    return dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work, source=source, **extra)


def subagent_input(home):
    return dict(load_fixture("claude_code", "SessionStart.subagent_compact.json"), cwd=home.work)


def test_a_main_chat_gets_the_start_text_at_every_start_and_a_compacting_subagent_gets_none(home):
    with given("hub is installed with the tier rule on, so the start text holds the tier table"):
        home.switch_on("tier_rule")
        home.install()
    with when("a main chat starts, resumes, clears and compacts"):
        texts = {source: start(home, main_chat_input(home, source))["text"]
                 for source in ("startup", "resume", "clear", "compact")}
    with then("each start text holds the tier table once"):
        assert {source: text.count(TIER_TABLE) for source, text in texts.items()} == \
            {"startup": 1, "resume": 1, "clear": 1, "compact": 1}
    with when("a subagent of that chat compacts, and its hook input carries its agent_id"):
        recorded = subagent_input(home)
        assert recorded["source"] == "compact" and recorded["agent_id"]
        agent_start = start(home, recorded)
    with then("no hook prints anything, so no part of hub's start text reaches the agent"):
        assert nothing(agent_start), agent_start
    with when("a main chat's input has an empty agent_id"):
        empty = start(home, main_chat_input(home, "compact", agent_id=""))["text"]
    with then("it counts as a main chat and gets the start text"):
        assert empty.count(TIER_TABLE) == 1
    with when("a main chat was started with --agent, so its input names an agent_type but no agent_id"):
        named = start(home, main_chat_input(home, "startup", agent_type="builder"))["text"]
    with then("it is still a main chat and gets the start text"):
        assert named.count(TIER_TABLE) == 1
    with and_("the subagent's start is still empty after all that"):
        assert nothing(start(home, recorded))


def test_a_compacting_subagent_leaves_the_setup_text_the_tuners_lines_and_a_skill_reload_for_the_main_chat(home):
    with given("hub is installed and setup has not run yet"):
        on_day(home, 1)
        home.install()
    with when("a subagent compacts before any main chat started"):
        agent_start = start(home, subagent_input(home))
    with then("it gets no setup text, no line and no skill reload"):
        assert nothing(agent_start), agent_start
    with when("the main chat then starts"):
        main_start = start(home, main_chat_input(home, "startup"))
    with then("it gets the setup text and the skill reload hub's install asked for"):
        assert SETUP_FIRST in main_start["text"] and main_start["reload"]
    with given("setup ran, the tuner turned off the dash check setup had turned on, and the band and humanize are "
               "off, so the change waits as a one-time line"):
        setup(home, "--answer", os.path.join(ANSWERS, "nothing.json"))
        setup(home, "--reply", "{}")
        dash_check_on_by_setup(home)
        home.step("off", "status_band")
        home.step("off", "humanize")
        seed_signals(home, "demo_gate.dashes")
        start(home, main_chat_input(home, "startup"))
        decide(home, "tuner_picks_more.json")
        change = [line for line in home.history() if line.get("by") == "tuner"][0]
    with when("a subagent compacts first"):
        agent_start = start(home, subagent_input(home))
    with then("it gets no line"):
        assert nothing(agent_start), agent_start
    with when("the main chat compacts after it, and then starts once more"):
        main_start = start(home, main_chat_input(home, "compact"))
        again = start(home, main_chat_input(home, "startup"))
    with then("the main chat gets the tuner's line with its undo once"):
        assert len([message for message in main_start["messages"] if f'"undo {change["id"]}"' in message]) == 1
        assert not again["messages"]
    with given("on the next day setup turned the dash check on again, new signals make the tuner due, and the user "
               "turned on a skill part"):
        on_day(home, 2)
        dash_check_on_by_setup(home)
        seed_signals(home, "demo_gate.dashes")
        home.step("on", "humanize")
    with when("a subagent compacts first"):
        agent_start = start(home, subagent_input(home))
    with then("it gets no tune list and no skill reload"):
        assert nothing(agent_start), agent_start
    with when("the main chat compacts after it, and then starts once more"):
        main_start = start(home, main_chat_input(home, "compact"))
        again = start(home, main_chat_input(home, "startup"))
    with then("the main chat gets the tune list and the skill reload once"):
        assert main_start["text"].count(TUNE) == 1 and "demo_gate.dashes" in main_start["text"]
        assert main_start["reload"]
        assert TUNE not in again["text"] and not again["reload"]

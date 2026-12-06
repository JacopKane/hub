"""hub's start text reaches main chats only.

Claude Code runs the SessionStart hooks inside a subagent too, when the
subagent compacts its own context. The hook input then carries the agent's
agent_id. The eight slot hooks print nothing for such a call, so an agent does
not get the main chat's start text. Every scenario runs the real slot hooks as
processes in a temporary HOME. Only the hook input on stdin is made up, and its
shape was recorded from Claude Code.
"""
import json
import os
import sys

from conftest import load_fixture
from steps import and_, given, then, when

SLOTS = 8
TIER_TABLE = "Pick an agent by its tier."


def start_text(home, hook_input):
    """Run the eight slot hooks one after another with this input. Returns their joined start text."""
    lib = os.path.join(home.plugin, "lib", "hub")
    outputs = [home.run([sys.executable, "-I", os.path.join(lib, "slot_hook.py"), str(number)],
                        stdin=json.dumps(hook_input)).stdout for number in range(1, SLOTS + 1)]
    assert not home.errors(), home.errors()
    texts = [json.loads(output)["hookSpecificOutput"]["additionalContext"] for output in outputs if output.strip()]
    return "\n\n".join(texts)


def main_chat_input(home, source, **extra):
    return dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work, source=source, **extra)


def subagent_input(home):
    return dict(load_fixture("claude_code", "SessionStart.subagent_compact.json"), cwd=home.work)


def test_a_main_chat_gets_the_start_text_at_every_start_and_a_compacting_subagent_gets_none(home):
    with given("hub is installed with the tier rule on, so the start text holds the tier table"):
        home.switch_on("tier_rule")
        home.install()
    with when("a main chat starts, resumes, clears and compacts"):
        texts = {source: start_text(home, main_chat_input(home, source))
                 for source in ("startup", "resume", "clear", "compact")}
    with then("each start text holds the tier table once"):
        assert {source: text.count(TIER_TABLE) for source, text in texts.items()} == \
            {"startup": 1, "resume": 1, "clear": 1, "compact": 1}
    with when("a subagent of that chat compacts, and its hook input carries its agent_id"):
        recorded = subagent_input(home)
        assert recorded["source"] == "compact" and recorded["agent_id"]
        agent_text = start_text(home, recorded)
    with then("every slot prints nothing, so no part of hub's start text reaches the agent"):
        assert agent_text == ""
    with when("a main chat's input has an empty agent_id"):
        empty = start_text(home, main_chat_input(home, "compact", agent_id=""))
    with then("it counts as a main chat and gets the start text"):
        assert empty.count(TIER_TABLE) == 1
    with when("a main chat was started with --agent, so its input names an agent_type but no agent_id"):
        named = start_text(home, main_chat_input(home, "startup", agent_type="builder"))
    with then("it is still a main chat and gets the start text"):
        assert named.count(TIER_TABLE) == 1
    with and_("the subagent's start text is still empty after all that"):
        assert start_text(home, recorded) == ""

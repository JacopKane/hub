"""A page a chat opens stays silent.

When a chat or one of its agents opens or loads a page in the user's browser,
hub adds one note to that call. It asks for a page script that mutes every
video and audio element, and it never touches the system volume or the
browser's settings. The note comes with the call, so it adds nothing to the start text.
Each call runs through hub's real hooks file and shell check, the way Claude
Code runs them.
"""
import itertools
import json
import os
import subprocess

from conftest import load_fixture
from steps import and_, given, then, when
from test_other_tiers import takes
from test_start_text_and_links import session_start

FLAG = "tier_rule.mute_media"
OPENS_A_PAGE = ("mcp__claude-in-chrome__navigate", "mcp__claude-in-chrome__tabs_create_mcp")
BATCH = "mcp__claude-in-chrome__browser_batch"
CLICK = {"name": "computer", "input": {"action": "left_click", "coordinate": [100, 200], "tabId": 1}}
NAVIGATE = {"name": "navigate", "input": {"url": "https://example.com/video", "tabId": 1}}
OTHER_CALLS = ("mcp__claude-in-chrome__get_page_text", "WebFetch", "NotebookEdit", "TodoWrite", "Read")
CALL_IDS = itertools.count(1)  # hub answers a repeated call id from its record, so each call gets its own


def mute_text(home):
    with open(os.path.join(home.plugin, "parts", "tier_rule", "text", "mute_media.md")) as handle:
        return handle.read().strip()


def call(home, tool, tool_input, **extra):
    """One PreToolUse call through every hook group whose matcher takes the tool.
    Returns (groups that ran, the context they added)."""
    with open(os.path.join(home.plugin, "hooks", "hooks.json")) as handle:
        groups = [group for group in json.load(handle)["hooks"]["PreToolUse"] if takes(group.get("matcher"), tool)]
    data = load_fixture("claude_code", "PreToolUse.mcp.json")
    data.update(cwd=home.work, tool_name=tool, tool_input=tool_input, tool_use_id=f"toolu_mute_{next(CALL_IDS):06d}",
                transcript_path=os.path.join(home.root, ".claude", "projects", "demo", data["session_id"] + ".jsonl"),
                **extra)
    contexts = []
    for group in groups:
        for hook in group["hooks"]:
            process = subprocess.run(["sh", "-c", hook["command"]], cwd=home.work, input=json.dumps(data),
                                     env=dict(home.env, CLAUDE_PLUGIN_ROOT=home.plugin), capture_output=True,
                                     text=True, timeout=60)
            assert process.returncode == 0, process.stderr
            answer = json.loads(process.stdout) if process.stdout.strip() else {}
            contexts.append(answer.get("hookSpecificOutput", {}).get("additionalContext", ""))
    assert not home.errors(), home.errors()
    return len(groups), "\n".join(context for context in contexts if context)


def test_a_chat_or_agent_that_opens_a_page_is_told_to_mute_it_and_nothing_else_changes(home):
    with given("hub is installed, and the user switched nothing"):
        home.install()
        rule = mute_text(home)
    with then("the rule asks for a page script that mutes every video and audio, and leaves the volume alone"):
        assert rule.startswith("A page you open can play sound out loud at the user's computer.")
        assert "run a page script that sets muted on every video and audio element" in rule
        assert "again when the page loads new media, and never unmute" in rule
        assert "Never change the system volume or the browser's settings." in rule
    with and_("a new chat's start text does not hold it"):
        fresh, _ = session_start(home)
        assert rule not in fresh and "sets muted on every video" not in fresh
    for tool in OPENS_A_PAGE:
        with when(f"a chat calls {tool}"):
            groups, context = call(home, tool, {"url": "https://example.com/video"})
        with then("one hook group runs, and the call gets the rule once"):
            assert groups == 1
            assert context.count(rule) == 1
    with when("an agent of the chat loads a page"):
        groups, context = call(home, OPENS_A_PAGE[0], {"url": "https://example.com/video"},
                               agent_id="a0000000000000031", agent_type="researcher")
    with then("the agent gets the rule too"):
        assert groups == 1 and context.count(rule) == 1
    with when("a chat runs a browser batch that clicks and then loads a page"):
        groups, context = call(home, BATCH, {"actions": [CLICK, NAVIGATE]})
    with then("one hook group runs, and the batch gets the rule once"):
        assert groups == 1 and context.count(rule) == 1
    with when("a chat runs a browser batch that only clicks"):
        groups, context = call(home, BATCH, {"actions": [CLICK, CLICK]})
    with then("one hook group runs, and the batch gets no rule"):
        assert groups == 1 and rule not in context
    for tool in OTHER_CALLS:
        with when(f"a chat calls {tool}, which loads no page in the browser"):
            groups, context = call(home, tool, {"url": "https://example.com/video"})
        with then("it still meets exactly one hook group, and gets no rule"):
            assert groups == 1
            assert rule not in context
    with when(f"the user turns {FLAG} off"):
        home.step("off", FLAG)
    with then("a page call gets no rule, and the start text still has none"):
        for tool in OPENS_A_PAGE:
            assert rule not in call(home, tool, {"url": "https://example.com/video"})[1]
        assert rule not in session_start(home)[0]
    with when(f"the user turns {FLAG} back on"):
        home.step("on", FLAG)
    with then("the next page call gets the rule again"):
        assert call(home, OPENS_A_PAGE[0], {"url": "https://example.com/video"})[1].count(rule) == 1

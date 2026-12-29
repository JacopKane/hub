"""A chat minds the sound that already plays in the room.

When a chat or one of its agents opens or loads a page in the user's browser,
or starts an app through hub's computer tools, hub adds one note to that call.
The chat reads the note only after its call ran, so the note first asks it to
mute any sound that call started. Then it asks the chat to check what already
plays and keep one source of the same sound. A page opened for the chat's own
work is muted with a page script. A new copy that replaces one the user hears
starts muted, and the chat checks that it plays. Only then does the old one go
quiet and the new one get unmuted, so a stalled stream never leaves the user in
silence. The note never touches the system volume or the browser's settings. It
comes with the call, so it adds nothing to the start text. Starting an app gets
the note and nothing else, so hub neither blocks it nor asks the user.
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
LAUNCH_APP = "mcp__plugin_hub_computer__launch_app"
OTHER_CALLS = ("mcp__claude-in-chrome__get_page_text", "WebFetch", "NotebookEdit", "TodoWrite", "Read",
               "mcp__plugin_hub_computer__click", "mcp__plugin_hub_computer__list_windows")
REPLACE_ORDER = ("start the new one muted", "check that it plays", "mute or pause the old one",
                 "then unmute the new one")
CALL_IDS = itertools.count(1)  # hub answers a repeated call id from its record, so each call gets its own


def mute_text(home):
    with open(os.path.join(home.plugin, "parts", "tier_rule", "text", "mute_media.md")) as handle:
        return handle.read().strip()


def call(home, tool, tool_input, **extra):
    """One PreToolUse call through every hook group whose matcher takes the tool.
    Returns (groups that ran, the context they added, any verdict they gave on the call)."""
    with open(os.path.join(home.plugin, "hooks", "hooks.json")) as handle:
        groups = [group for group in json.load(handle)["hooks"]["PreToolUse"] if takes(group.get("matcher"), tool)]
    data = load_fixture("claude_code", "PreToolUse.mcp.json")
    data.update(cwd=home.work, tool_name=tool, tool_input=tool_input, tool_use_id=f"toolu_mute_{next(CALL_IDS):06d}",
                transcript_path=os.path.join(home.root, ".claude", "projects", "demo", data["session_id"] + ".jsonl"),
                **extra)
    answers = []
    for group in groups:
        for hook in group["hooks"]:
            process = subprocess.run(["sh", "-c", hook["command"]], cwd=home.work, input=json.dumps(data),
                                     env=dict(home.env, CLAUDE_PLUGIN_ROOT=home.plugin), capture_output=True,
                                     text=True, timeout=60)
            assert process.returncode == 0, process.stderr
            answers.append(json.loads(process.stdout) if process.stdout.strip() else {})
    assert not home.errors(), home.errors()
    contexts = [answer.get("hookSpecificOutput", {}).get("additionalContext", "") for answer in answers]
    return len(groups), "\n".join(context for context in contexts if context), verdicts(answers)


def verdicts(answers):
    """Every allow, deny, ask, block or stop that the hook answers gave, so a call that only got a note has none."""
    return [verdict for answer in answers
            for verdict in (answer.get("hookSpecificOutput", {}).get("permissionDecision"), answer.get("decision"),
                            "stop" if answer.get("continue") is False else None)
            if verdict]


def test_a_chat_or_agent_that_opens_a_page_is_told_to_mute_it_and_nothing_else_changes(home):
    with given("hub is installed, and the user switched nothing"):
        home.install()
        rule = mute_text(home)
    with then("the rule first asks the chat to mute any sound the call it just made started"):
        assert rule.startswith("If this call started sound, mute it now.")
    with and_("it asks the chat to check what already plays before the next page or app, and to keep one source"):
        assert "Before the next page or app, check what already plays." in rule
        assert "Keep one source of the same sound." in rule
    with and_("a page opened for the chat's own work is muted by a page script, again when new media loads"):
        assert "Pages for your own work stay muted." in rule
        assert "Run a page script that sets muted on every video and audio element" in rule
        assert "again when new media loads" in rule
    with and_("a new copy starts muted and is checked to play before the old one goes quiet and the new one is unmuted"):
        places = [rule.find(step) for step in REPLACE_ORDER]
        assert -1 not in places and places == sorted(places), places
    with and_("the sound the user hears is never stopped, and the volume and the browser's settings are left alone"):
        assert "Never stop other sound." in rule
        assert "Never change the system volume or browser settings." in rule
    with and_("the note stays short, under 90 words"):
        assert len(rule.split()) < 90, len(rule.split())
    with and_("a new chat's start text does not hold it"):
        fresh, _ = session_start(home)
        assert rule not in fresh and "sets muted on every video" not in fresh
    for tool in OPENS_A_PAGE:
        with when(f"a chat calls {tool}"):
            groups, context, _ = call(home, tool, {"url": "https://example.com/video"})
        with then("one hook group runs, and the call gets the rule once"):
            assert groups == 1
            assert context.count(rule) == 1
    with when("an agent of the chat loads a page"):
        groups, context, _ = call(home, OPENS_A_PAGE[0], {"url": "https://example.com/video"},
                                  agent_id="a0000000000000031", agent_type="researcher")
    with then("the agent gets the rule too"):
        assert groups == 1 and context.count(rule) == 1
    with when("a chat runs a browser batch that clicks and then loads a page"):
        groups, context, _ = call(home, BATCH, {"actions": [CLICK, NAVIGATE]})
    with then("one hook group runs, and the batch gets the rule once"):
        assert groups == 1 and context.count(rule) == 1
    with when("a chat runs a browser batch that only clicks"):
        groups, context, _ = call(home, BATCH, {"actions": [CLICK, CLICK]})
    with then("one hook group runs, and the batch gets no rule"):
        assert groups == 1 and rule not in context
    with when("a chat or an agent starts an app through hub's computer tools"):
        launched = [call(home, LAUNCH_APP, {"bundle_id": "com.example.starpilot"}, **extra)
                    for extra in ({}, {"agent_id": "a0000000000000032", "agent_type": "worker"})]
    with then("one hook group runs for each, and each call gets the rule once"):
        assert [(groups, context.count(rule)) for groups, context, _ in launched] == [(1, 1), (1, 1)]
    with and_("hub neither blocks the app start nor asks the user about it"):
        assert [app_verdicts for _, _, app_verdicts in launched] == [[], []]
    for tool in OTHER_CALLS:
        with when(f"a chat calls {tool}, which loads no page in the browser"):
            groups, context, _ = call(home, tool, {"url": "https://example.com/video"})
        with then("it still meets exactly one hook group, and gets no rule"):
            assert groups == 1
            assert rule not in context
    with when(f"the user turns {FLAG} off"):
        home.step("off", FLAG)
    with then("a page call or an app start gets no rule, and the start text still has none"):
        for tool in OPENS_A_PAGE + (LAUNCH_APP,):
            assert rule not in call(home, tool, {"url": "https://example.com/video"})[1]
        assert rule not in session_start(home)[0]
    with when(f"the user turns {FLAG} back on"):
        home.step("on", FLAG)
    with then("the next page call gets the rule again"):
        assert call(home, OPENS_A_PAGE[0], {"url": "https://example.com/video"})[1].count(rule) == 1

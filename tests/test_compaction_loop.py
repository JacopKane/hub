"""The compaction loop warning in the context budget.

A main chat that auto-compacts again and again reads its whole context each
time and gets little done. The warning comes at the next start of the chat,
because Claude Code drops what a PreCompact hook shows the user. Each
scenario sends the hook input Claude Code sends, with a fixed clock.
"""
import calendar
import json
import os
import time

from conftest import PLUGIN
from steps import and_, given, then, when
from test_other_tiers import Transcript, main_transcript

FLAG = "context_budget.compaction_loop"
CHAT = "00000000-0000-4000-8000-000000000001"
START = calendar.timegm(time.strptime("2026-12-01T10:00:00Z", "%Y-%m-%dT%H:%M:%SZ"))


def hook(home, event, at, session=CHAT, agent=None, **fields):
    """One hook event from Claude Code, at seconds after START."""
    data = {"session_id": session, "transcript_path": main_transcript(home, session), "cwd": home.work,
            "hook_event_name": event, **fields}
    if agent:
        data.update(agent_id=agent, agent_type="builder")
    home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(START + at))
    return home.send("claude_code", event, data)


def silent(result):
    """Exit 0 with no context and no line for the user. Other core output, such as a skill reload, may come."""
    return result.process.returncode == 0 and not result.context and not shown(result)


def shown(result):
    return result.output.get("systemMessage", "")


def compacted(home, trigger, at, session=CHAT, agent=None):
    """A compaction: PreCompact, which must print nothing, then the SessionStart that follows it."""
    before = hook(home, "PreCompact", at, session, agent, trigger=trigger, custom_instructions=None)
    assert before.process.returncode == 0 and not before.process.stdout.strip(), before.process.stdout
    return hook(home, "SessionStart", at + 5, session, agent, source="compact", model="claude-opus-5-5")


def typed(home, prompt, at, session=CHAT):
    return hook(home, "UserPromptSubmit", at, session, prompt=prompt)


def transcript(home, items, session=CHAT):
    """A chat transcript. b:N is a compaction at N tokens, u:N a main chat reply at N tokens of context."""
    chat = Transcript(main_transcript(home, session))
    for item in items:
        kind, tokens = item.split(":")
        if kind == "b":
            chat.write({"type": "system", "subtype": "compact_boundary",
                        "compactMetadata": {"trigger": "auto", "preTokens": int(tokens)}})
        else:
            chat.step(int(tokens), model="claude-opus-5-5")
    return chat


def claude_settings(home, opus_window, sonnet_window):
    path = os.path.join(home.root, ".claude", "settings.json")
    settings = json.load(open(path)) if os.path.exists(path) else {}
    settings.update(model="opus", modelSettings={"claude-opus-5-5": {"autoCompactWindow": opus_window},
                                                 "claude-sonnet-5-5": {"autoCompactWindow": sonnet_window}})
    home.write_json(path, settings)


def loop_signals(home):
    return [line["signal"] for line in home.signals() if line["flag"] == FLAG]


def warned(result, count):
    return (f"auto-compacted {count} times in the last 10 minutes" in result.context
            and f"({FLAG})" in result.context and f"auto-compacted {count} times" in shown(result))


def budget_on(home):
    home.install()
    home.step("on", "context_budget")
    assert home.show()["flags"][FLAG]["runs"]


def test_three_auto_compactions_in_ten_minutes_warn_the_main_chat_at_its_next_start(home):
    with given("the context budget is on, the compaction warning ships on, and the user typed one prompt"):
        budget_on(home)
        assert silent(typed(home, "fix the export", 0))
    with when("the chat is auto-compacted, and Claude Code runs the PreCompact command from the hooks file"):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as handle:
            [group] = json.load(handle)["hooks"]["PreCompact"]
        [command] = [entry["command"] for entry in group["hooks"]]
        home.env.update(CLAUDE_PLUGIN_ROOT=home.plugin, HUB_TEST_NOW="2026-12-01T10:00:10Z")
        first = home.run(["sh", "-c", command], stdin=json.dumps(
            {"session_id": CHAT, "transcript_path": main_transcript(home), "cwd": home.work,
             "hook_event_name": "PreCompact", "trigger": "auto", "custom_instructions": None}))
    with then("the command exits 0 and prints nothing, since its output would go into the summary"):
        assert first.returncode == 0 and not first.stdout.strip()
    with when("two more auto compactions follow within two minutes"):
        second = hook(home, "SessionStart", 15, source="compact")
        third = compacted(home, "auto", 60)
        fourth = compacted(home, "auto", 120)
    with then("the first two starts say nothing, and the third warns Claude and shows the user a line"):
        assert silent(second) and silent(third)
        assert warned(fourth, 3)
        assert "repeat work" in fourth.context and "hand back" in fourth.context
        assert "ask the user" in fourth.context and "go on." in fourth.context
        assert loop_signals(home) == ["warned"]
    with and_("a fourth one in the loop warns again"):
        assert warned(compacted(home, "auto", 150), 4)
    with when("another chat is auto-compacted three times, each eleven minutes apart"):
        spread = [compacted(home, "auto", at, session="00000000-0000-4000-8000-000000000002")
                  for at in (60, 720, 1380)]
    with then("it is never warned, because only one falls in ten minutes"):
        assert all(silent(result) for result in spread)


def test_a_manual_compact_or_a_typed_prompt_clears_the_count_but_a_chat_message_does_not(home):
    with given("the budget is on and the chat was auto-compacted twice"):
        budget_on(home)
        compacted(home, "auto", 10)
        compacted(home, "auto", 60)
    with when("the user types a prompt, then the chat is auto-compacted again"):
        typed(home, "keep going", 90)
        after_prompt = compacted(home, "auto", 120)
    with then("the count started again, so nothing is said"):
        assert silent(after_prompt)
    with when("the user types /compact, then two more auto compactions follow"):
        manual = compacted(home, "manual", 130)
        compacted(home, "auto", 140)
        after_manual = compacted(home, "auto", 150)
    with then("the manual one cleared the count, so nothing is said"):
        assert silent(manual) and silent(after_manual)
    with when("only a task notice, a message from another chat and a system reminder come in as prompts"):
        typed(home, "<task-notification><task-id>a1</task-id></task-notification>", 155)
        typed(home, "Another Claude session sent a message: done", 156)
        typed(home, "<system-reminder>x</system-reminder>", 157)
        result = compacted(home, "auto", 160)
    with then("none of them clears the count, so the third auto compaction warns"):
        assert warned(result, 3)


def test_a_subagent_that_compacts_often_is_skipped(home):
    with given("the budget is on"):
        budget_on(home)
    with when("an agent of the chat is auto-compacted four times in two minutes"):
        results = [compacted(home, "auto", at, agent="a0000000000000001") for at in (10, 60, 120, 150)]
    with then("it is never warned and leaves no state behind"):
        assert all(silent(result) for result in results)
        folder = os.path.join(home.state, "context_budget", "compaction")
        assert not os.path.isdir(folder) or not [name for name in os.listdir(folder) if name.endswith(".json")]
    with and_("the main chat of the same session has no count from it"):
        assert silent(compacted(home, "auto", 160))


def test_a_chat_that_starts_close_to_its_compaction_point_is_warned_at_the_second_compaction(home):
    with given("the budget is on, and the chat compacted at 107,000 tokens and started again at 105,000"):
        budget_on(home)
        transcript(home, ["u:60000", "u:100000", "b:107000", "u:105000", "u:110000"])
        typed(home, "fix the export", 0)
    with when("it is auto-compacted again at 110,000"):
        result = compacted(home, "auto", 10)
    with then("the next start tells Claude only 5,000 tokens are left, and the user sees both numbers"):
        assert "only 5,000 tokens are left for work" in result.context and f"({FLAG})" in result.context
        assert "Stop starting new steps" in result.context and "tell the user" in result.context
        assert "starts at 105,000 tokens" in shown(result) and "about 110,000" in shown(result)
        assert "auto-compacted" not in result.context
    with when("a chat has 72,000 tokens of room between compactions"):
        transcript(home, ["b:167000", "u:95000", "u:150000", "u:166000"], session="00000000-0000-4000-8000-000000000002")
        roomy = compacted(home, "auto", 10, session="00000000-0000-4000-8000-000000000002")
    with then("it is not warned"):
        assert silent(roomy)


def test_a_compaction_window_that_leaves_too_little_room_warns_at_the_next_start(home):
    with given("the budget is on, and a chat started at 130,000 tokens after its last compaction"):
        budget_on(home)
        transcript(home, ["b:167000", "u:130000", "u:160000"])
        assert silent(hook(home, "PreCompact", 0, trigger="manual", custom_instructions=None))
    with when("the settings set the Opus window to 140,000 and a new chat starts"):
        claude_settings(home, 140000, 140000)
        new = "00000000-0000-4000-8000-000000000003"
        result = hook(home, "SessionStart", 60, session=new, source="startup", model="claude-opus-5-5")
    with then("Claude is told the window leaves no room, and the user is told to raise it"):
        assert "claude-opus-5-5 has autoCompactWindow 140,000" in result.context
        assert "compacts at about 107,000" in result.context and "start at up to 130,000" in result.context
        assert "leaves 0 tokens" in result.context and "Raise autoCompactWindow" in shown(result)
    with when("the Opus window is 200,000 and the Sonnet window stays 140,000"):
        claude_settings(home, 200000, 140000)
        opus = hook(home, "SessionStart", 60, session=new, source="startup", model="claude-opus-5-5")
        sonnet = hook(home, "SessionStart", 60, session=new, source="startup", model="claude-sonnet-5-5")
    with then("an Opus chat has 37,000 tokens of room and is not warned, and a Sonnet chat is"):
        assert silent(opus)
        assert "claude-sonnet-5-5 has autoCompactWindow 140,000" in sonnet.context
    with and_("a start load older than seven days no longer counts"):
        claude_settings(home, 140000, 140000)
        assert silent(hook(home, "SessionStart", 8 * 86400, session=new, source="startup", model="claude-opus-5-5"))


def test_a_broken_transcript_or_state_file_exits_0_quietly(home):
    with given("the budget is on, the chat's state file is broken and its transcript has a broken line"):
        budget_on(home)
        folder = os.path.join(home.state, "context_budget", "compaction")
        os.makedirs(folder)
        for name in (CHAT + ".json", "starts.json"):
            with open(os.path.join(folder, name), "w") as handle:
                handle.write("{broken")
        chat = transcript(home, ["b:107000", "u:105000"])
        with open(chat.path, "a") as handle:
            handle.write("{broken\n")
    with when("the chat compacts, starts again and the user types"):
        results = [compacted(home, "auto", 10), typed(home, "go on", 20),
                   hook(home, "SessionStart", 30, source="startup", model="claude-opus-5-5")]
    with then("every hook exits 0, logs no error and prints no warning but the room one"):
        assert all(result.process.returncode == 0 for result in results)
        assert "only" in results[0].context and silent(results[1]) and silent(results[2])
        assert not home.errors()


def test_the_switch_off_gives_no_output(home):
    with given("the budget is on and the user switched the compaction warning off"):
        budget_on(home)
        home.step("off", FLAG)
        transcript(home, ["b:107000", "u:105000", "u:110000"])
    with when("the chat is auto-compacted three times in two minutes"):
        results = [compacted(home, "auto", at) for at in (10, 60, 120)]
    with then("nothing is said and no state is kept"):
        assert all(silent(result) for result in results)
        assert not os.path.isdir(os.path.join(home.state, "context_budget", "compaction"))

"""Every agent gets hub's rules for risky steps, public steps, browser tabs and the ledger when it starts.

Claude Code runs the SubagentStart hooks of hooks.json when an agent starts, and adds what they print to the
start of the agent's conversation. The agent_rules part sends the intro in its own folder, then each rule marked
"to_agents": true in a part.json, from the same text files as the main chat's start text. So one switch takes a
rule out of both texts. Every scenario runs the real hooks.json commands as processes in a temporary HOME. Only
the hook input on stdin is made up, and its shape was recorded from Claude Code.
"""
import json
import os
import sys

import pytest

from conftest import PLUGIN, load_fixture
from steps import and_, given, then, when
from test_board_instructions import step_words
from test_slot_hook_skips_subagents import start_commands
from test_start_text_and_links import add_part, session_start, text_of
from test_text_limit import turn_everything_on

# The agent text has its own budget, apart from the start text's, because every agent start pays for it.
AGENT_TEXT_LIMIT = 3_500
# (switch, part folder, text file) of each rule an agent gets, in the start text's tree order.
RULES = [("tier_rule.public_needs_yes", "tier_rule", "public_needs_yes.md"),
         ("tier_rule.risky_steps", "tier_rule", "risky_steps.md"),
         ("tier_rule.close_tabs", "tier_rule", "close_tabs.md"),
         ("coordinator.ledger_append", "coordinator", "ledger_append.md"),
         ("working_rules.judgement.check_before_blocked", "working_rules", "judgement_check_before_blocked.md")]
AGENT_TYPES = ["general-purpose", "scout", "tuner", "Explore", "builder", "other-plugin:helper"]
TIER_TABLE = "Pick an agent by its tier."


def rule_texts(home):
    """{switch: the rule as a chat reads it}, with the step's real path."""
    return {flag_id: text_of(home, part, name).replace("{{step}}", step_words(home)) for flag_id, part, name in RULES}


def intro(home):
    return text_of(home, "agent_rules", "intro.md")


def bullet(rule):
    """A rule as the agent text lists it, one bullet whether or not its file starts with one."""
    return "- " + rule.removeprefix("- ")


def agent_input(home, agent_type="general-purpose"):
    return dict(load_fixture("claude_code", "tasks", "SubagentStart.json"), cwd=home.work, agent_type=agent_type)


def fork_input(home):
    """A fork, as Claude Code starts one: SubagentStart with agent_type fork, recorded in the lab."""
    return dict(load_fixture("claude_code", "tasks", "SubagentStart.fork.json"), cwd=home.work)


def workflow_input(home):
    """An agent a workflow starts with agent(): SubagentStart with agent_type workflow-subagent, recorded in the lab."""
    return dict(load_fixture("claude_code", "tasks", "SubagentStart.workflow.json"), cwd=home.work)


def agent_start(home, hook_input):
    """Run every SubagentStart command of the installed hooks.json, as Claude Code does. Returns the answers."""
    stdin = hook_input if isinstance(hook_input, str) else json.dumps(hook_input)
    outputs = [home.run(command, stdin=stdin).stdout for command in start_commands(home, "SubagentStart")]
    assert not home.errors(), home.errors()
    return [json.loads(output) for output in outputs if output.strip()]


def agent_text(home, hook_input=None):
    """The one text an agent gets at its start, or "" when no hook printed anything."""
    answers = agent_start(home, hook_input or agent_input(home))
    assert len(answers) <= 1, answers
    if not answers:
        return ""
    specific = answers[0]["hookSpecificOutput"]
    assert specific["hookEventName"] == "SubagentStart"
    return specific["additionalContext"]


def agent_file(home):
    path = os.path.join(home.state, "slots", "claude_code", "agent.md")
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def test_every_agent_but_a_fork_gets_hubs_rules_once_at_its_start_and_main_chats_keep_their_start_text_even_with_bad_input(home):
    with given("hub is installed with its defaults"):
        home.install()
        rules = rule_texts(home)
        start_text, _ = session_start(home)
    with then("the main chat's start text holds each of the five rules"):
        assert [flag_id for flag_id, rule in rules.items() if rule not in start_text] == []
    with when("an agent of each type starts, hub's own agents, Claude Code's own and another plugin's"):
        answers = {agent_type: agent_start(home, agent_input(home, agent_type)) for agent_type in AGENT_TYPES}
    with then("each agent gets exactly one answer, for SubagentStart"):
        assert {agent_type: len(found) for agent_type, found in answers.items()} == dict.fromkeys(AGENT_TYPES, 1)
        specific = {agent_type: found[0]["hookSpecificOutput"] for agent_type, found in answers.items()}
        assert {part["hookEventName"] for part in specific.values()} == {"SubagentStart"}
    with and_("every agent type gets the same text"):
        texts = {part["additionalContext"] for part in specific.values()}
        assert len(texts) == 1
        [text] = texts
    with and_("it starts with the intro and holds each rule once, the same words as in the main chat's start text"):
        assert text.startswith(intro(home))
        assert {flag_id: text.count(rule) for flag_id, rule in rules.items()} == dict.fromkeys(rules, 1)
    with and_("each rule is one bullet after the intro, in tree order, so none arrives as a lone dash"):
        assert text == "\n\n".join([intro(home), *(bullet(rule) for rule in rules.values())])
    with and_("it holds no board command and no tier table"):
        assert f"{step_words(home)} board" not in text and TIER_TABLE not in text
    with when("a fork starts, with the input Claude Code sent for one"):
        fork = agent_start(home, fork_input(home))
    with then("it gets nothing, because it starts from its main chat's context, which holds the five rules already"):
        assert fork == []
    with when("a workflow starts an agent, with the input Claude Code sent for one"):
        workflow = agent_text(home, workflow_input(home))
    with then("that agent gets the same text as every other agent"):
        assert workflow == text
    with when("the agent_rules part is turned off, then on again"):
        home.step("off", "agent_rules")
        without, _ = session_start(home)
        home.step("on", "agent_rules")
        with_it, _ = session_start(home)
    with then("the main chat's start text is the same either way"):
        assert without == start_text and with_it == start_text
    with when("Claude Code sends input that is not JSON"):
        broken = agent_text(home, "not json {")
    with then("the agent still gets the text, and errors.log stays empty"):
        assert broken == text and not home.errors()
    with when("hub is uninstalled and an agent starts"):
        home.step("uninstall")
        after = agent_start(home, agent_input(home))
    with then("no hook prints anything"):
        assert after == []


def test_each_switch_takes_its_rule_out_of_both_texts_and_a_bad_mark_is_named_when_the_tree_loads(home):
    with given("hub is installed with its defaults"):
        home.install()
        rules = rule_texts(home)
        assert agent_text(home).count(rules["tier_rule.close_tabs"]) == 1
    with when('the user runs "hub off tier_rule.close_tabs"'):
        home.step("off", "tier_rule.close_tabs")
        text, (start_text, _) = agent_text(home), session_start(home)
    with then("the rule leaves both texts, and the other rules stay in both"):
        assert rules["tier_rule.close_tabs"] not in text and rules["tier_rule.close_tabs"] not in start_text
        kept = [rule for flag_id, rule in rules.items() if flag_id != "tier_rule.close_tabs"]
        assert all(rule in text and rule in start_text for rule in kept)
    with when("the coordinator is turned off"):
        home.step("off", "coordinator")
        text, (start_text, _) = agent_text(home), session_start(home)
    with then("the ledger line leaves both texts"):
        assert rules["coordinator.ledger_append"] not in text and rules["coordinator.ledger_append"] not in start_text
        assert rules["tier_rule.risky_steps"] in text
    with when("agent_rules is turned off"):
        before_off = start_text
        home.step("off", "agent_rules")
    with then("an agent gets nothing at all, and the main chat's start text does not change"):
        assert agent_start(home, agent_input(home)) == []
        assert session_start(home)[0] == before_off
    with when("agent_rules is on again but every marked rule is off"):
        home.step("on", "agent_rules")
        for flag_id in rules:
            if flag_id not in ("tier_rule.close_tabs", "coordinator.ledger_append"):
                home.step("off", flag_id)
    with then("an agent gets nothing, not a bare intro"):
        assert agent_start(home, agent_input(home)) == []
    with when("the user turns one rule back on by hand in the settings file, with no apply"):
        home.switch_on("tier_rule.risky_steps")
    with then("the next agent start applies first and gets the intro and that rule"):
        assert agent_text(home) == intro(home) + "\n\n" + bullet(rules["tier_rule.risky_steps"])
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import tree

    def marked(change):
        home.edit_manifest("tier_rule", lambda data: [change(node) for node in data["children"]
                                                       if node["id"] in ("close_tabs", "mute_media")])

    with when("a part.json marks a rule with \"to_agents\": \"yes\""):
        marked(lambda node: node.update(to_agents="yes") if node["id"] == "close_tabs" else None)
    with then("the tree does not load, and the problem names the file and the id"):
        with pytest.raises(tree.TreeError) as failure:
            tree.load(os.path.join(home.plugin, "parts"))
        assert os.path.join("tier_rule", "part.json") in str(failure.value)
        assert "close_tabs: to_agents must be true or false" in str(failure.value)
    with when("a part.json marks a node whose text is not start text"):
        marked(lambda node: node.update(to_agents=True))
    with then("the tree does not load, and the problem names that node"):
        with pytest.raises(tree.TreeError) as failure:
            tree.load(os.path.join(home.plugin, "parts"))
        assert "mute_media: to_agents needs a text file and the cost 'start text'" in str(failure.value)
        assert "close_tabs: to_agents" not in str(failure.value)


def test_the_agent_text_stays_within_its_budget_and_a_rule_too_long_or_a_missing_intro_is_left_out_without_blocking(home):
    with given("a hub with every switch on"):
        turn_everything_on(home)
        text = agent_text(home)
    with then(f"the agent text is at most {AGENT_TEXT_LIMIT:,} characters, with each hub command counted as {{{{step}}}}"):
        counted = text.replace(step_words(home), "{{step}}")
        size = len(counted.encode("utf-16-le")) // 2
        assert size <= AGENT_TEXT_LIMIT, f"the agent text is {size:,} characters, over {AGENT_TEXT_LIMIT:,}"
    with and_("the file the hook reads and cost.json's total agree with it"):
        assert agent_file(home) == text
        assert home.state_file("cost.json")["claude_code"]["total"]["agent_text"] == len(text)
    long_rule = "Water the tomatoes before noon. " + "x" * 12_000
    with when("a new part marks a rule of 12,000 characters for agents"):
        add_part(home, "garden_rules",
                 {"family": "rules", "kind": "rule", "default": "on", "does": "Rules for the garden.",
                  "children": [{"id": "water_early", "kind": "instruction", "cost": "start text", "default": "on",
                                "text": "text/water_early.md", "to_agents": True, "does": "Says when to water."}]},
                 {"text/water_early.md": long_rule})
        home.step("apply")
        with_long = agent_text(home)
    with then("only that rule stays out, the agent still gets the rest, and the left out file names it"):
        assert with_long == text
        assert home.state_file(os.path.join("slots", "claude_code", "agent_left_out.json")) == \
            {"left_out": ["garden_rules.water_early"]}
        assert not home.errors()
    test_log = text_of(home, "tier_rule", "test_log.md")
    with when("the intro file is missing from the installed hub, and the user turns a main chat rule off"):
        os.remove(os.path.join(home.plugin, "parts", "agent_rules", "text", "intro.md"))
        home.step("off", "tier_rule.test_log")
    with then("the main chat's start text still refreshes, an agent gets nothing, and nothing fails"):
        assert test_log not in session_start(home)[0]
        assert agent_start(home, agent_input(home)) == []
        assert not home.errors()

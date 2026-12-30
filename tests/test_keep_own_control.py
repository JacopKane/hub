"""The rule never to cut the connection the user reaches a chat through.

Every scenario runs the real step, the dispatcher and the slot hooks as processes in a temporary HOME.
"""
import os

from steps import and_, given, then, when
from test_start_text_and_links import agent_link, front_matter, read, session_start, text_of
from test_text_limit import ALWAYS_LOADED_LIMIT, always_loaded, turn_everything_on

RULE = "working_rules.judgement.keep_own_control"
AGENT_LINE = ("- Never cut the connection the user reaches this machine through. Before you turn off or change a "
              "network, a router, a VPN, Remote Control or the chat you run in, check what that connection runs "
              "through, including the machine your browser runs on. If it runs through what you change, stop and "
              "report, unless your brief names a second connection.")


def test_every_new_chat_and_hubs_worker_and_builder_carry_the_rule_and_each_switches_off_alone(home):
    with given("hub on its defaults"):
        home.install()
        rule = text_of(home, "working_rules", "judgement_keep_own_control.md")
        blocker = text_of(home, "working_rules", "judgement_check_before_blocked.md")
    with when("a chat starts"):
        before, _ = session_start(home)
    with then("its start text holds the rule once, right after the rule to check that a step really blocks"):
        assert before.count(rule) == 1
        assert before.index(blocker) < before.index(rule)
        assert before[before.index(blocker) + len(blocker):before.index(rule)].strip() == ""
    with and_("the rule names the network, the VPN, Remote Control and the chat, and the two ways out"):
        assert rule.startswith("- Never cut the connection the user reaches you through.")
        assert all(word in rule for word in ("a network", "a VPN", "Remote Control", "your own chat"))
        assert "open a second one first" in rule and "leave the step to the user" in rule
        assert len(rule) <= 256
    with and_("the built worker and builder hold the agent line, the browser's machine too"):
        assert AGENT_LINE in read(agent_link(home, "worker"))
        assert AGENT_LINE in read(agent_link(home, "builder"))
    with when("the user turns the chat rule off and a new chat starts"):
        home.step("off", RULE)
        after, _ = session_start(home)
    with then("the rule is gone and the rule before it stays"):
        assert rule not in after and blocker in after
    with when("the user turns off the worker's line"):
        home.step("off", "worker.instructions.keep_own_control")
    with then("the built worker lacks the line, and the builder still has it"):
        assert AGENT_LINE not in read(agent_link(home, "worker"))
        assert AGENT_LINE in read(agent_link(home, "builder"))


def test_the_room_for_the_rule_comes_from_six_cuts_that_each_keep_their_meaning(home):
    with given("hub with every switch on, as the limit counts it"):
        turn_everything_on(home)
        plugin = home.plugin
    with when("a chat starts"):
        text = always_loaded(home)
    with then("the rule loads, and the count stays within the unchanged limit"):
        assert text_of(home, "working_rules", "judgement_keep_own_control.md") in text
        assert ALWAYS_LOADED_LIMIT == 20_700
        assert len(text) <= ALWAYS_LOADED_LIMIT, len(text)
    for name in ("critic", "reviewer"):
        with and_(f"the {name} is still read-only in its description and its body"):
            path = os.path.join(plugin, "parts", name, "agent.md")
            assert front_matter(path)["description"].startswith("Read-only agent")
            assert front_matter(path)["disallowedTools"] == "Edit, Write, NotebookEdit, Agent"
            assert "You report findings and change nothing." in read(path)
    with and_("the setup skill still says when to use it, and its body still looks first and asks in one dialog"):
        setup = os.path.join(plugin, "skills", "hub-setup", "SKILL.md")
        assert "Use it when hub's start text says to run hub setup" in front_matter(setup)["description"]
        body = read(setup)
        assert "Look first and ask little" in body and "AskUserQuestion" in body
        assert "helps the user turn off what they do not want" in body
    with and_("the restart skill still says when to use it, and its body still closes a tab only when that is safe"):
        restart = os.path.join(plugin, "parts", "restart", "skill", "SKILL.md")
        assert "Use for \"restart all chats\"" in front_matter(restart)["description"]
        assert "only a shell is in front in it" in read(restart) and "has its tmux pane or iTerm tab closed" in read(restart)
    with and_("the spending rule still names a run billed to a cloud account"):
        spending = text_of(home, "working_rules", "judgement_own_plan_is_not_spending.md")
        assert "a run billed per use to an API key or a cloud account" in spending
    with and_("the researcher is still read-only in its description, and its body still says it changes no file"):
        researcher = os.path.join(plugin, "parts", "researcher", "agent.md")
        assert front_matter(researcher)["description"].startswith("Read-only agent")
        assert front_matter(researcher)["disallowedTools"] == "Edit, Write, NotebookEdit, Agent"
        assert "You are read-only. Change no file" in read(researcher)
    with and_("the learn skill still makes one lasting rule, and its body still says why"):
        learn = os.path.join(plugin, "parts", "learn", "skill", "SKILL.md")
        assert "into one lasting rule in the right file" in front_matter(learn)["description"]
        assert "so the user never has to say it twice" in read(learn)

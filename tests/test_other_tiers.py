"""Slice 3: the other tiers.

Every scenario runs the real step, the dispatcher and the slot hooks as
processes in a temporary HOME.
"""
import itertools
import json
import os
import re
import sys

from conftest import PLUGIN, load_fixture
from steps import and_, given, then, when
from test_start_text_and_links import agent_link, front_matter, read, session_start

NEW_AGENTS = {
    "researcher": ("sonnet", "medium", "Edit, Write, NotebookEdit, Agent"),
    "worker": ("sonnet", "medium", None),
    "reviewer": ("opus", "high", "Edit, Write, NotebookEdit, Agent"),
    "planner": ("opus", "high", "Agent"),
    "critic": ("opus", "high", "Edit, Write, NotebookEdit, Agent"),
}
GENERIC = ["no_public_steps", "report_short", "no_agents"]
SECTIONS = {
    "researcher": ["read_only", "sources", "read_in_full", "links"],
    "worker": ["follow_plan", "stop_when_plan_fails", "read_back", "tested_before_hand_back"],
    "reviewer": ["read_only", "proof", "rank_by_harm", "untested_is_a_finding"],
    "planner": ["plan_file_only", "read_first", "plan_shape"],
    "critic": ["security", "data_loss", "proof", "read_only", "untested_is_a_finding"],
}
ALL_TIERS = ["scout", "builder", "researcher", "worker", "reviewer", "planner", "critic"]
MARKER = "<!-- hub:"
SECTION = re.compile(r"<!-- hub:section (\S+) -->\n(.*?)<!-- hub:end -->", re.DOTALL)
PROGRESS_LINES = "in progress lines as well as the report"
HAND_BACK = ["Before you hand back a commit that will be pushed for review", "smoke run",
             "what was not tested and why"]
UNTESTED = ["no recorded passing test run", "what was not tested and why", "is a finding"]
REAL_FLOW = "a few large scenarios that walk the real flow"
# A workflow script starts agents without the Agent tool, so the table's models never reach them by themselves.
WORKFLOW_START = "In a workflow script"
WORKFLOW = ["`agent()` call", "the agent type of its tier, or else its model and effort", "a call with neither runs on this chat's model",
            "A model the user asks for wins"]
# The two agents that have the Agent tool send the whole call, so the main chat can start it as it is.
FULL_CALL = ["stop and ask the main chat to start them", "full call", "whole prompt"]
# The two agents that do the work settle a small need of their job, and a refused step still goes up.
SMALL_NEEDS = ['hub\'s motto is "Autonomous AI, for the brave."', "Settle a small need of the job you were given yourself",
               "a small tool from its official source installed inside a throwaway container",
               "list it under Assumed in your report instead of asking",
               "A step that a permission check, auto mode, a hook or the user refuses still goes to the main chat for "
               "the coordinator, and you never try it another way."]
# The worker settles only the mechanics of its plan, so its text says a small need is one of them.
WORKER_SMALL_NEEDS = [*SMALL_NEEDS, "A small need of the plan, such as a small tool in a throwaway container, counts "
                      "as one of its mechanics, so it is no reason to stop."]
# The checks each tier gained, as {section: phrases its text must hold}.
CHECKS = {
    "builder": {"test_first": [REAL_FLOW], "tested_before_hand_back": HAND_BACK, "report_short": [PROGRESS_LINES],
                "no_agents": ["Start no other agents, unless your brief says you may", *FULL_CALL],
                "small_needs": SMALL_NEEDS},
    "worker": {"tested_before_hand_back": HAND_BACK, "report_short": [PROGRESS_LINES],
               "no_agents": ["Start no other agents.", *FULL_CALL], "small_needs": WORKER_SMALL_NEEDS},
    "critic": {"read_only": ["You are read-only.", "run only commands that read"], "untested_is_a_finding": UNTESTED,
               "report_short": [PROGRESS_LINES]},
    "reviewer": {"untested_is_a_finding": UNTESTED, "report_short": [PROGRESS_LINES]},
    "researcher": {"read_in_full": ["list the open questions"], "report_short": [PROGRESS_LINES]},
    "planner": {"plan_shape": [REAL_FLOW, "smoke run and what it leaves untested"], "report_short": [PROGRESS_LINES]},
    "scout": {"no_public_steps": ["Never run a public step yourself", "Send the main chat the exact text or command"]},
}


def rows(text):
    """{tier: row line} of the tier table in a start text."""
    found = {}
    for line in text.splitlines():
        if line.startswith("| ") and "---" not in line and not line.startswith("| Tier "):
            found[line.split("|")[1].strip()] = line
    return found


def tiers(text):
    return [line.split("|")[1].strip() for line in text.splitlines()
            if line.startswith("| ") and "---" not in line and not line.startswith("| Tier ")]


def section_lines(path):
    """The body of an agent file, without its front matter."""
    return read(path).split("---\n", 2)[2]


def test_each_agent_the_user_switches_on_adds_its_row(home):
    with given("hub is installed, and the user turned every agent but scout and builder off"):
        home.install_without(*NEW_AGENTS)
        text, _ = session_start(home)
    with then("only scout and builder run, so the table has the mechanical and judgement rows"):
        assert tiers(text) == ["Mechanical", "Judgement"]
        assert "| scout | haiku | not set |" in rows(text)["Mechanical"]
        assert "| builder | opus | high |" in rows(text)["Judgement"]
        for name in NEW_AGENTS:
            assert not home.show()["flags"][name]["runs"]
            assert not os.path.lexists(agent_link(home, name))
    with when("the user switches on researcher and worker"):
        home.step("on", "researcher")
        home.step("on", "worker")
        text, _ = session_start(home)
    with then("a standard row names both, with the model and effort they share once"):
        assert tiers(text) == ["Mechanical", "Standard", "Judgement"]
        assert "| researcher, worker | sonnet | medium |" in rows(text)["Standard"]
        assert os.path.islink(agent_link(home, "researcher")) and os.path.islink(agent_link(home, "worker"))
    with when("the user sets worker.effort to high"):
        home.step("set", "worker.effort", "high")
        text, _ = session_start(home)
    with then("the effort column shows one value per agent, in the same order"):
        assert "| researcher, worker | sonnet | medium, high |" in rows(text)["Standard"]
    with when("the user switches on reviewer, planner and critic"):
        for name in ("reviewer", "planner", "critic"):
            home.step("on", name)
        text, _ = session_start(home)
    with then("every tier has its row, in order, with each agent's model and effort"):
        assert tiers(text) == ["Mechanical", "Standard", "Judgement", "Planning", "Critical"]
        assert "| builder, reviewer | opus | high |" in rows(text)["Judgement"]
        assert "| planner | opus | high |" in rows(text)["Planning"]
        assert "| critic | opus | high |" in rows(text)["Critical"]
    with and_("one sentence above the table gives the agents of a workflow script the same tiers"):
        above = text.split("| Tier |")[0]
        assert text.count(WORKFLOW_START) == 1 and WORKFLOW_START in above
        for phrase in WORKFLOW:
            assert phrase in above.split(WORKFLOW_START)[1], phrase
    with when("the user switches builder off and worker off"):
        home.step("off", "builder")
        home.step("off", "worker")
        text, _ = session_start(home)
    with then("the judgement row names reviewer alone and the standard row researcher alone"):
        assert "| reviewer | opus | high |" in rows(text)["Judgement"]
        assert "| researcher | sonnet | medium |" in rows(text)["Standard"]
    with when("the user switches off the standard row itself"):
        home.step("off", "tier_rule.table.standard")
        text, _ = session_start(home)
    with then("the row is gone and the researcher agent stays"):
        assert "Standard" not in tiers(text)
        assert os.path.islink(agent_link(home, "researcher"))
    with when("the user switches off the tier rule"):
        home.step("off", "tier_rule")
        text, _ = session_start(home)
    with then("the table and the workflow sentence are gone"):
        assert tiers(text) == [] and WORKFLOW_START not in text


def test_each_new_agent_has_its_model_tools_and_one_marked_section_per_instruction(home):
    with given("hub is installed and every new agent is switched on"):
        home.install()
        for name in NEW_AGENTS:
            home.step("on", name)
    for name, (model, effort, blocked) in NEW_AGENTS.items():
        with then(f"~/.claude/agents/hub-{name}.md links to the shipped file with its model, effort and tools"):
            head = front_matter(agent_link(home, name))
            assert head["name"] == name and head["model"] == model and head["effort"] == effort
            assert head.get("disallowedTools") == blocked
            shipped = read(os.path.join(PLUGIN, "parts", name, "agent.md"))
            for section in SECTIONS[name] + GENERIC:
                assert f"{MARKER}section {name}.instructions.{section} -->" in shipped
        with when(f"the user switches off {name}.instructions.{SECTIONS[name][0]}"):
            body_before = section_lines(agent_link(home, name))
            home.step("off", f"{name}.instructions.{SECTIONS[name][0]}")
        with then("the built copy drops that section only and keeps no marker"):
            body_after = section_lines(agent_link(home, name))
            assert MARKER not in body_after and len(body_after) < len(body_before)
            kept = [line for line in body_after.splitlines() if line.strip()]
            assert all(line in body_before for line in kept)


def test_the_new_agent_texts_stay_generic():
    with given("the seven shipped agent files, one per tier"):
        texts = {name: read(os.path.join(PLUGIN, "parts", name, "agent.md")) for name in ALL_TIERS}
    with then("none names a private tool, a lock, live notes or a home folder path"):
        for name, text in texts.items():
            lowered = text.lower()
            for word in ("lock", "live notes", "chrome", "docker", "~/", "/users/", "claude.md",
                         "listagents", "sendmessage", "make wt"):
                assert word not in lowered, (name, word)


def test_the_shipped_agent_parts_are_on_by_default():
    with given("the five part manifests"):
        manifests = {}
        for name in NEW_AGENTS:
            with open(os.path.join(PLUGIN, "parts", name, "part.json")) as handle:
                manifests[name] = json.load(handle)
    with then("each is an agent of the tiers family and starts on"):
        for name, data in manifests.items():
            assert (data["kind"], data["family"], data["default"]) == ("agent", "tiers", "on"), name


# the checks each tier carries

def sections_of(path):
    """{section id: its text} of an agent file that still has its markers."""
    return {name: body.strip() for name, body in SECTION.findall(read(path))}


def clashes(home):
    with open(os.path.join(home.state, "clashes.json")) as handle:
        return json.load(handle)["clashes"]


def test_every_tier_carries_its_new_checks_as_switches_and_keeps_its_ledger_notes(home):
    with given("hub is installed and the user turned every tier on"):
        home.switch_on(*[name for name in ALL_TIERS if name != "scout"])
        home.install()
        home.step("apply")
        flags = home.show()["flags"]
    for name, checks in CHECKS.items():
        with then(f"~/.claude/agents/hub-{name}.md links to the shipped file, with each new check in its own section"):
            link = agent_link(home, name)
            assert os.readlink(link) == os.path.join(home.plugin, "parts", name, "agent.md")
            assert front_matter(link)["name"] == name
            sections = sections_of(link)
            for section, phrases in checks.items():
                for phrase in phrases:
                    assert phrase in sections[f"{name}.instructions.{section}"], (name, section, phrase)
        with and_("each section is a switch that runs by default, and the ledger notes section is still there"):
            assert f"{name}.instructions.chat_notes" in sections
            assert set(sections) == {flag for flag in flags if flag.startswith(f"{name}.instructions.")}
            for section in sections:
                assert flags[section]["runs"], section


def test_critic_on_xhigh_and_planner_on_max_keep_their_names_tools_and_every_section(home):
    with given("hub is installed and the user turned critic and planner on"):
        home.switch_on("critic", "planner")
        home.install()
    with when("the user sets critic.effort to xhigh and planner.effort to max"):
        home.step("set", "critic.effort", "xhigh")
        home.step("set", "planner.effort", "max")
    for name, effort in (("critic", "xhigh"), ("planner", "max")):
        link = agent_link(home, name)
        with then(f"hub-{name}.md points at a built copy that says effort {effort}, with the shipped name and tools"):
            assert os.readlink(link) == os.path.join(home.state, "built", "agents", f"{name}.md")
            head = front_matter(link)
            assert (head["name"], head["model"], head["effort"]) == (name, "opus", effort)
            assert head["disallowedTools"] == NEW_AGENTS[name][2]
        with and_("the copy keeps the text of every shipped section, the new checks too, and no marker"):
            copy = section_lines(link)
            assert MARKER not in copy
            for section, body in sections_of(os.path.join(PLUGIN, "parts", name, "agent.md")).items():
                assert body in copy, section
            for phrases in CHECKS[name].values():
                assert all(phrase in copy for phrase in phrases)
    with when("the user switches off critic.instructions.untested_is_a_finding"):
        before = section_lines(agent_link(home, "critic"))
        home.step("off", "critic.instructions.untested_is_a_finding")
    with then("the critic copy drops that section only, and keeps effort xhigh and the name critic"):
        after = section_lines(agent_link(home, "critic"))
        dropped = sections_of(os.path.join(PLUGIN, "parts", "critic", "agent.md"))[
            "critic.instructions.untested_is_a_finding"]
        assert dropped in before and dropped not in after
        assert [line for line in after.splitlines() if line.strip()] == \
            [line for line in before.splitlines() if line.strip() and line != dropped]
        head = front_matter(agent_link(home, "critic"))
        assert (head["name"], head["effort"]) == ("critic", "xhigh")


def test_hubs_builder_takes_over_by_name_when_the_users_own_file_goes_and_steps_back_when_it_returns(home):
    mine = os.path.join(home.root, ".claude", "agents", "builder.md")
    text = "---\nname: builder\ndescription: My builder\nmodel: opus\n---\n\nMine.\n"
    link = agent_link(home, "builder")
    clash = {"part": "builder", "tool": "claude_code", "path": mine, "skipped": link}
    with given("the user's own ~/.claude/agents/builder.md has the name builder, and the user turned hub's builder on"):
        os.makedirs(os.path.dirname(mine))
        with open(mine, "w") as handle:
            handle.write(text)
        home.switch_on("builder")
        home.install()
        home.step("apply")
    with then("hub makes no hub-builder.md, and clashes.json names the user's file"):
        assert not os.path.lexists(link)
        assert clashes(home) == [clash]
    with when("the user's file is removed and apply runs"):
        os.remove(mine)
        home.step("apply")
    with then("hub-builder.md is made with the name builder, its model and effort, and the hand-back check"):
        assert os.path.islink(link)
        head = front_matter(link)
        assert (head["name"], head["model"], head["effort"]) == ("builder", "opus", "high")
        assert all(phrase in read(link) for phrase in HAND_BACK)
    with and_("clashes.json is empty"):
        assert clashes(home) == []
    with when("the user's file comes back and apply runs"):
        with open(mine, "w") as handle:
            handle.write(text)
        home.step("apply")
    with then("hub-builder.md is gone, the user's file is as it was, and clashes.json names it again"):
        assert not os.path.lexists(link)
        assert read(mine) == text
        assert clashes(home) == [clash]


CALL_IDS = itertools.count(1)


def takes(matcher, tool):
    """How Claude Code reads a matcher. Word characters and | list exact names, and anything else is a pattern.
    Claude Code before 2.1.195 read a dash as a pattern, and this check does too."""
    if not matcher:
        return True
    if re.fullmatch(r"[\w|]+", matcher):
        return tool in matcher.split("|")
    return re.search(matcher, tool) is not None


def named_matcher(names):
    """The matcher for the tools parts name. Claude Code before 2.1.195 read a dash as a pattern, so a name with a
    dash gets ^ and $ to keep it to whole names."""
    listed = "|".join(names)
    return listed if re.fullmatch(r"[\w|]+", listed) else f"^(?:{listed})$"


def test_every_tool_other_than_bash_and_monitor_reaches_the_dispatcher_once():
    with given("Claude Code's hooks file, and the tools other than Bash that the shipped Claude Code parts name"):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as handle:
            groups = json.load(handle)["hooks"]["PreToolUse"]
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        from hub import tree
        named = sorted({tool for part in tree.load(os.path.join(PLUGIN, "parts")).parts
                        if "claude_code" in part.runs_in
                        for tool in part.handlers.get("PreToolUse", {}).get("tools", []) if tool != "Bash"})
        assert {"Agent", "AskUserQuestion", "Edit"} <= set(named) and "SubagentHandback" not in named
    with then("it keeps the Bash group, adds a group for the named tools, and one group for every other tool"):
        matchers = [group["matcher"] for group in groups]
        assert matchers[:2] == ["Bash", named_matcher(named)] and len(matchers) == 3
        for group in groups:
            assert [hook["command"].split()[-1] for hook in group["hooks"]] == ["PreToolUse"]
    with and_("no tool name matches two groups, and Monitor matches none"):
        other = re.compile(matchers[2])
        for name in ("WebFetch", "BashOutput", "MonitorX", "AgentX", "ReadX", "EditX", "AskUserQuestionX", "WriteX", "DeleteX"):
            assert other.search(name), name
        for name in ["Bash", "Monitor"] + named:
            assert not other.search(name), name
        for name in ("WebFetch", "NotebookEdit", "TodoWrite", "ReadX", "AgentX", "mcp__web__Read") + tuple(named):
            assert sum(takes(matcher, name) for matcher in matchers) == 1, name


def test_a_handler_that_names_an_unknown_tool_to_run_in_is_a_tree_error(home):
    with given("hub is installed"):
        home.install()
    with when("a manifest's handler says it runs in a tool hub does not know"):
        home.edit_manifest("chat_names", lambda data: data["handlers"]["PreToolUse"].update(runs_in=["vim"]))
        result = home.step("apply", check=False)
    with then("apply stops and names the part and the field"):
        assert result.returncode == 1
        assert "chat_names" in result.stderr and "runs_in" in result.stderr and "vim" in result.stderr


# the context budget

class Transcript:
    """A Claude Code transcript the test writes, one assistant line per step."""

    def __init__(self, path, brief="Do the job."):
        self.path = path
        self.steps = 0
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.write({"type": "user", "message": {"role": "user", "content": brief}})

    def write(self, record):
        with open(self.path, "a") as handle:
            handle.write(json.dumps(record) + "\n")

    def step(self, context, model="claude-sonnet-4-6", copies=1, output=None, sidechain=None):
        """One model reply at a context size in tokens. copies writes the same reply on more lines.

        output is the reply's own output tokens. Only the last copy holds the whole count, and the earlier copies
        hold 1. This is a made-up case that checks the largest count is taken. In real transcripts every copy holds
        the same count. sidechain writes the isSidechain field with that value.
        """
        self.steps += 1
        usage = {"input_tokens": 10, "cache_read_input_tokens": context - 1010, "cache_creation_input_tokens": 1000}
        for copy in range(copies):
            counted = usage if output is None else {**usage, "output_tokens": output if copy == copies - 1 else 1}
            record = {"type": "assistant", "requestId": f"req_{self.steps}",
                      "message": {"id": f"msg_{self.steps}", "model": model, "usage": counted}}
            self.write(record if sidechain is None else {**record, "isSidechain": sidechain})

    def steps_at(self, count, context):
        for _ in range(count):
            self.step(context)

    def compaction(self):
        self.write({"type": "system", "subtype": "compact_boundary"})


def main_transcript(home, session="00000000-0000-4000-8000-000000000001"):
    return os.path.join(home.root, ".claude", "projects", "-work", session + ".jsonl")


def agent_transcript(home, agent_id="a0000000000000001", brief="Do the job."):
    main = main_transcript(home)
    return Transcript(os.path.join(main[:-len(".jsonl")], "subagents", f"agent-{agent_id}.jsonl"), brief)


def tool_call(home, agent_id="a0000000000000001", named_path=True, session="00000000-0000-4000-8000-000000000001"):
    """One Read call through the real hook, from an agent, or from the main chat when agent_id is None."""
    data = load_fixture("claude_code", "PreToolUse.SubagentHandback.json")
    data.update(cwd=home.work, transcript_path=main_transcript(home, session), session_id=session, tool_name="Read",
                tool_input={"file_path": os.path.join(home.work, "notes.md")},
                tool_use_id=f"toolu_read_{next(CALL_IDS):06d}")
    data.pop("agent_transcript_path")
    if agent_id is None:
        data.pop("agent_id")
        data.pop("agent_type")
    else:
        data["agent_id"] = agent_id
        if named_path:
            data["agent_transcript_path"] = agent_transcript_path(home, agent_id)
    return home.send("claude_code", "PreToolUse", data)


def agent_transcript_path(home, agent_id):
    return os.path.join(main_transcript(home)[:-len(".jsonl")], "subagents", f"agent-{agent_id}.jsonl")


def budget_signals(home, flag):
    return [line["signal"] for line in home.signals() if line["flag"] == flag]


JUMP = "context_budget.step_jump"


def test_an_agent_is_reminded_once_each_time_its_context_crosses_a_point(home):
    with given("hub is installed with the context budget turned off, and an agent is at 135k context"):
        home.install_without("context_budget")
        assert not home.show()["flags"]["context_budget"]["runs"]
    with and_("the step jump reminder is off, since each step here stands for many replies"):
        home.step("off", JUMP)
        transcript = agent_transcript(home)
        transcript.step(60000)
        transcript.step(135000)
        off = tool_call(home)
    with then("nothing is said while it is off"):
        assert off.ran and not off.context
    with when("the user switches the budget on and the agent makes its next call"):
        home.step("on", "context_budget")
        result = tool_call(home)
    with then("it gets one reminder with its size and steps, asking for a hand-back at the next safe point"):
        assert result.ran
        assert "135k context after 2 steps" in result.context
        assert "next safe point" in result.context and "Never stop work half done" in result.context
        assert "(context_budget.agent_tokens)" in result.context
        assert budget_signals(home, "context_budget.agent_tokens") == ["reminded"]
    with and_("the next call with no new step says nothing again"):
        assert not tool_call(home).context
    with when("the agent grows to 170k, then to 185k"):
        transcript.step(170000)
        at_170 = tool_call(home)
        transcript.step(185000)
        at_185 = tool_call(home)
    with then("only the call past 180k reminds it, 50k after the first point"):
        assert not at_170.context
        assert "185k context after 4 steps" in at_185.context
    with when("the user moves the first point to 200k and the every gap to 10k"):
        home.step("set", "context_budget.agent_tokens.at", "200000")
        home.step("set", "context_budget.agent_tokens.every", "10000")
        transcript.step(195000)
        before = tool_call(home)
        transcript.step(211000)
        after = tool_call(home)
    with then("the reminder follows the new points"):
        assert not before.context and "211k context" in after.context
    with when("the user switches the agent reminder off"):
        home.step("off", "context_budget.agent_tokens")
        transcript.step(260000)
    with then("the agent is not reminded"):
        assert not tool_call(home).context


def test_a_reminder_that_fails_names_itself_in_the_log_and_a_damaged_state_file_starts_over(home):
    with given("the context budget is on, and an agent made its first call at 60k context"):
        home.install()
        transcript = agent_transcript(home)
        transcript.step(60000)
        tool_call(home)
        [name] = [name for name in os.listdir(os.path.join(home.state, "context_budget")) if name.endswith(".json")]
    with when("what hub keeps for the agent loses its end, and the agent grows to 135k"):
        with open(os.path.join(home.state, "context_budget", name), "w") as handle:
            handle.write('{"offset": 12')
        transcript.step(135000)
        result = tool_call(home)
    with then("the count starts over, and the agent gets its reminder with no error"):
        assert "135k context after 2 steps" in result.context and home.errors() == ""
    with when("the transcript holds a token count in a shape hub does not know"):
        transcript.write({"type": "assistant", "requestId": "req_new", "message": {
            "id": "msg_new", "model": "claude-sonnet-4-6", "usage": {"input_tokens": {"text": 10}}}})
        data = load_fixture("claude_code", "PreToolUse.SubagentHandback.json")
        data.update(cwd=home.work, transcript_path=main_transcript(home), agent_id="a0000000000000001",
                    agent_transcript_path=agent_transcript_path(home, "a0000000000000001"), tool_name="Read",
                    tool_input={"file_path": os.path.join(home.work, "notes.md")}, tool_use_id="toolu_read_unknown_shape")
        failed = home.send("claude_code", "PreToolUse", data, errors_expected=True)
    with then("the call runs, and errors.log names the part and the error"):
        assert failed.ran and not failed.context
        assert "dispatch context_budget\n" in home.errors() and "TypeError" in home.errors()


def test_a_brief_can_move_the_first_reminder_up_to_a_cap(home):
    with given("the budget is on and an agent's brief sets its hand-back point to 180k"):
        home.install()
        home.step("on", "context_budget")
        transcript = agent_transcript(home, brief="Read the docs.\nHand-back point: 180k\nThen report.")
        transcript.step(135000)
        at_135 = tool_call(home)
        transcript.step(152000)
        at_152 = tool_call(home)
    with then("130k passes without a word and the default 150k cap reminds it, not 180k"):
        assert not at_135.context
        assert "152k context" in at_152.context
    with given("another agent whose brief asks for 300,000, a close spelling over the cap"):
        other = agent_transcript(home, agent_id="a0000000000000003",
                                 brief=[{"type": "text", "text": "Handback point: 300,000"}])
        other.step(190000)
        at_190 = tool_call(home, agent_id="a0000000000000003")
    with then("the point is held at the 150k default cap"):
        assert "190k context" in at_190.context
    with when("the user raises the cap to 250k and a fourth agent's brief asks for 180k"):
        home.step("set", "context_budget.brief_point.max", "250000")
        fourth = agent_transcript(home, agent_id="a0000000000000005", brief="Hand-back point: 180k")
        fourth.step(160000)
        at_160 = tool_call(home, agent_id="a0000000000000005")
        fourth.step(185000)
        at_185 = tool_call(home, agent_id="a0000000000000005")
    with then("the user's own cap is kept and the brief's 180k holds"):
        assert not at_160.context and "185k context" in at_185.context
    with when("the user switches brief points off and a third agent's brief sets 180k"):
        home.step("off", "context_budget.brief_point")
        third = agent_transcript(home, agent_id="a0000000000000004", brief="Hand back point: 180k")
        third.step(135000)
    with then("the brief is ignored and the agent is reminded at 130k"):
        assert "135k context" in tool_call(home, agent_id="a0000000000000004").context


def test_an_agent_is_reminded_when_its_steps_cross_a_point_even_with_a_small_context(home):
    with given("the budget is on and an agent has made 148 steps at 50k"):
        home.install()
        home.step("on", "context_budget")
        transcript = agent_transcript(home)
        transcript.steps_at(148, 50000)
        assert not tool_call(home).context
    with when("its next three replies arrive before one call, one written on three lines, one by a stand-in model"):
        transcript.step(51000, copies=3)
        transcript.write({"type": "assistant", "requestId": "req_fake",
                          "message": {"id": "msg_fake", "model": "<synthetic>", "usage": {"input_tokens": 1}}})
        transcript.step(52000)
        transcript.step(53000)
        result = tool_call(home)
    with then("the jump over 150 reminds it once, counting each reply once and the stand-in not at all"):
        assert "53k context after 151 steps" in result.context
        assert "(context_budget.steps)" in result.context
        assert budget_signals(home, "context_budget.steps") == ["reminded"]
    with when("it goes on to 199 steps, then to 200"):
        transcript.steps_at(48, 50000)
        at_199 = tool_call(home)
        transcript.step(50000)
        at_200 = tool_call(home)
    with then("only the call at 200 reminds it"):
        assert not at_199.context and "after 200 steps" in at_200.context


def test_the_main_chat_is_reminded_to_hand_reading_to_agents(home):
    with given("the budget is on and the main chat is at 100k"):
        home.install()
        home.step("on", "context_budget")
        home.step("off", JUMP)  # each step here stands for many replies, and the step jump has its own scenario
        main = Transcript(main_transcript(home))
        main.step(70000)
        main.step(100000)
        assert not tool_call(home, agent_id=None).context
    with when("it climbs past 120k"):
        main.step(125000)
        result = tool_call(home, agent_id=None)
    with then("it gets one reminder that names the main chat"):
        assert "The main chat is at 125k context" in result.context
        assert "Hand bigger reading to agents" in result.context and "(context_budget.main_tokens)" in result.context
        assert not tool_call(home, agent_id=None).context
    with when("it grows to 200k, then 230k"):
        main.step(200000)
        at_200 = tool_call(home, agent_id=None)
        main.step(230000)
        at_230 = tool_call(home, agent_id=None)
    with then("only 230k reminds it, 100k after the first point"):
        assert not at_200.context and "230k context" in at_230.context
    with when("the user switches the main chat reminder off"):
        home.step("off", "context_budget.main_tokens")
        main.step(340000)
    with then("the main chat is not reminded"):
        assert not tool_call(home, agent_id=None).context


def test_a_step_that_adds_far_more_than_a_normal_read_tells_that_chat_once_and_normal_steps_stay_quiet(home):
    with given("hub is installed and the main chat is at 20k"):
        home.install()
        assert home.show()["flags"][JUMP]["runs"]
        main = Transcript(main_transcript(home))
        main.step(20000)
        assert not tool_call(home, agent_id=None).context
    with when("a step adds 10k"):
        main.step(30000)
        small = tool_call(home, agent_id=None)
    with then("nothing is said"):
        assert not small.context
    with when("the next step adds 45k"):
        main.step(75000)
        jumped = tool_call(home, agent_id=None)
    with then("the chat is told it grew by 45k in one step, with the switch name, and the signal is reminded"):
        assert jumped.context == ("This chat's context grew by 45k tokens in one step, and every later step reads "
                                  "them again. If you need only part of what came in, take only that part next time, "
                                  "such as a line range, a search or an agent's summary. If you need all of it, go "
                                  f"on. ({JUMP})")
        assert budget_signals(home, JUMP) == ["reminded"]
    with and_("the next call with no new step says nothing again"):
        assert not tool_call(home, agent_id=None).context
    with when("a reply writes 8k of output, and the next step is 42k bigger only because it holds that output"):
        main.step(77000, output=8000)
        main.step(119000)
        output_only = tool_call(home, agent_id=None)
    with then("nothing is said, since the step itself added 34k"):
        assert not output_only.context
    with when("a large step sits only in sidechain lines of the main chat's transcript"):
        main.step(2000, sidechain=True)
        main.step(50000, sidechain=True)
        main.step(119500, sidechain=False)
        sidechain = tool_call(home, agent_id=None)
    with then("nothing is said, since those lines are not the main chat's own steps"):
        assert not sidechain.context
    with when("hub first reads another main chat whose transcript already holds a 45k step"):
        other = "00000000-0000-4000-8000-000000000002"
        late = Transcript(main_transcript(home, other))
        late.step(10000)
        late.step(55000)
        first_read = tool_call(home, agent_id=None, session=other)
    with then("nothing is said, since that step came before hub read the chat"):
        assert not first_read.context
    with when("an agent whose own lines all carry isSidechain makes a call at 20k, then one step grows it by 45k"):
        agent = agent_transcript(home)
        agent.step(20000, sidechain=True)
        assert not tool_call(home).context
        agent.step(65000, sidechain=True)
        agent_jump = tool_call(home)
    with then("the agent gets the reminder, and it names the agent"):
        assert agent_jump.context.startswith("This agent's context grew by 45k tokens in one step")
        assert agent_jump.context.endswith(f"go on. ({JUMP})")
        assert budget_signals(home, JUMP) == ["reminded", "reminded"]
    with when("a reply is written on two lines and only the second holds its 3k output, then a step is 42k bigger"):
        agent.step(70000, copies=2, output=3000, sidechain=True)
        agent.step(112000, sidechain=True)
        copies = tool_call(home)
    with then("the reply counts once with its whole output, so the step added 39k and nothing is said"):
        assert not copies.context
    with when("another agent's first read finds it at 60k"):
        fresh = agent_transcript(home, agent_id="a0000000000000003")
        fresh.step(60000)
        first_agent_read = tool_call(home, agent_id="a0000000000000003")
    with then("nothing is said, since there is no step before it"):
        assert not first_agent_read.context
    with when("the first agent is compacted and starts again at 30k, then grows by 20k"):
        agent.compaction()
        agent.step(30000, sidechain=True)
        compacted = tool_call(home)
        agent.step(50000, sidechain=True)
        after_compaction = tool_call(home)
    with then("only the compaction note comes, and no jump reminder"):
        assert "(context_budget.compaction_note)" in compacted.context and JUMP not in compacted.context
        assert not after_compaction.context
    with when("the user sets the jump to 60000 tokens and a step adds 45k"):
        home.step("set", f"{JUMP}.tokens", "60000")
        agent.step(95000, sidechain=True)
        raised = tool_call(home)
    with then("nothing is said"):
        assert not raised.context
    with when("the user sets the jump back to 40000, switches it off, and a step adds 45k past the agent's 130k point"):
        home.step("set", f"{JUMP}.tokens", "40000")
        home.step("off", JUMP)
        agent.step(140000, sidechain=True)
        switched_off = tool_call(home)
    with then("no jump reminder comes, and the rest of the budget still runs"):
        assert JUMP not in switched_off.context
        assert "140k context" in switched_off.context and "(context_budget.agent_tokens)" in switched_off.context
        assert budget_signals(home, JUMP) == ["reminded", "reminded"]
        assert not home.errors(), home.errors()


def test_a_compacted_agent_gets_a_note_with_its_full_transcript(home):
    with given("the budget is on and an agent at 60k"):
        home.install()
        home.step("on", "context_budget")
        transcript = agent_transcript(home)
        transcript.step(60000)
        assert not tool_call(home).context
    with when("its context is compacted"):
        transcript.compaction()
        transcript.step(40000)
        result = tool_call(home)
    with then("its next call gets a note with the path of its full transcript, once"):
        assert "compacted" in result.context and transcript.path in result.context
        assert "(context_budget.compaction_note)" in result.context
        assert budget_signals(home, "context_budget.compaction_note") == ["noted"]
        assert not tool_call(home).context
    with when("the user switches the note off and the agent is compacted again"):
        home.step("off", "context_budget.compaction_note")
        transcript.compaction()
        transcript.step(41000)
    with then("no note comes"):
        assert not tool_call(home).context


def test_models_the_user_lists_get_no_hand_back_reminder_but_still_get_the_note(home):
    with given("the budget is on and the user skips models whose name starts with claude-opus"):
        home.install()
        home.step("on", "context_budget")
        home.step("set", "context_budget.skip_models", "claude-opus")
    with when("an agent on such a model passes 130k and is compacted"):
        transcript = agent_transcript(home)
        transcript.step(135000, model="claude-opus-4-1")
        quiet = tool_call(home)
        transcript.compaction()
        transcript.step(50000, model="claude-opus-4-1")
        noted = tool_call(home)
    with then("it gets no reminder, but it gets the note"):
        assert not quiet.context
        assert "compacted" in noted.context and "context_budget.agent_tokens" not in noted.context
    with and_("an agent on another model is still reminded"):
        other = agent_transcript(home, agent_id="a0000000000000005")
        other.step(135000)
        assert "135k context" in tool_call(home, agent_id="a0000000000000005").context


def test_the_budget_finds_an_agent_transcript_by_its_usual_path_and_stays_quiet_without_one(home):
    with given("the budget is on"):
        home.install()
        home.step("on", "context_budget")
    with when("an agent call has no transcript path of its own, and its file sits where Claude Code keeps it"):
        transcript = agent_transcript(home, agent_id="a0000000000000006")
        transcript.step(140000)
        result = tool_call(home, agent_id="a0000000000000006", named_path=False)
    with then("the budget reads that file"):
        assert "140k context" in result.context
    with when("an agent has no transcript at all, and the main chat has none either"):
        missing = tool_call(home, agent_id="a0000000000000007")
        main = tool_call(home, agent_id=None)
    with then("both calls run with nothing said and no error"):
        assert missing.ran and not missing.context and main.ran and not main.context
    with when("a transcript has a broken line"):
        broken = agent_transcript(home, agent_id="a0000000000000008")
        with open(broken.path, "a") as handle:
            handle.write("{broken\n")
        broken.step(150000)
    with then("the line is skipped and the rest still counts"):
        assert "150k context" in tool_call(home, agent_id="a0000000000000008").context
    with when("an agent's saved state is damaged, and it then passes 130k"):
        damaged = agent_transcript(home, agent_id="a0000000000000009")
        damaged.step(60000)
        assert not tool_call(home, agent_id="a0000000000000009").context
        home.write_json(os.path.join(home.state, "context_budget", "a0000000000000009.json"), {"offset": 3})
        damaged.step(140000)
        result = tool_call(home, agent_id="a0000000000000009")
    with then("the budget reads the transcript again and still reminds it, with no error"):
        assert result.ran and "140k context" in result.context
    for agent_id, shape, message in (("a0000000000000010", "plain text", "Hand-back point: 180k"),
                                     ("a0000000000000011", "a list", ["Hand-back point: 180k"])):
        with when(f"an agent's brief record holds its message as {shape}, not an object, and it passes 130k"):
            odd = agent_transcript(home, agent_id=agent_id)
            with open(odd.path, "w") as handle:
                handle.write(json.dumps({"type": "user", "message": message}) + "\n")
            odd.step(135000)
            result = tool_call(home, agent_id=agent_id)
        with then("the brief counts as setting no point, so the usual 130k reminder comes, with no error"):
            assert result.ran and "135k context" in result.context


def agent_stop(home, agent_id):
    """The end of an agent, through the shell check that starts the dispatcher."""
    data = load_fixture("claude_code", "SubagentStop.json")
    data.update(cwd=home.work, transcript_path=main_transcript(home), agent_id=agent_id,
                agent_transcript_path=agent_transcript_path(home, agent_id))
    home.run(["sh", os.path.join(home.plugin, "lib", "hub", "pre_check.sh"), "SubagentStop"], stdin=json.dumps(data))


def test_each_reminded_agent_is_judged_at_most_once_by_whether_it_ends_within_ten_replies(home):
    tokens, steps = "context_budget.agent_tokens", "context_budget.steps"

    def outcomes(flag=tokens):
        return [signal for signal in budget_signals(home, flag) if signal != "reminded"]

    def reminded_agent(agent_id, brief="Do the job.", context=135000):
        transcript = agent_transcript(home, agent_id, brief)
        transcript.step(context)
        assert f"({tokens})" in tool_call(home, agent_id).context
        return transcript

    with given("hub is installed, and an agent got its reminder"):
        home.install()
        stubborn = "a0000000000000021"
        transcript = reminded_agent(stubborn)
    with when("it takes nine more replies"):
        transcript.steps_at(9, 140000)
        tool_call(home, stubborn)
    with then("it is not judged yet"):
        assert outcomes() == []
    with when("it takes the tenth, which also brings its second reminder, then ten more, and ends"):
        transcript.step(185000)
        assert "185k context" in tool_call(home, stubborn).context
        assert outcomes() == ["not_followed"]
        transcript.steps_at(10, 186000)
        tool_call(home, stubborn)
        agent_stop(home, stubborn)
    with then("it counts once, as not followed"):
        assert outcomes() == ["not_followed"]
    with when("a second agent ends three replies after its reminder, and its end comes twice"):
        quick = "a0000000000000022"
        reminded_agent(quick).steps_at(3, 136000)
        tool_call(home, quick)
        agent_stop(home, quick)
        agent_stop(home, quick)
    with then("it counts once, as followed"):
        assert outcomes() == ["not_followed", "followed"]
    with when("a third agent is compacted after its reminder, goes on for ten replies and ends"):
        compacted = "a0000000000000023"
        transcript = reminded_agent(compacted)
        transcript.compaction()
        transcript.steps_at(10, 60000)
        tool_call(home, compacted)
        agent_stop(home, compacted)
    with and_("a fourth agent is still at work five replies after its reminder"):
        running = "a0000000000000024"
        reminded_agent(running).steps_at(5, 136000)
        tool_call(home, running)
    with and_("a fifth agent, whose brief allows 170k, is reminded at the 150k cap, goes on to 165k and ends"):
        allowed = "a0000000000000025"
        reminded_agent(allowed, "Hand-back point: 170k", context=155000).steps_at(12, 165000)
        tool_call(home, allowed)
        agent_stop(home, allowed)
    with and_("an agent that hub never saw ends"):
        agent_stop(home, "a0000000000000026")
    with then("none of them is judged"):
        assert outcomes() == ["not_followed", "followed"]
    with when("the stored reminder of the agent still at work is damaged, and it goes on"):
        path = os.path.join(home.state, "context_budget", f"{running}.json")
        state = json.loads(read(path))
        assert state["asked"]
        home.write_json(path, dict(state, asked={tokens: "soon"}))
        tool_call(home, running)
    with then("hub drops the damaged entry, and nothing failed"):
        assert json.loads(read(path))["asked"] == {} and home.errors() == ""
    with when("an agent with a small context gets the step reminder and ends"):
        many_steps = "a0000000000000027"
        agent_transcript(home, many_steps).steps_at(150, 50000)
        assert f"({steps})" in tool_call(home, many_steps).context
        agent_stop(home, many_steps)
    with then("the step reminder counts as followed, the size reminder is untouched, and nothing failed"):
        assert outcomes(steps) == ["followed"] and outcomes() == ["not_followed", "followed"]
        assert home.errors() == ""


# the ledger and memory size reminder

DAY = 24 * 3600
TODAY = "2026-11-20T10:00:00Z"
TOMORROW = "2026-11-21T10:00:00Z"
TODAY_SECONDS = 1795168800  # TODAY as seconds since 1970


def project_folder(home):
    return os.path.dirname(main_transcript(home))


def write_ledger(home, lines, padding=0):
    os.makedirs(project_folder(home), exist_ok=True)
    with open(os.path.join(project_folder(home), "ledger.md"), "w") as handle:
        handle.write("\n".join(lines) + "\n" + "x" * padding + "\n")


def write_notes(home, count, size=100, stale=0, index_size=200):
    """count memory notes of size bytes, the first stale of them untouched for 61 days, and a MEMORY.md index."""
    folder = os.path.join(project_folder(home), "memory")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "MEMORY.md"), "w") as handle:
        handle.write("i" * index_size)
    for number in range(count):
        path = os.path.join(folder, f"note-{number:02d}.md")
        with open(path, "w") as handle:
            handle.write("n" * size)
        touched = TODAY_SECONDS - (61 * DAY if number < stale else DAY)
        os.utime(path, (touched, touched))


def main_call(home, at, session="00000000-0000-4000-8000-000000000001"):
    """One call from the main chat of a session at a fixed time, with a transcript that has one small step."""
    home.env["HUB_TEST_NOW"] = at
    if not os.path.exists(main_transcript(home, session)):
        Transcript(main_transcript(home, session)).step(20000)
    return tool_call(home, agent_id=None, session=session)


def test_the_main_chat_is_told_once_a_day_when_the_ledger_outgrows_its_limits(home):
    with given("hub is installed with the budget turned off, and the project ledger is 30k bytes with old dated entries"):
        home.install_without("context_budget")
        write_ledger(home, ["# Ledger", "- 2026-10-30 an old item", "- 3 Okt: an old German date",
                            "- 2 Mai: German May", "- 5. März: German March", "- 6 Mrz short German March",
                            "## 1 Nov 2026", "- 12 Dec, which in November means last December",
                            "- 2026-11-18 a fresh item", "- 18 Nov fresh too"], padding=30000)
    with when("the main chat makes a call while the budget is off"):
        off = main_call(home, TODAY)
    with then("nothing is said"):
        assert off.ran and not off.context
    with when("the user switches the budget on and the main chat makes its next call"):
        home.step("on", "context_budget")
        result = main_call(home, TODAY)
    with then("it gets one reminder that names the ledger's size, its limit and the old entries"):
        assert "ledger.md is 30k bytes, over the 24k limit" in result.context
        assert "ledger.md has 7 entries dated more than 14 days ago" in result.context
        assert "long-term value, not by date" in result.context and "changes no file" in result.context
        assert "(context_budget.store_size)" in result.context
        assert budget_signals(home, "context_budget.store_size") == ["reminded"]
        assert "The memory folder has" not in result.context and "MEMORY.md" not in result.context
    with and_("the ledger is left as it was"):
        assert os.path.getsize(os.path.join(project_folder(home), "ledger.md")) > 30000
    with when("the same chat and a second chat in the same project call again on the same day"):
        again = main_call(home, TODAY)
        other_chat = main_call(home, TODAY, session="00000000-0000-4000-8000-000000000002")
    with then("neither is told again, so only one chat prunes the ledger"):
        assert not again.context and not other_chat.context
    with when("an agent makes a call on the next day"):
        home.env["HUB_TEST_NOW"] = TOMORROW
        agent_transcript(home).step(20000)
        agent = tool_call(home)
    with then("the agent is not told, since the reminder is for the main chat"):
        assert agent.ran and not agent.context
    with when("the main chat calls on the next day"):
        next_day = main_call(home, TOMORROW, session="00000000-0000-4000-8000-000000000002")
    with then("it is told once again"):
        assert "ledger.md is 30k bytes" in next_day.context
    with when("the user switches the size reminder off and a day passes"):
        home.step("off", "context_budget.store_size")
        switched_off = main_call(home, "2026-11-22T10:00:00Z")
    with then("nothing is said, while the rest of the budget still runs"):
        assert switched_off.ran and not switched_off.context
        assert home.show()["flags"]["context_budget"]["runs"]


def test_the_main_chat_is_told_when_the_memory_folder_outgrows_its_limits_and_the_limits_can_move(home):
    with given("the budget is on, the project has no ledger, memory holds 22 notes of 3k bytes, 2 of them stale, "
               "and the index is 22k bytes, near the 25KB that Claude Code loads"):
        home.install()
        home.step("on", "context_budget")
        write_notes(home, 22, size=3000, stale=2, index_size=22000)
    with when("the main chat makes a call"):
        result = main_call(home, TODAY)
    with then("it is told the note count and size, the big index and the stale notes, and nothing about a ledger"):
        assert "The memory folder has 22 notes and 66k bytes, over the limit of 20 notes and 60k bytes." in result.context
        assert "MEMORY.md is 22k bytes, over the 20k limit." in result.context
        assert "2 memory notes have not changed in more than 60 days" in result.context
        assert "ledger.md" not in result.context
        assert "(context_budget.store_size)" in result.context
    with when("the user raises the note limits, turns the stale check off with 0, and a day passes"):
        home.step("set", "context_budget.store_size.notes", "30")
        home.step("set", "context_budget.store_size.notes_bytes", "100000")
        home.step("set", "context_budget.store_size.note_days", "0")
        next_day = main_call(home, TOMORROW)
    with then("only the index is still over its limit"):
        assert "MEMORY.md is 22k bytes, over the 20k limit." in next_day.context
        assert "The memory folder has" not in next_day.context and "not changed" not in next_day.context
    with when("the user names another ledger file, which is over its limit, and a day passes"):
        home.step("set", "context_budget.store_size.ledger", "STATE.md")
        with open(os.path.join(project_folder(home), "STATE.md"), "w") as handle:
            handle.write("s" * 25000)
        renamed = main_call(home, "2026-11-22T10:00:00Z")
    with then("the reminder reads that file"):
        assert "STATE.md is 25k bytes, over the 24k limit" in renamed.context


def test_the_size_reminder_stays_quiet_when_all_is_under_the_limits_or_the_files_are_missing(home):
    with given("the budget is on, the ledger is small with fresh dates, and memory holds 5 small fresh notes "
               "and a normal 8k index"):
        home.install()
        home.step("on", "context_budget")
        write_ledger(home, ["# Ledger", "- 2026-11-19 fresh", "- 17 Nov fresh"])
        write_notes(home, 5, index_size=8000)
    with when("the main chat makes a call"):
        under = main_call(home, TODAY)
    with then("nothing is said"):
        assert under.ran and not under.context
    with given("a second project with no ledger and no memory folder"):
        empty_session = "00000000-0000-4000-8000-000000000003"
        transcript = os.path.join(home.root, ".claude", "projects", "-empty", empty_session + ".jsonl")
        Transcript(transcript).step(20000)
    with when("its main chat makes a call"):
        home.env["HUB_TEST_NOW"] = TODAY
        data = load_fixture("claude_code", "PreToolUse.SubagentHandback.json")
        data.update(cwd=home.work, transcript_path=transcript, session_id=empty_session, tool_name="Read",
                    tool_input={"file_path": os.path.join(home.work, "notes.md")}, tool_use_id="toolu_empty_000001")
        for name in ("agent_transcript_path", "agent_id", "agent_type"):
            data.pop(name)
        missing = home.send("claude_code", "PreToolUse", data)
    with then("nothing is said and no error is logged"):
        assert missing.ran and not missing.context
        assert not home.errors(), home.errors()
    with given("a third project whose ledger is a folder and whose memory is a file, so neither can be read"):
        odd_session = "00000000-0000-4000-8000-000000000004"
        odd = os.path.join(home.root, ".claude", "projects", "-odd")
        os.makedirs(os.path.join(odd, "ledger.md"))
        with open(os.path.join(odd, "memory"), "w") as handle:
            handle.write("not a folder")
        Transcript(os.path.join(odd, odd_session + ".jsonl")).step(20000)
        data.update(transcript_path=os.path.join(odd, odd_session + ".jsonl"), session_id=odd_session,
                    tool_use_id="toolu_odd_000001")
    with when("its main chat makes a call"):
        unreadable = home.send("claude_code", "PreToolUse", data)
    with then("nothing is said and no error is logged"):
        assert unreadable.ran and not unreadable.context
        assert not home.errors(), home.errors()


def test_the_context_budget_runs_by_default(home):
    with given("hub is installed"):
        home.install()
    with then("it runs"):
        assert home.show()["flags"]["context_budget"]["runs"]
    with and_("it ships on, in the tiers family"):
        with open(os.path.join(PLUGIN, "parts", "context_budget", "part.json")) as handle:
            data = json.load(handle)
        assert (data["default"], data["family"]) == ("on", "tiers")

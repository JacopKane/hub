"""Which hooks start the dispatcher, and when the group for every other tool starts Python."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN, HookResult, load_fixture
from steps import and_, given, then, when
from test_other_tiers import agent_transcript, agent_transcript_path, main_transcript, named_matcher, takes

EVERY_TOOL_PARTS = "every_tool_parts"
# The one event whose hook is not the dispatcher. It prints hub's rules for agents (agent_hook.py).
AGENT_START = "SubagentStart"
POST_TOOL_PARTS = "post_tool_parts"
EVENT_MARKERS = {"PostToolUse": os.path.join(POST_TOOL_PARTS, "Read"), "Stop": "stop_parts"}
USER_PROMPT_PARTS = "user_prompt_parts"
TOOL_PARTS, MARKERS_DONE = "tool_parts", "markers_done"
# Parts whose hooks start Python on ordinary calls, prompts and reply ends. Without them only parts that
# sleep stay, such as the coordinator, so a test can see which one part starts the dispatcher.
AWAKE_PARTS = ("away_guard", "chat_board", "chat_names", "context_budget", "knowledge_only", "path_rules",
               "permission_relay", "restart", "task_list")


def test_the_hooks_file_starts_the_dispatcher_only_for_the_tools_parts_handle():
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import tree

    with given("the shipped parts and the hooks file"):
        parts = tree.load(os.path.join(PLUGIN, "parts"))
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as handle:
            claude = json.load(handle)["hooks"]

    def tools_by_event(tool):
        found = {}
        for part in parts.parts:
            if tool in part.runs_in:
                for event, spec in part.handlers.items():
                    if tree.handler_runs_in(spec, tool):
                        found.setdefault(event, set()).update(spec.get("tools", []))
        return {event: sorted(names) for event, names in found.items()}

    def every_tool_events(tool):
        """The events where a part that runs in the tool names some tools and another handles every tool."""
        found = set()
        for part in parts.parts:
            if tool in part.runs_in:
                for event, spec in part.handlers.items():
                    if tree.handler_runs_in(spec, tool) and not spec.get("tools"):
                        found.add(event)
        return found

    claude_tools = tools_by_event("claude_code")
    claude_every = every_tool_events("claude_code")
    with then("the hooks file has an entry only for the events the parts handle, and SubagentStart"):
        assert set(claude) == set(claude_tools) | {AGENT_START}
    with and_("SubagentStart starts only the agent hook, for every agent type, and no dispatcher"):
        assert [(entry["matcher"], [hook["command"] for hook in entry["hooks"]]) for entry in claude[AGENT_START]] \
            == [("", ['python3 -I "${CLAUDE_PLUGIN_ROOT}/lib/hub/agent_hook.py"'])]
    for event, tools in sorted(claude_tools.items()):
        if event == "PreToolUse":
            named = [name for name in tools if name != "Bash"]
            with then("PreToolUse has the Bash entry, one entry for the other tools a part names, "
                      "and one for every other tool except Monitor"):
                matchers = [entry.get("matcher") for entry in claude[event]]
                assert matchers[:2] == ["Bash", named_matcher(named)] and len(matchers) == 3
                every_other = re.compile(matchers[2])
                for name in tools + ["Read", "Edit", "Monitor", "WebFetch", "NotebookEdit"]:
                    hits = [name == "Bash", takes(matchers[1], name), bool(every_other.search(name))]
                    assert sum(hits) == (0 if name == "Monitor" else 1), name
        elif event == "PostToolUse" and tools and event in claude_every:
            with then("PostToolUse has one entry for the tools a part names and one for every other tool, "
                      "for the part that handles every tool"):
                matchers = [entry.get("matcher") for entry in claude[event]]
                assert matchers[0] == "|".join(tools) and len(matchers) == 2
                every_other = re.compile(matchers[1])
                for name in tools + ["Bash", "Agent", "Monitor", "WebFetch", "mcp__search__query"]:
                    hits = [name in tools, bool(every_other.search(name))]
                    assert sum(hits) == 1, name
                commands = [hook["command"] for entry in claude[event] for hook in entry["hooks"]]
                assert commands[0].endswith("pre_check.sh\" PostToolUse")
                assert commands[1].endswith("pre_check.sh\" PostToolUse every")
        else:
            named = [] if event in claude_every else tools
            with then(f"Claude Code's {event} entry matches exactly {', '.join(named) or 'every call'}"):
                assert [entry.get("matcher") for entry in claude[event]] == ["|".join(named)]


class EveryToolGroup:
    """One of Claude Code's hook groups, run as Claude Code runs it.

    By default the PreToolUse group for every other tool. PATH holds only
    shims for sh, cat, tr and python3, which log each start and run the real
    program. The python3 shim gives the dispatcher the full PATH back. Each group
    has its own log, since one event can have two groups.
    """

    def __init__(self, home, event="PreToolUse", index=2):
        self.home = home
        with open(os.path.join(home.plugin, "hooks", "hooks.json")) as handle:
            groups = json.load(handle)["hooks"][event]
        [self.command] = [hook["command"] for hook in groups[index]["hooks"]]
        folder = os.path.join(home.root, f"probe-bin-{event}-{index}")
        os.makedirs(folder)
        self.starts = os.path.join(home.root, f"starts-{event}-{index}.log")
        shims = {"sh": "exec /bin/sh \"$@\"", "cat": "exec /bin/cat \"$@\"", "tr": "exec /usr/bin/tr \"$@\"",
                 "python3": f'PATH="{home.env["PATH"]}" exec "{sys.executable}" "$@"'}
        for name, body in shims.items():
            with open(os.path.join(folder, name), "w") as handle:
                handle.write(f'#!/bin/sh\necho "{name} $*" >> "{self.starts}"\n{body}\n')
            os.chmod(os.path.join(folder, name), 0o755)
        # Only the shims are on PATH, so the check can start nothing else unseen.
        self.env = dict(home.env, CLAUDE_PLUGIN_ROOT=home.plugin, PATH=folder)
        self.calls = 0
        self.errors = []

    def read(self, agent_id, cwd=None):
        """One Read call from an agent. Returns (result, seconds)."""
        self.calls += 1
        data = load_fixture("claude_code", "PreToolUse.SubagentHandback.json")
        data.update(cwd=cwd or self.home.work, transcript_path=main_transcript(self.home), tool_name="Read",
                    tool_input={"file_path": os.path.join(self.home.work, "notes.md")},
                    tool_use_id=f"toolu_every_{self.calls:06d}", agent_id=agent_id,
                    agent_transcript_path=agent_transcript_path(self.home, agent_id))
        return self.send(data)

    def send(self, data):
        """Run the group with one hook input. Returns (result, seconds)."""
        started = time.perf_counter()
        process = subprocess.run(["/bin/sh", "-c", self.command], cwd=data["cwd"], env=self.env,
                                 input=json.dumps(data), capture_output=True, text=True, timeout=60)
        seconds = time.perf_counter() - started
        assert process.returncode == 0, process.stderr
        self.errors.append(process.stderr)
        return HookResult("claude_code", process), seconds

    def programs(self):
        """The names of the programs the group started, in order."""
        if not os.path.exists(self.starts):
            return []
        with open(self.starts) as handle:
            return [line.split(" ", 1)[0] for line in handle]

    def fast_path(self):
        """Whether every call so far started only the shell and cat, and wrote no error."""
        return set(self.programs()) <= {"sh", "cat"} and not any(self.errors)

    def python_starts(self):
        if not os.path.exists(self.starts):
            return 0
        with open(self.starts) as handle:  # the dispatcher's starts, not the Python a part runs in turn
            return sum(1 for line in handle if line.startswith("python3 ") and "/lib/hub/dispatch.py" in line)


def agent_at(home, agent_id, context):
    transcript = agent_transcript(home, agent_id=agent_id)
    transcript.step(context)
    return transcript


def marker(home, name=EVERY_TOOL_PARTS):
    path = os.path.join(home.state, name)
    if not os.path.exists(path):
        return None
    with open(path) as handle:
        return handle.read().split()


def test_the_group_for_every_other_tool_starts_python_only_when_a_part_that_handles_every_tool_may_run(home):
    with given("hub is installed without the parts that answer every call, where no part that handles every tool runs, "
               "and an agent is at 135k context"):
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home)
        agent_at(home, "a0000000000000021", 135000)
    with then("apply leaves no marker in the state folder"):
        assert marker(home) is None
    with when("the agent reads a file nine times through the group"):
        runs = [group.read("a0000000000000021") for _ in range(9)]
    with then("each call ends with no answer, and only the shell and cat start, with no error, since the "
              "coordinator's hooks sleep"):
        assert [result.output for result, _seconds in runs] == [{}] * 9
        assert group.python_starts() == 0 and group.fast_path()

    with when("the user switches the context budget on"):
        home.step("on", "context_budget")
        result, _seconds = group.read("a0000000000000021")
    with then("apply marks it, the group starts the dispatcher, and the agent gets its reminder"):
        assert marker(home) == ["context_budget"]
        assert group.python_starts() == 1 and "135k context" in result.context

    with when("the user switches it off again"):
        home.step("off", "context_budget")
        agent_at(home, "a0000000000000022", 135000)
        result, _seconds = group.read("a0000000000000022")
    with then("the marker is gone and Python does not start"):
        assert marker(home) is None and not result.context and group.python_starts() == 1

    with when("the user turns the budget on by editing hub.json by hand, so no apply ran yet"):
        settings = home.settings()
        settings["flags"]["context_budget"] = {"by": "user", "value": "on"}
        home.write_json(home.user_file, settings)
        later = os.stat(os.path.join(home.state, "resolved.json")).st_mtime + 2
        os.utime(home.user_file, (later, later))
        result, _seconds = group.read("a0000000000000022")
    with then("the group sees settings newer than the last apply and starts the dispatcher, which applies them"):
        assert group.python_starts() == 2 and "135k context" in result.context
        assert marker(home) == ["context_budget"]

    with when("the user's own setting is off, and the repo turns the budget on in its own .hub/hub.json"):
        home.step("off", "context_budget")
        home.write_json(os.path.join(home.work, ".hub", "hub.json"),
                        {"version": 1, "flags": {"context_budget": {"by": "user", "value": "on"}}})
        agent_at(home, "a0000000000000023", 135000)
        nested = os.path.join(home.work, "src")
        os.makedirs(nested)
        result, _seconds = group.read("a0000000000000023", cwd=nested)
    with then("a call from a folder in that repo starts the dispatcher, and the repo's setting reminds the agent"):
        assert marker(home) is None
        assert group.python_starts() == 3 and "135k context" in result.context
    with and_("a call from a folder outside any repo still ends at once"):
        outside = os.path.join(home.root, "loose")
        os.makedirs(outside)
        agent_at(home, "a0000000000000024", 135000)
        result, _seconds = group.read("a0000000000000024", cwd=outside)
        assert not result.context and group.python_starts() == 3


def test_the_post_tool_use_and_stop_groups_start_python_only_when_one_of_their_parts_may_run(home):
    with given("hub is installed without the parts that answer every call, with path_rules and chat_board off"):
        home.install_without(*AWAKE_PARTS)
        groups = {event: EveryToolGroup(home, event, 0) for event in EVENT_MARKERS}
        read_input = load_fixture("claude_code", "PostToolUse.Read.json")
        read_input.update(cwd=home.work, tool_input={"file_path": os.path.join(home.work, "notes.md")})
        stop_input = load_fixture("claude_code", "Stop.json")
        stop_input.update(cwd=home.work, last_assistant_message="Done, see #123.", stop_hook_active=False)
        inputs = {"PostToolUse": read_input, "Stop": stop_input}
    with then("apply marks the reply end for the coordinator alone, and leaves no marker after a read"):
        assert [marker(home, name) for name in EVENT_MARKERS.values()] == [None, ["coordinator"]]
    with when("a file is read and a reply ends, through each group"):
        results = {event: group.send(inputs[event])[0] for event, group in groups.items()}
    with then("each group ends with no answer, and Python never starts, since the coordinator's hooks sleep"):
        assert [result.output for result in results.values()] == [{}, {}]
        assert [group.python_starts() for group in groups.values()] == [0, 0]

    with when("a chat named HUB starts, and both this chat's reply and HUB's reply end"):
        chats = Chats(home)
        try:
            chats.start("HUB", title="HUB")
        finally:
            chats.close()
        topic_end, _seconds = groups["Stop"].send(inputs["Stop"])
        topic_starts = groups["Stop"].python_starts()
        groups["Stop"].send(dict(inputs["Stop"], session_id=SESSIONS["HUB"]))
    with then("only HUB's reply end starts the dispatcher, since the coordinator checks no other chat's reply"):
        assert topic_end.output == {} and topic_starts == 0
        assert groups["Stop"].python_starts() == 1

    with when("the user switches path_rules and chat_board on"):
        home.step("on", "path_rules")
        home.step("on", "chat_board")
        stopped, _seconds = groups["Stop"].send(inputs["Stop"])
        groups["PostToolUse"].send(inputs["PostToolUse"])
    with then("apply marks each part for its group, each group starts the dispatcher, "
              "and chat_board lets the reply end"):
        assert marker(home, EVENT_MARKERS["PostToolUse"]) == ["path_rules"]
        assert sorted(marker(home, EVENT_MARKERS["Stop"])) == ["chat_board", "coordinator"]
        assert [group.python_starts() for group in groups.values()] == [1, 2]
        assert stopped.output.get("decision") is None

    with when("the user switches both off again"):
        home.step("off", "path_rules")
        home.step("off", "chat_board")
        results = {event: group.send(inputs[event])[0] for event, group in groups.items()}
    with then("both parts' marks are gone, and Python does not start again"):
        assert [marker(home, name) for name in EVENT_MARKERS.values()] == [None, ["coordinator"]]
        assert [result.output for result in results.values()] == [{}, {}]
        assert [group.python_starts() for group in groups.values()] == [1, 2]


def test_the_prompt_group_starts_python_for_one_of_its_parts_or_a_notice_that_waits_for_a_chat(home):
    with given("hub is installed without the parts that answer every call, where the only parts that handle a typed prompt are the "
               "coordinator and the sweep, which does nothing outside the coordinator chat, and no chat has its name"):
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home, "UserPromptSubmit", 0)
        typed = load_fixture("claude_code", "UserPromptSubmit.json")
        typed.update(cwd=home.work, prompt="Add the layout test.")
        notices = os.path.join(home.state, "chat_notices")
        handlers = home.state_file("resolved.json")["tools"]["claude_code"]["handlers"]
        assert sorted(entry["part"] for entry in handlers["UserPromptSubmit"]) == ["coordinator", "sweep"]
    with then("apply marks the group for the coordinator alone, since the sweep sleeps by the coordinator's rule"):
        assert marker(home, USER_PROMPT_PARTS) == ["coordinator"]
    with when("the user types a prompt in a chat with no title"):
        result, _seconds = group.send(typed)
    with then("it ends with no answer, and Python never starts, since the coordinator's hooks sleep"):
        assert result.output == {} and group.python_starts() == 0

    with when("a part that has since been turned off left a notice for this chat"):
        os.makedirs(notices, exist_ok=True)
        with open(os.path.join(notices, typed["session_id"] + ".jsonl"), "w") as handle:
            handle.write(json.dumps({"at": time.time(), "text": "WEB did not get your message."}) + "\n")
        result, _seconds = group.send(typed)
    with then("the group starts the dispatcher, and the chat gets the notice with its prompt"):
        assert group.python_starts() == 1 and "WEB did not get your message." in result.context
    with and_("the next prompt finds no notice, so Python does not start"):
        result, _seconds = group.send(typed)
        assert not result.context and group.python_starts() == 1

    with when("the user switches knowledge_only on"):
        home.step("on", "knowledge_only")
        group.send(typed)
    with then("apply marks it, and the group starts the dispatcher"):
        assert sorted(marker(home, USER_PROMPT_PARTS)) == ["coordinator", "knowledge_only"]
        assert group.python_starts() == 2

    with when("the user switches the coordinator off"):
        home.step("off", "coordinator")
    with then("the sweep's prompt handler no longer loads, so the marker names knowledge_only alone"):
        assert marker(home, USER_PROMPT_PARTS) == ["knowledge_only"]


def named_call(group, tool_name, tool_input=None, **fields):
    """One call from the main chat through a PreToolUse group. Returns (result, seconds)."""
    group.calls += 1
    data = load_fixture("claude_code", "PreToolUse.SubagentHandback.json")
    for key in ("agent_id", "agent_type", "agent_transcript_path"):
        data.pop(key, None)
    data.update(cwd=group.home.work, tool_name=tool_name, tool_use_id=f"toolu_named_{group.calls:06d}",
                tool_input={"file_path": os.path.join(group.home.work, "notes.md")} if tool_input is None
                else tool_input, **fields)
    return group.send(data)


def tool_marker(home, tool):
    return marker(home, os.path.join(TOOL_PARTS, tool))


def agent_part(home):
    """A part that is off and whose PreToolUse hook names Agent, as no shipped part that starts off does."""
    folder = os.path.join(home.plugin, "parts", "agent_note")
    os.makedirs(folder)
    home.write_json(os.path.join(folder, "part.json"), {
        "id": "agent_note", "family": "tools", "kind": "hook", "default": "off", "runs_in": ["claude_code"],
        "handlers": {"PreToolUse": {"tools": ["Agent"]}}, "does": "Looks at each agent a chat starts."})
    with open(os.path.join(folder, "handler.py"), "w") as handle:
        handle.write("def handle(event, hook_input, flags, answer):\n    pass\n")


def test_the_group_for_named_tools_starts_python_only_for_a_tool_that_a_running_part_names(home):
    with given("hub is installed with one more part that is off and names Agent, and the coordinator runs, but "
               "no chat has the coordinator's name"):
        home.install_without(*AWAKE_PARTS, "state_files")
        agent_part(home)
        home.step("apply")
        group = EveryToolGroup(home, "PreToolUse", 1)
    with then("apply marks only the coordinator's tools, the three browser tools that can open a page, "
              "and the computer tool that starts an app"):
        assert sorted(os.listdir(os.path.join(home.state, TOOL_PARTS))) == [
            "Agent", "AskUserQuestion", "Bash", "Edit", "Glob", "Grep", "Read", "SendMessage", "Write",
            "mcp__claude-in-chrome__browser_batch", "mcp__claude-in-chrome__navigate",
            "mcp__claude-in-chrome__tabs_create_mcp", "mcp__plugin_hub_computer__launch_app"]
        assert tool_marker(home, "mcp__claude-in-chrome__navigate") == ["tier_rule"]
        assert tool_marker(home, "mcp__plugin_hub_computer__launch_app") == ["tier_rule"]
        assert tool_marker(home, "Read") == ["coordinator"]
    with when("the main chat reads, greps, globs, edits, writes, edits a notebook, asks and sends through the group"):
        calls = [("Read", None), ("Grep", {"pattern": "x"}), ("Glob", {"pattern": "*"}), ("Edit", None),
                 ("Write", None), ("NotebookEdit", None), ("AskUserQuestion", {"questions": []}),
                 ("SendMessage", {"to": "WEB"}), ("Read", None)]
        runs = [named_call(group, name, tool_input) for name, tool_input in calls]
    with then("each call ends with no answer, and only the shell and cat start, with no error"):
        assert [result.output for result, _seconds in runs] == [{}] * 9
        assert group.python_starts() == 0 and group.fast_path()
    with when("the main chat starts an agent"):
        named_call(group, "Agent", {"description": "Read the docs", "prompt": "Read them", "subagent_type": "worker"})
    with then("Python does not start, because the coordinator sleeps and no other running part names Agent"):
        assert group.python_starts() == 0
    with when("the user switches that part on, and the main chat starts an agent"):
        home.step("on", "agent_note")
        named_call(group, "Agent", {"description": "Read the docs", "prompt": "Read them", "subagent_type": "worker"})
    with then("apply marks Agent for that part too, and the group starts the dispatcher for it"):
        assert sorted(tool_marker(home, "Agent")) == ["agent_note", "coordinator"]
        assert group.python_starts() == 1

    with when("a chat named HUB starts, which wakes the coordinator's hooks, and a read and a large Write come"):
        chats = Chats(home)
        try:
            chats.start("HUB", title="HUB")
        finally:
            chats.close()
        named_call(group, "Read")
        big = {"file_path": os.path.join(home.work, "big.md"), "content": "line \"quoted\" 100%s\n" * 50000}
        named_call(group, "Write", big)
    with then("the group starts the dispatcher for both, and the dispatcher read the whole input"):
        assert group.python_starts() == 3
        assert not os.path.exists(os.path.join(home.state, "errors.log"))
    with when("the user switches it off again in /hub"):
        home.step_from_mod("off", "coordinator")
        named_call(group, "Read")
    with then("the marker is gone, and Python does not start"):
        assert tool_marker(home, "Read") is None and group.python_starts() == 3



BROKEN_MARKS = [
    "the done mark is missing, as after an apply from before this check",
    "the done mark is missing, as after an apply that stopped midway",
    "the done mark can not be read",
    "the done mark is a folder",
    "the done mark is older than resolved.json, as after a write that skipped the markers",
    "the marker folder is missing",
    "the marker folder can not be read",
]


def break_markers(home, how):
    folder, done = os.path.join(home.state, TOOL_PARTS), os.path.join(home.state, MARKERS_DONE)
    if how == "the done mark is missing, as after an apply from before this check":
        os.unlink(done)
        shutil.rmtree(folder)
    elif how == "the done mark is missing, as after an apply that stopped midway":
        os.unlink(done)
    elif how == "the done mark can not be read":
        os.chmod(done, 0)
    elif how == "the done mark is a folder":
        os.unlink(done)
        os.mkdir(done)
    elif how.startswith("the done mark is older"):
        resolved = os.stat(os.path.join(home.state, "resolved.json")).st_mtime
        os.utime(done, (resolved - 10, resolved - 10))
    elif how == "the marker folder is missing":
        shutil.rmtree(folder)
    elif how == "the marker folder can not be read":
        os.chmod(folder, 0)
    return folder


@pytest.mark.parametrize("how", BROKEN_MARKS)
def test_markers_the_check_can_not_trust_start_the_dispatcher(home, how):
    with given(f"hub is installed without the parts that answer every call, and {how}"):
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home, "PreToolUse", 1)
        folder = break_markers(home, how)
    try:
        with when("the main chat reads a file"):
            result, _seconds = named_call(group, "Read")
        with then("the group starts the dispatcher, which answers as usual"):
            assert group.python_starts() == 1 and result.output == {}
    finally:
        if os.path.isdir(folder):
            os.chmod(folder, 0o700)
    with when("the user runs apply"):
        home.step("apply")
        result, _seconds = named_call(group, "Read")
    with then("the markers are whole again, and the next read starts no Python"):
        assert os.path.isfile(os.path.join(home.state, MARKERS_DONE))
        assert group.python_starts() == 1


@pytest.mark.parametrize("event", ["PostToolUse", "UserPromptSubmit", "Stop"])
def test_without_a_done_mark_the_other_groups_start_the_dispatcher_too(home, event):
    with given(f"hub is installed without the parts that answer every call, with no {event} part on, and the done mark is missing"):
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home, event, 0)
        data = load_fixture("claude_code", {"PostToolUse": "PostToolUse.Read.json",
                                            "UserPromptSubmit": "UserPromptSubmit.json", "Stop": "Stop.json"}[event])
        data.update(cwd=home.work)
        group.send(data)
        assert group.python_starts() == 0 and group.fast_path()
        os.unlink(os.path.join(home.state, MARKERS_DONE))
    with when(f"the {event} hook runs"):
        group.send(data)
    with then("its group no longer trusts its missing marker, and starts the dispatcher"):
        assert group.python_starts() == 1


def test_the_bash_group_starts_python_only_while_a_part_that_names_bash_runs(home):
    with given("hub is installed without the parts that answer every call, where the coordinator, own_repos with "
               "its empty list, computer_control, key_store and state_files name Bash, and no chat is HUB"):
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home, "PreToolUse", 0)
        listing = home.hook_input("claude_code", "PreToolUse", "ls")
        listing.update(cwd=home.work)
    with then("apply marks Bash for all five, and a command starts only the shell and cat, since the "
              "coordinator's hooks sleep and the other four have nothing to check in it"):
        assert tool_marker(home, "Bash") == ["coordinator", "own_repos", "computer_control", "key_store",
                                             "state_files"]
        result, _seconds = group.send(listing)
        assert result.output == {} and group.python_starts() == 0 and not any(group.errors)
    with when("a chat sets the own repos list, where own_repos leaves the pass for the user's words"):
        named_call(group, "Bash", {"command": "hub set own_repos.repos sam/garden"})
    with then("the command starts the dispatcher"):
        assert group.python_starts() == 1
    with when("a chat named HUB starts, which wakes the coordinator's hooks"):
        chats = Chats(home)
        try:
            chats.start("HUB", title="HUB")
        finally:
            chats.close()
        group.send(listing)
    with then("the command starts the dispatcher"):
        assert group.python_starts() == 2
    with when("the user switches all five parts off in /hub"):
        home.step_from_mod("off", "coordinator")
        home.step_from_mod("off", "own_repos")
        home.step_from_mod("off", "computer_control")
        home.step_from_mod("off", "key_store")
        home.step_from_mod("off", "state_files")
        group.send(listing)
    with then("no marker is left, and Python does not start"):
        assert tool_marker(home, "Bash") is None and group.python_starts() == 2


def test_the_bash_group_starts_python_for_computer_control_only_when_a_command_names_cua(home):
    with given("hub is installed without the parts that answer every call, with the block on cua-driver in the "
               "shell on, and no chat has the coordinator's name"):
        home.switch_on("computer_control.blocks.driver_in_bash")
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home, "PreToolUse", 0)
    with when("a chat runs commands that do not name the driver"):
        for command in ("ls -la", "python3 -m pytest tests/", "open -a TextEdit notes.txt", "echo garden sensor"):
            named_call(group, "Bash", {"command": command})
    with then("Python does not start for the hooks, and neither does tr"):
        assert group.python_starts() == 0
        assert "tr" not in group.programs()
    with when("a chat runs the driver or opens its app under any spelling the hook knows, including backslashes "
              "or quotes inside the name, which the shell drops"):
        commands = ("cua-driver call click", "/opt/tools/CUA-DRIVER serve", "open -a CuaDriver",
                    "open -a C-u-a-Driver", "open -a cu-adriver", "open ~/Downloads/trycua.pkg",
                    "c\\ua-driver call press_key", 'cu""a-driver call click', "c'u'a-driver call click",
                    "open -a C\\uaDriver", "OPEN -a CuaDriver")
        for command in commands:
            result, _seconds = named_call(group, "Bash", {"command": command})
            assert result.output["hookSpecificOutput"]["permissionDecision"] == "deny", command
    with then("each starts the dispatcher once, and the handler refuses it"):
        assert group.python_starts() == len(commands)
        assert group.programs().count("tr") == 4


def test_a_handler_that_needs_an_empty_option_loads_only_once_the_option_is_filled_in(home):
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import tree

    part_folder = os.path.join(home.plugin, "parts", "demo_needs")
    part = {"id": "demo_needs", "family": "tools", "kind": "hook", "default": "on",
            "runs_in": ["claude_code"], "does": "A made-up part whose Bash handler needs its own text option",
            "handlers": {"PreToolUse": {"tools": ["Bash"], "needs": ["demo_needs.target"]}},
            "children": [{"id": "target", "kind": "option", "type": "text", "default": "",
                          "does": "Empty until the user fills it in"}]}
    with given("hub as it ships, plus a part that is on and whose Bash handler needs its empty text option"):
        home.install_without(*AWAKE_PARTS)
        home.write_json(os.path.join(part_folder, "part.json"), part)
        with open(os.path.join(part_folder, "handler.py"), "w") as handle:
            handle.write("def handle(event, hook_input, flags, answer):\n    pass\n")
        home.step("apply")
    with then("the part runs, but it has no handler and no Bash marker"):
        assert home.show("--all")["flags"]["demo_needs"]["runs"]
        handlers = home.state_file("resolved.json")["tools"]["claude_code"]["handlers"]
        assert "demo_needs" not in [entry["part"] for entry in handlers.get("PreToolUse", [])]
        assert tool_marker(home, "Bash") == ["coordinator", "own_repos", "computer_control", "key_store",
                                             "state_files"]
    with when("the user fills in the option"):
        home.step("set", "demo_needs.target", "example/hub")
    with then("the handler loads, and the Bash marker names the part"):
        handlers = home.state_file("resolved.json")["tools"]["claude_code"]["handlers"]
        assert "demo_needs" in [entry["part"] for entry in handlers["PreToolUse"]]
        assert "demo_needs" in tool_marker(home, "Bash")
    with when("a handler's needs name an id no part has"):
        part["handlers"]["PreToolUse"]["needs"] = ["demo_needs.nothing"]
        home.write_json(os.path.join(part_folder, "part.json"), part)
    with then("the tree does not load, and the problem names the file and the id"):
        with pytest.raises(tree.TreeError) as failure:
            tree.load(os.path.join(home.plugin, "parts"))
        assert os.path.join("demo_needs", "part.json") in str(failure.value)
        assert "handlers.PreToolUse.needs names an unknown id 'demo_needs.nothing'" in str(failure.value)


# Code a Bash call never needs: the cleanup of old background jobs, the on and off commands of a part, and
# the code that changes a setting. Each would slow every Bash call that the guards check and let through.
NOT_FOR_A_CHECKED_CALL = ("hub.old_jobs", "hub.switched", "hub.changes")


def dispatch_loading(home, command):
    """Run the dispatcher as pre_check.sh starts it (-I -S) on one Bash call. Returns (result, names of the modules it loaded)."""
    data = home.hook_input("claude_code", "PreToolUse", command)
    script = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    process = home.run([sys.executable, "-I", "-S", "-X", "importtime", script, "PreToolUse"], stdin=json.dumps(data))
    names = {line.rsplit("|", 1)[1].strip() for line in process.stderr.splitlines() if line.startswith("import time:")}
    assert "hub.files" in names, process.stderr  # the list is real, not empty
    return HookResult("claude_code", process), names


def stored_answers(home):
    folder = os.path.join(home.state, "calls")
    return sorted(name for name in os.listdir(folder) if name.endswith(".json")) if os.path.isdir(folder) else []


def test_a_bash_call_a_part_lets_through_loads_only_the_code_it_needs(home):
    with given("hub is installed, with the coordinator on, so a Bash call has a part that checks it"):
        home.install_without(*AWAKE_PARTS)
        home.step("on", "coordinator")
    with when("the main chat runs git status"):
        result, names = dispatch_loading(home, "git status")
    with then("it runs with no answer, and the dispatcher stored that answer for a second copy of the plugin"):
        assert result.output == {} and len(stored_answers(home)) == 1
        assert not os.path.exists(os.path.join(home.state, "errors.log"))
    with and_("the dispatcher loaded no cleanup, switch or change code"):
        assert sorted(set(NOT_FOR_A_CHECKED_CALL) & names) == []



def test_a_marker_that_can_not_be_read_or_is_empty_still_starts_the_dispatcher(home):
    with given("the coordinator is on, so Read and Edit have markers"):
        home.install_without(*AWAKE_PARTS)
        home.step("on", "coordinator")
        group = EveryToolGroup(home, "PreToolUse", 1)
        os.chmod(os.path.join(home.state, TOOL_PARTS, "Read"), 0)
        with open(os.path.join(home.state, TOOL_PARTS, "Edit"), "w"):
            pass
    with when("the main chat reads and edits a file"):
        named_call(group, "Read")
        named_call(group, "Edit")
    with then("both calls start the dispatcher"):
        assert group.python_starts() == 2


@pytest.mark.parametrize("case", ["the name appears twice", "the name is not text", "the name has odd characters",
                                  "the name is missing", "the name is escaped", "the input is not JSON"])
def test_a_tool_name_the_check_can_not_read_starts_the_dispatcher(home, case):
    with given("hub is installed without the parts that answer every call, where no running part names Read"):
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home, "PreToolUse", 1)
        data = load_fixture("claude_code", "PreToolUse.SubagentHandback.json")
        data.update(cwd=home.work, tool_use_id="toolu_odd_000001", tool_input={"file_path": "notes.md"})
        for key in ("agent_id", "agent_type", "agent_transcript_path"):
            data.pop(key, None)
        data.pop("tool_name", None)
        text = {
            "the name appears twice": json.dumps(dict({"tool_input": {"tool_name": "Read"}},
                                                      **{key: value for key, value in data.items()
                                                         if key != "tool_input"}, tool_name="Agent")),
            "the name is not text": json.dumps(dict(data, tool_name=None)),
            "the name has odd characters": json.dumps(dict(data, tool_name="Read/../Agent")),
            "the name is missing": json.dumps(data),
            "the name is escaped": json.dumps(dict(data, tool_name="Re\nad")),
            "the input is not JSON": "not json",
        }[case]
    with when(f"a call comes where {case}"):
        process = subprocess.run(["/bin/sh", "-c", group.command], cwd=home.work, env=group.env,
                                 input=text, capture_output=True, text=True, timeout=30)
    with then("the group starts the dispatcher, and the hook still ends cleanly"):
        assert process.returncode == 0, process.stderr
        assert group.python_starts() == 1


def waiting_record(home):
    """A permission prompt opens in another chat, so the relay keeps a record. Returns the record's path."""
    data = load_fixture("claude_code", "tasks", "PermissionRequest.Bash.allowed.json")
    data.update(cwd=home.work, session_id="another-chat", tool_input={"command": "make deploy"})
    home.send("claude_code", "PermissionRequest", data)
    folder = os.path.join(home.state, "relay", "waiting")
    [name] = os.listdir(folder)
    return os.path.join(folder, name)


def test_after_a_call_the_relay_starts_python_only_while_a_prompt_may_wait(home):
    with given("the permission relay is the only part that handles every call that ended, and no prompt waits"):
        home.install_without(*[part for part in AWAKE_PARTS if part != "permission_relay"])
        groups = [EveryToolGroup(home, "PostToolUse", index) for index in (0, 1)]
        ended = []
        for tool, tool_input in (("Read", {"file_path": os.path.join(home.work, "notes.md")}), ("Grep", {"pattern": "x"})):
            data = load_fixture("claude_code", "PostToolUse.Read.json")
            data.update(cwd=home.work, tool_name=tool, tool_input=tool_input)
            ended.append(data)

        def starts():
            """How often each group starts the dispatcher for one more call."""
            before = [group.python_starts() for group in groups]
            for group, data in zip(groups, ended):
                assert group.send(data)[0].output == {}
            return [group.python_starts() - count for group, count in zip(groups, before)]
    with then("the relay alone is in the marker, and no relay folder exists yet"):
        assert marker(home, "post_tool_use_every_parts") == ["permission_relay"]
        assert not os.path.exists(os.path.join(home.state, "relay"))
    with when("a read and a search end"):
        with then("neither group starts Python"):
            assert starts() == [0, 0] and all(group.fast_path() for group in groups)

    with when("a permission prompt waits in another chat, and a read and a search end"):
        record = waiting_record(home)
        with then("each group starts the dispatcher, and the record of the other chat stays"):
            assert starts() == [1, 1] and os.path.isfile(record)
    with when("the prompt is answered, so its folder stays but is empty"):
        os.unlink(record)
        with then("neither group starts Python"):
            assert starts() == [0, 0]

    for folder in (os.path.dirname(record), os.path.dirname(os.path.dirname(record))):
        with when(f"the folder {os.path.basename(folder)} can not be read"):
            os.chmod(folder, 0)
            try:
                with then("each group starts the dispatcher"):
                    # The relay makes the folder private again, so the second group is tried on its own.
                    for group, data in zip(groups, ended):
                        os.chmod(folder, 0)
                        before = group.python_starts()
                        group.send(data)
                        assert group.python_starts() == before + 1
            finally:
                os.chmod(folder, 0o700)

    with when("a call fails while only the relay handles a failed call, first with no prompt and then with one"):
        failed = EveryToolGroup(home, "PostToolUseFailure", 0)
        with open(os.path.join(home.state, "post_tool_use_failure_parts"), "w") as handle:
            handle.write("permission_relay\n")
        data = dict(ended[0], hook_event_name="PostToolUseFailure", error="no such file")
        failed.send(data)
        with then("Python starts only for the second"):
            assert failed.python_starts() == 0
            record = waiting_record(home)
            failed.send(data)
            assert failed.python_starts() == 1
            os.unlink(record)

    with when("another part also handles every call that ended, and no prompt waits"):
        with open(os.path.join(home.state, "post_tool_use_every_parts"), "a") as handle:
            handle.write("task_list\n")
        with then("each group starts the dispatcher"):
            assert starts() == [1, 1]


def test_the_post_tool_use_group_for_every_other_tool_starts_python_only_while_a_part_handles_every_tool(home):
    every_marker = "post_tool_use_every_parts"
    with given("hub is installed without the parts that answer every call, with the permission relay off"):
        home.install_without(*AWAKE_PARTS)
        named, every = EveryToolGroup(home, "PostToolUse", 0), EveryToolGroup(home, "PostToolUse", 1)
        bash_input = load_fixture("claude_code", "PostToolUse.Read.json")
        bash_input.update(cwd=home.work, tool_name="Bash", tool_input={"command": "make"},
                          tool_response={"stdout": "", "stderr": ""})
        read_input = load_fixture("claude_code", "PostToolUse.Read.json")
        read_input.update(cwd=home.work, tool_input={"file_path": os.path.join(home.work, "notes.md")})
    with then("apply leaves no marker for the every-tool group"):
        assert marker(home, every_marker) is None
    with when("a shell call ends, through the every-tool group"):
        result, _seconds = every.send(bash_input)
    with then("the group ends with no answer, and Python never starts"):
        assert result.output == {} and every.python_starts() == 0
    with when("the user switches the coordinator and the relay on, a prompt waits, and a shell call and a read end"):
        home.step("on", "coordinator")
        home.step("on", "permission_relay")
        waiting_record(home)
        every.send(bash_input)
        named.send(read_input)
    with then("apply marks the relay as a part for every tool, which both groups read, "
              "and each group starts the dispatcher once, since a prompt waits"):
        assert marker(home, every_marker) == ["permission_relay"]
        assert marker(home, EVENT_MARKERS["PostToolUse"]) is None
        assert every.python_starts() == 1 and named.python_starts() == 1
    with then("the group for named tools sees the marker first and hands the call on without reading it"):
        assert "cat" not in named.programs()
    with when("the user switches the relay off again in /hub"):
        home.step_from_mod("off", "permission_relay")
        every.send(bash_input)
    with then("the marker is gone, and Python does not start again"):
        assert marker(home, every_marker) is None and every.python_starts() == 1

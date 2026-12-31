"""What reaches a real agent from hub's SubagentStart hook, in the real claude binary.

The mock API plays the model (mock_api.py). The main chat starts three agents, one per turn. They are a
plain general-purpose agent, a fork, and a workflow whose script calls agent(). Each agent answers with text, and no
Bash command runs. hub is loaded from this branch with --plugin-dir, and a SubagentStart hook in the sandbox's
own settings saves the input of each agent start.

The scenario fails when the plain agent's first request to the mock lacks hub's agent text, which is the intro
and the five rules. For the fork and the workflow agent it only records whether SubagentStart fired, with which
agent_type, whether the text arrived, and how often each rule is in the first request. A fork starts from the
main chat's context, so the main chat's start text counts there too. Those answers decide what the PR body says,
so they are no pass or fail. capture.json holds them, with the hook inputs it saved.

Each turn waits until the agents it started have ended and Claude Code's turn for each agent's notice is over
(wait_for_tasks). Otherwise the next turn arrives while the main chat still works, Claude Code hands it over
inside a tool result, which the mock does not answer, and a saved input lands under the wrong agent.

hub's hooks act on the machine they run on, so this test runs only inside a container, such as
`docker run --rm`. Run it with `python3 -m pytest -m lab tests/lab/test_agent_rules_lab.py`. Set
LAB_CAPTURE_DIR to write capture.json and the saved hook inputs there. Otherwise they stay in the sandbox.
"""
import json
import os
import shutil

import pytest
from lab_claude import Lab
from steps import and_, given, then, when

pytestmark = pytest.mark.lab
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLUGIN = os.path.join(REPO, "plugins", "hub")
with open(os.path.join(PLUGIN, "lib", "hub", "config_name")) as _name_file:
    STATE_NAME = _name_file.read().strip()
INTRO = os.path.join("parts", "agent_rules", "text", "intro.md")
MARKERS = {"plain": "[agent plain]", "fork": "[agent fork]", "workflow": "[agent workflow]"}
WAIT_FOR_WORKFLOW = 20  # seconds the last turn waits, in case the workflow runs in the background
WORKFLOW_SCRIPT = ("export const meta = {name: 'lab-agent', description: 'Starts one agent for the lab'}\n"
                   f"const answer = await agent('{MARKERS['workflow']} Say hi, then stop.', {{label: 'lab'}})\n"
                   "return answer\n")
SAVE_INPUT = """import os, sys
folder = sys.argv[1]
os.makedirs(folder, exist_ok=True)
data = sys.stdin.read()
with open(os.path.join(folder, f"{len(os.listdir(folder)) + 1:03d}.json"), "w") as handle:
    handle.write(data)
"""


def in_container():
    return os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")


@pytest.fixture
def lab_root(tmp_path):
    if not shutil.which("claude"):
        pytest.skip("the claude binary is not on PATH")
    if not in_container():
        pytest.skip("hub's hooks act on the machine they run on, so this test runs only inside a container")
    return tmp_path / "lab"


def agent_call(kind, subagent_type):
    return {"tool": "Agent", "input": {"description": f"lab {kind} agent", "subagent_type": subagent_type,
                                       "prompt": f"{MARKERS[kind]} Say hi, then stop."}}


# A plain or workflow agent's own prompt holds its marker, so its rule wins over the main chat's turn rules. A
# fork gets its prompt inside a tool result, which the mock skips, so the fork answers "done" by the turn rule.
RULES = [*({"match": marker, "reply": {"text": f"{kind} agent finished"}} for kind, marker in MARKERS.items()),
         {"match": "[turn 0]", "reply": agent_call("plain", "general-purpose")},
         {"match": "[turn 1]", "reply": agent_call("fork", "fork")},
         {"match": "[turn 2]", "reply": {"tool": "Workflow", "input": {"script": WORKFLOW_SCRIPT}}},
         {"match": "[turn 3]", "reply": {"text": "waited", "pause": WAIT_FOR_WORKFLOW}}]
TURNS = [("start a plain agent", None), ("start a fork", None), ("start a workflow", None),
         ("wait for the workflow", None)]


def strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [found for item in value.values() for found in strings(item)]
    if isinstance(value, list):
        return [found for item in value for found in strings(item)]
    return []


def user_texts(body):
    """The text blocks of the user turns in a request, without tool results."""
    found = []
    for message in body.get("messages") or []:
        if message.get("role") != "user":
            continue
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        found += [block.get("text", "") for block in blocks if block.get("type") == "text"]
    return found


def first_request(run, marker):
    """The first Messages API request of the agent whose prompt holds the marker, or None."""
    return next((dict(request, number=number) for number, request in enumerate(run.requests, start=1)
                 if request["path"].endswith("/v1/messages")
                 and any(marker in text for text in user_texts(request["body"]))), None)


def saved_inputs(folder):
    if not os.path.isdir(folder):
        return []
    found = []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name)) as handle:
            text = handle.read()
        try:
            found.append(dict(json.loads(text), _file=name))
        except ValueError:
            found.append({"_file": name, "_not_json": text[:200]})
    return found


def report(request, pieces):
    """What one agent's first request holds of the agent text."""
    if request is None:
        return {"first_request": None}
    text = "\n".join(strings(request["body"].get("system")) + strings(request["body"].get("messages")))
    return {"first_request": request["number"],
            "main_loop": request["main_loop"],
            "has_intro": bool(pieces) and pieces[0] in text,
            "missing_pieces": [piece[:80] for piece in pieces if piece not in text],
            "rule_copies": [text.count(piece.removeprefix("- ")) for piece in pieces[1:]]}


def test_a_real_agent_gets_the_intro_and_the_five_rules_in_its_first_request_and_forks_and_workflows_are_recorded(lab_root):
    with given("a sandbox with hub from this branch, and a SubagentStart hook that saves each input"):
        lab = Lab(lab_root)
        plugin = os.path.join(lab.root, "plugin", "hub")
        shutil.copytree(PLUGIN, plugin, ignore=shutil.ignore_patterns("__pycache__"))
        inputs = os.path.join(lab.out, "subagent_start")
        saver = lab.write_script("save_input.py", body=SAVE_INPUT)
        lab.write_settings({"permissions": {"allow": ["Agent", "Workflow"]},
                            "hooks": {"SubagentStart": [{"matcher": "", "hooks": [
                                {"type": "command", "command": f"python3 -I {saver} {inputs}"}]}]}})
        seen = {}

        def mark(kind):
            return lambda: seen.__setitem__(kind, len(saved_inputs(inputs)))

    with when("the main chat starts a plain agent, then a fork, then a workflow that calls agent(), and waits"):
        run = lab.session(TURNS, rules=RULES, extra_args=("--plugin-dir", plugin),
                          between={1: mark("fork"), 2: mark("workflow")}, wait_for_tasks=True)
    with then("hub wrote its agent text, and the capture is saved"):
        agent_path = os.path.join(lab.home, ".local", "state", STATE_NAME, "slots", "claude_code", "agent.md")
        agent_text = open(agent_path).read() if os.path.exists(agent_path) else ""
        pieces = [piece for piece in agent_text.split("\n\n") if piece.strip()]
        found = saved_inputs(inputs)
        windows = {"plain": found[:seen.get("fork", len(found))],
                   "fork": found[seen.get("fork", len(found)):seen.get("workflow", len(found))],
                   "workflow": found[seen.get("workflow", len(found)):]}
        init = next((message for message in run.messages if message.get("subtype") == "init"), {})
        capture = {"claude_version": init.get("claude_code_version"),
                   "agent_text_size": len(agent_text),
                   "agents": {kind: {"subagent_start": [{key: value for key, value in item.items()
                                                          if key in ("agent_type", "agent_id", "_file", "_not_json")}
                                                         for item in windows[kind]],
                                     **report(first_request(run, marker), pieces)}
                              for kind, marker in MARKERS.items()},
                   "missing_tools": [request["missing_tool"] for request in run.requests if request["missing_tool"]],
                   "asked": [decision.get("tool_name") for decision in run.decisions],
                   "unsettled": [message for message in run.messages if message.get("type") == "lab_unsettled"],
                   "tool_results": run.tool_results()}
        out = os.environ.get("LAB_CAPTURE_DIR") or lab.root
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "capture.json"), "w") as handle:
            json.dump(capture, handle, indent=1)
        if os.path.isdir(inputs) and os.path.realpath(out) != os.path.realpath(lab.root):
            shutil.copytree(inputs, os.path.join(out, "subagent_start"), dirs_exist_ok=True)
        print(json.dumps(capture["agents"], indent=1))
        with open(os.path.join(plugin, INTRO)) as handle:
            assert agent_text.startswith(handle.read().strip())
        assert len(pieces) == 6, pieces
    with and_("the plain agent fired SubagentStart as general-purpose"):
        assert [item.get("agent_type") for item in windows["plain"]] == ["general-purpose"]
    with and_("its first request to the mock holds the intro and each of the five rules"):
        plain = capture["agents"]["plain"]
        assert plain["first_request"] is not None
        assert plain["has_intro"] and plain["missing_pieces"] == [], plain

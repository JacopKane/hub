"""The lab's stand-in model plays a scripted chat step by step.

tests/lab/mock_api.py plays the model when the real claude binary records the
README's GIFs. This scenario starts the real mock on 127.0.0.1 and sends it
requests shaped like the ones a probe of Claude Code 2.1.332 logged. The user's
words come behind system reminders, a system turn lists the deferred tools with
SendMessage among them, and replies are streamed. It needs no claude binary, so
CI runs it.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from steps import and_, given, then, when

MOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab", "mock_api.py")
DEFERRED = ("The following deferred tools are now available via ToolSearch. Their schemas are NOT loaded. Use "
            "ToolSearch with query \"select:<name>[,<name>...]\" to load tool schemas before calling them:\n"
            "CronCreate\nEnterWorktree\nMonitor\nSendMessage\nTaskStop\nWebFetch\n\n"
            "Available agent types for the Agent tool:\n- claude: Catch-all agent.")
TOOLS = ["Agent", "AskUserQuestion", "Bash", "Edit", "ListAgents", "Read", "Skill", "ToolSearch", "Write"]
REMINDER = "<system-reminder>\nAs you answer the user's questions, you can use this context.\n</system-reminder>"
NO_OUTPUT = "<system-reminder>\n[Your previous response had no visible output. Please continue.]\n</system-reminder>"
LINE = "Add a currency to every order, and tell DOCS"
TO_API = {"to": "API", "message": "Add a currency field to orders.", "summary": "currency field"}
TO_DOCS = {"to": "DOCS", "message": "Document the currency field.", "summary": "currency docs"}
SCRIPT = {
    "side_reply": "Currency for orders",
    "rules": [
        {"match": "Add a currency", "reply": [
            {"blocks": [{"text": "I will ask API and DOCS."}, {"tool": "ListAgents", "input": {}}]},
            {"blocks": [{"tool": "SendMessage", "input": TO_API}, {"tool": "SendMessage", "input": TO_DOCS}]},
            {"text": "API and DOCS have the request."},
        ]},
        {"match": "currency field is in", "reply": {"text": "API added the currency field."}},
    ],
}


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def mock(tmp_path):
    """The real mock_api.py on a free port, with SCRIPT. Yields its URL and its log folder."""
    script = tmp_path / "script.json"
    script.write_text(json.dumps(SCRIPT))
    logs = tmp_path / "log"
    port = free_port()
    process = subprocess.Popen([sys.executable, "-I", MOCK, str(logs), str(script), str(port)])
    url = f"http://127.0.0.1:{port}/v1/messages"
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
                break
            except OSError:
                time.sleep(0.05)
        yield url, logs
    finally:
        process.kill()
        process.wait()


def request(messages, tools=TOOLS, deferred=True):
    """A main loop request shaped like Claude Code's, with a system turn that lists the deferred tools."""
    environment = "# Environment\n" + (DEFERRED if deferred else "")
    system_turn = {"role": "system", "content": [{"type": "text", "text": environment}]}
    return {"model": "claude-opus-5-5", "stream": True, "max_tokens": 32000,
            "system": [{"type": "text", "text": "You are Claude Code."}],
            "messages": [messages[0], system_turn, *messages[1:]],
            "tools": [{"name": name, "input_schema": {"type": "object"}} for name in tools]
            + [{"name": "DeferredToolPlaceholder", "input_schema": {"type": "object"}, "defer_loading": True}]}


def ask(url, body):
    """The reply's content blocks, read from the event stream the way a client reads it."""
    sent = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(sent, timeout=10) as response:
        events = response.read().decode()
    blocks = []
    for chunk in events.split("\n\n"):
        data = [line[len("data: "):] for line in chunk.splitlines() if line.startswith("data: ")]
        if not data:
            continue
        event = json.loads(data[0])
        if event["type"] == "content_block_start":
            blocks.append(dict(event["content_block"]))
        elif event["type"] == "content_block_delta":
            delta = event["delta"]
            if delta["type"] == "text_delta":
                blocks[-1]["text"] += delta["text"]
            else:
                blocks[-1]["input"] = json.loads(delta["partial_json"])
    return blocks


def user(*texts):
    return {"role": "user", "content": [{"type": "text", "text": text} for text in texts]}


def results_for(reply, *texts):
    """The user turn Claude Code sends back after running each tool call of a reply, with any text after the results."""
    content = [{"type": "tool_result", "tool_use_id": block["id"], "content": "ok"} for block in reply
               if block["type"] == "tool_use"]
    return {"role": "user", "content": content + [{"type": "text", "text": text} for text in texts]}


def search_result(reply, *found):
    """The user turn after a ToolSearch call, with a reference to each tool it found, and Claude Code's line."""
    references = [{"type": "tool_reference", "tool_name": name} for name in found]
    content = references or "No matching deferred tools found"
    results = [{"type": "tool_result", "tool_use_id": block["id"], "content": content} for block in reply
               if block["type"] == "tool_use"]
    return {"role": "user", "content": results + [{"type": "text", "text": "Tool loaded."}]}


def said(reply):
    return [block["text"] for block in reply if block["type"] == "text"]


def without_ids(reply):
    """The reply as a step, since each reply gets new tool call ids."""
    return [{key: value for key, value in block.items() if key != "id"} for block in reply]


def calls(reply):
    return [(block["name"], block["input"]) for block in reply if block["type"] == "tool_use"]


def test_the_stand_in_model_plays_a_scripted_chat_step_by_step(mock):
    url, logs = mock
    first = [user(REMINDER, LINE)]

    with given("a script whose rule has three steps, and the user's words behind system reminders"):
        step_one = ask(url, request(first))
    with then("the reply is the first step: a line of text and a call to a tool the request lists"):
        assert said(step_one) == ["I will ask API and DOCS."]
        assert calls(step_one) == [("ListAgents", {})]
    with and_("the same request again gets the same step"):
        assert without_ids(ask(url, request(first))) == without_ids(step_one)

    with when("a side call comes in, such as a title, with no Bash tool"):
        side = ask(url, request(first, tools=["Read"]))
    with then("it gets the side reply and does not move the steps on"):
        assert said(side) == ["Currency for orders"]
        assert without_ids(ask(url, request(first))) == without_ids(step_one)

    second = first + [{"role": "assistant", "content": step_one}, results_for(step_one)]
    with when("the tool result comes back, and the next step calls SendMessage, which waits behind ToolSearch"):
        search = ask(url, request(second))
    with then("the reply first loads it with a ToolSearch call"):
        assert calls(search) == [("ToolSearch", {"query": "select:SendMessage", "max_results": 5})]

    third = second + [{"role": "assistant", "content": search}, results_for(search, "Tool loaded.")]
    with when("the ToolSearch result comes back, with the line Claude Code adds after it"):
        step_two = ask(url, request(third))
    with then("neither the ToolSearch turn nor that line moved the steps on, and the reply is two SendMessage calls"):
        assert calls(step_two) == [("SendMessage", TO_API), ("SendMessage", TO_DOCS)]

    fourth = third + [{"role": "assistant", "content": step_two}]
    with when("the two results come back"):
        step_three = ask(url, request(fourth + [results_for(step_two)]))
    with then("the reply is the closing line"):
        assert said(step_three) == ["API and DOCS have the request."] and not calls(step_three)
    with and_("the same tool results with a delivery notice in their turn get the same step"):
        notice = "[Cross-session delivery notice] DOCS got your message."
        assert without_ids(ask(url, request(fourth + [results_for(step_two, notice)]))) == without_ids(step_three)

    idle = fourth + [results_for(step_two), {"role": "assistant", "content": step_three},
                     user("[Cross-session idle notice] DOCS is idle.")]
    with when("an idle notice comes as its own turn"):
        quiet = ask(url, request(idle))
    with then("the reply has no words, not 'ok'"):
        assert said(quiet) == [""] and not calls(quiet)
    with and_("Claude Code's retry after a reply with no output gets no words either"):
        retry = idle[:-1] + [user(idle[-1]["content"][0]["text"], NO_OUTPUT)]
        assert said(ask(url, request(retry))) == [""]

    with when("a chat's message follows in the same turn, as Claude Code adds it after a reply with no words"):
        message = '<cross-session-message from="API">The currency field is in.</cross-session-message>'
        answer = ask(url, request(idle[:-1] + [user(idle[-1]["content"][0]["text"], NO_OUTPUT, message)]))
    with then("the message matches its own rule"):
        assert said(answer) == ["API added the currency field."]

    with when("a request lists no deferred tools, as Claude Code's first request after a chat's message does"):
        unlisted = ask(url, request(second, deferred=False))
    with then("the reply still loads SendMessage with a ToolSearch call first"):
        assert calls(unlisted) == [("ToolSearch", {"query": "select:SendMessage", "max_results": 5})]
    searched = second + [{"role": "assistant", "content": unlisted}]
    with and_("once ToolSearch found it, the step's two SendMessage calls follow"):
        found = ask(url, request(searched + [search_result(unlisted, "SendMessage")], deferred=False))
        assert calls(found) == [("SendMessage", TO_API), ("SendMessage", TO_DOCS)]

    with when("ToolSearch finds nothing, so the request offers the tool in no form"):
        missing = ask(url, request(searched + [search_result(unlisted)], deferred=False))
    with then("the reply names the missing tool, and the request log notes it"):
        assert said(missing) == ["missing tool SendMessage"]
        logged = [json.loads(path.read_text()) for path in sorted(logs.glob("req-*.json"))]
        assert logged[-1]["missing_tool"] == "SendMessage"
        assert [entry["missing_tool"] for entry in logged[:-1]] == [None] * (len(logged) - 1)

#!/usr/bin/env python3
"""A local stand-in for the Messages API, for the lab tests and the README recordings.

mock_api.py LOG_DIR SCRIPT PORT

It answers with scripted replies, so the real claude binary runs with no
model and no sign-in, and it logs every request body to
LOG_DIR/req-NNN.json with the reply it picked. A request that offers the
Bash tool is the main loop. Every other request, such as a summary or a
title, is a side call and gets SCRIPT["side_reply"] as text, or "ok".

For the main loop, the newest text block with real words is the line the
chat answers. System reminders and idle or delivery notices hold no real
words, and tool results hold none either. In a turn of tool results only a
chat's message counts. The first rule in SCRIPT["rules"]
whose "match" text is in that line wins. A rule's reply is one step or a
list of steps. A step is {"text": "..."}, {"tool": "Bash", "input": {...}},
or {"blocks": [one of those, ...]} for several blocks in one reply, and it
may hold "pause", a number of seconds to wait first.

The step is picked by counting the assistant turns after that line, so the
mock keeps no state, and a repeated request or a side call never moves it
on. After the last step it answers "done". A line that no rule matches gets
"ok". A request whose newest turn is a notice gets a reply with no words.

A tool counts as offered when the request lists it in "tools", or names it
in its list of deferred tools while ToolSearch is in "tools". A deferred tool
is loaded once an earlier ToolSearch call named it. Claude Code's first
request after a chat's message lists no deferred tools, so while ToolSearch
is in "tools" an unlisted tool gets a ToolSearch call too, and counts as
offered once a ToolSearch result found it. Before the first step
that calls an offered tool that is not loaded yet, the mock calls ToolSearch
for it, and that turn is no step. A step that calls a tool the request does
not offer, and that ToolSearch did not find, gets "missing tool <name>", and
the log notes the name.
"""
import itertools
import json
import os
import re
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "plugins", "hub", "lib"))
from hub.prompts import NOT_TYPED  # noqa: E402

LOG_DIR = sys.argv[1] if __name__ == "__main__" else ""
SCRIPT_PATH = sys.argv[2] if __name__ == "__main__" else ""
PORT = int(sys.argv[3]) if __name__ == "__main__" else 0
counter = itertools.count(1)
lock = threading.Lock()
NOTICES = tuple(mark for mark in NOT_TYPED if mark.startswith("[Cross-session"))  # the idle and delivery notices
DEFERRED_LIST = "deferred tools are now available via ToolSearch"
CHAT_MESSAGE = "<cross-session-message"
TOOL_NAME = re.compile(r"[A-Za-z][\w.-]*")


def load_script():
    try:
        with open(SCRIPT_PATH) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def blocks_of(message):
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return content or []


def has_words(block):
    """A text block the chat answers: not a system reminder and not a notice."""
    if block.get("type") != "text":
        return False
    words = block.get("text", "").strip()
    return bool(words) and not words.startswith(("<system-reminder>", *NOTICES))


def is_main_loop(body):
    return any(tool.get("name") == "Bash" for tool in body.get("tools") or [])


def tool_searches(messages):
    """The assistant turns that hold only the mock's own ToolSearch call, the names those calls asked for, and the
    names their results found."""
    own, loaded, found = set(), set(), set()
    for index, message in enumerate(messages):
        if message.get("role") != "assistant":
            for block in blocks_of(message):
                if block.get("type") == "tool_result" and isinstance(block.get("content"), list):
                    found.update(item.get("tool_name") for item in block["content"]
                                 if isinstance(item, dict) and item.get("type") == "tool_reference")
            continue
        calls = [block for block in blocks_of(message) if block.get("type") == "tool_use"]
        searches = [call for call in calls if call.get("name") == "ToolSearch"]
        for call in searches:
            query = str((call.get("input") or {}).get("query", ""))
            loaded.update(name.strip() for name in query.removeprefix("select:").split(","))
        if searches and len(searches) == len(calls):
            own.add(index)
    return own, loaded, found


def offered_tools(body):
    """(tools ready to call, deferred tools that ToolSearch can load)."""
    ready, deferred = set(), set()
    for tool in body.get("tools") or []:
        (deferred if tool.get("defer_loading") else ready).add(tool.get("name"))
    if "ToolSearch" in ready:
        texts = [block.get("text", "") for message in body.get("messages") or [] for block in blocks_of(message)]
        system = body.get("system")
        texts += [system] if isinstance(system, str) else [block.get("text", "") for block in system or []]
        for text in texts:
            if DEFERRED_LIST not in text:
                continue
            listing = text.split(DEFERRED_LIST, 1)[1].split("\n", 1)[-1]
            for line in listing.split("\n\n", 1)[0].splitlines():
                name = TOOL_NAME.match(line.strip())
                if name:
                    deferred.add(name.group(0))
    return ready, deferred


def is_quiet(message):
    """An assistant turn with no words and no tool call, such as a reply to a notice."""
    return not any(block.get("type") == "tool_use" or (block.get("type") == "text" and block.get("text", "").strip())
                   for block in blocks_of(message))


def newest_line(messages):
    """(index of the user turn with the newest real words, those words), or (None, "").

    In a turn of tool results only a chat's message counts, since the other text there is Claude Code's own,
    such as "Tool loaded." after a ToolSearch result.
    """
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].get("role") != "user":
            continue
        blocks = blocks_of(messages[index])
        results = any(block.get("type") == "tool_result" for block in blocks)
        words = [block["text"] for block in blocks if has_words(block)
                 and (not results or block["text"].lstrip().startswith(CHAT_MESSAGE))]
        if words:
            return index, words[-1]
    return None, ""


def newest_is_notice(messages):
    """The newest user turn holds a notice and no tool result, and no real words come after the notice."""
    turns = [message for message in messages if message.get("role") == "user"]
    if not turns:
        return False
    blocks = blocks_of(turns[-1])
    if any(block.get("type") == "tool_result" for block in blocks):
        return False
    for block in reversed(blocks):
        if has_words(block):
            return False
        if block.get("type") == "text" and block.get("text", "").lstrip().startswith(NOTICES):
            return True
    return False


def steps_of(rule):
    reply = rule["reply"]
    return reply if isinstance(reply, list) else [reply]


def calls_in(step):
    return [part["tool"] for part in step.get("blocks", [step]) if "tool" in part]


def pick_reply(body):
    """The reply for one request, and the name of a missing tool or None."""
    script = load_script()
    if not is_main_loop(body):
        return {"text": script.get("side_reply", "ok")}, None
    messages = [message for message in body.get("messages") or [] if message.get("role") in ("user", "assistant")]
    if newest_is_notice(messages):
        return {"text": ""}, None
    index, line = newest_line(messages)
    rule = next((rule for rule in script.get("rules", []) if index is not None and rule["match"] in line), None)
    if rule is None:
        return {"text": "ok"}, None
    own, loaded, found = tool_searches(messages)
    done = sum(1 for number in range(index + 1, len(messages)) if messages[number].get("role") == "assistant"
               and number not in own and not is_quiet(messages[number]))
    steps = steps_of(rule)
    if done >= len(steps):
        return {"text": "done"}, None
    step = steps[done]
    ready, deferred = offered_tools(body)
    searchable = "ToolSearch" in ready
    missing = [name for name in calls_in(step) if name not in ready and name not in deferred
               and not (searchable and (name in found or name not in loaded))]
    if missing:
        return {"text": f"missing tool {missing[0]}"}, missing[0]
    to_load = sorted({name for name in calls_in(step) if name not in ready and name not in loaded})
    if to_load:
        return {"tool": "ToolSearch", "input": {"query": "select:" + ",".join(to_load), "max_results": 5}}, None
    return step, None


def blocks_for(reply, number):
    blocks = []
    for index, part in enumerate(reply.get("blocks", [reply])):
        if "tool" in part:
            blocks.append({"type": "tool_use", "id": f"toolu_lab{number:04d}{index}", "name": part["tool"],
                           "input": part["input"]})
        else:
            blocks.append({"type": "text", "text": part["text"]})
    stop = "tool_use" if any(block["type"] == "tool_use" for block in blocks) else "end_turn"
    return blocks, stop


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.send_json(200, {"data": [], "has_more": False})

    def do_POST(self):
        length = int(self.headers.get("content-length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        with lock:
            number = next(counter)
        path = self.path.split("?")[0]
        reply, missing = pick_reply(body) if path.endswith("/v1/messages") else ({}, None)
        with open(os.path.join(LOG_DIR, f"req-{number:03d}.json"), "w") as handle:
            json.dump({"path": path, "main_loop": is_main_loop(body), "reply": reply, "missing_tool": missing,
                       "body": body}, handle)
        if path.endswith("/count_tokens"):
            return self.send_json(200, {"input_tokens": 100})
        if not path.endswith("/v1/messages"):
            return self.send_json(200, {})
        time.sleep(float(reply.get("pause", 0)))
        content, stop = blocks_for(reply, number)
        usage = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0,
                 "cache_creation_input_tokens": 0}
        message = {"id": f"msg_lab{number}", "type": "message", "role": "assistant",
                   "model": body.get("model", "mock"), "content": content, "stop_reason": stop,
                   "stop_sequence": None, "usage": usage}
        if not body.get("stream"):
            return self.send_json(200, message)
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def send(event, data):
            self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())

        send("message_start", {"type": "message_start", "message": dict(message, content=[], stop_reason=None)})
        for index, block in enumerate(content):
            if block["type"] == "text":
                start = {"type": "text", "text": ""}
                delta = {"type": "text_delta", "text": block["text"]}
            else:
                start = {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}
                delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
            send("content_block_start", {"type": "content_block_start", "index": index, "content_block": start})
            send("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta})
            send("content_block_stop", {"type": "content_block_stop", "index": index})
        send("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                               "usage": {"output_tokens": 5}})
        send("message_stop", {"type": "message_stop"})
        self.wfile.flush()


class Server(ThreadingHTTPServer):
    """A ThreadingHTTPServer that skips the host name lookup between bind and listen.

    macOS drops a connect to a port that is bound but not listening yet. On a macOS CI runner the lookup can
    outlast the client's wait, so the client timed out."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


if __name__ == "__main__":
    os.makedirs(LOG_DIR, exist_ok=True)
    Server(("127.0.0.1", PORT), Handler).serve_forever()

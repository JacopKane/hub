"""The permission relay, layer 1, in Claude Code. The records are in relay_store.py, beside this file.

- PermissionRequest keeps a record of the prompt that waits in this chat,
  and PermissionDenied one of the call auto mode blocked or gave no verdict
  on (list.blocks).
- PostToolUse of the same session, agent, tool and input clears a prompt,
  since the user answered it. Stop and UserPromptSubmit in the main thread
  clear the main thread's prompts, and SubagentStop clears that subagent's
  prompts. SessionEnd clears every record and hold of the chat. A block
  stays until the user keeps it blocked, the chat ends or an hour passes
  after the last block of its tool.
- The same events tell whether the chat stopped on a block or works on, so
  its dialog shows only once the chat has stopped (relay_store.py).

The hook never answers a prompt, never refuses a call and never adds text
for the model.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
for folder in (LIB, HERE):
    if folder not in sys.path:
        sys.path.insert(0, folder)

from hub import sessions  # noqa: E402

import relay_store  # noqa: E402

PART = relay_store.PART


def is_coordinator(receiver, name):
    """Whether a message goes to the coordinator, by its name, its name with a [ref] or its address."""
    receiver = str(receiver or "")
    return sessions.same_name(receiver.split(" [")[0], name) or sessions.same_name(sessions.chat_at(receiver), name)


def handle(event, hook_input, flags, answer):
    if not flags.runs(f"{PART}.list"):
        return
    session = hook_input.get("session_id")
    agent = str(hook_input.get("agent_id") or "")
    if event == "PermissionRequest":
        relay_store.add(relay_store.PROMPT, hook_input)
    elif event == "PermissionDenied":
        if flags.runs(f"{PART}.list.blocks"):
            relay_store.add(relay_store.BLOCK, hook_input, hook_input.get("reason") or "")
    elif event == "PostToolUse":
        tool = relay_store.clean(hook_input.get("tool_name") or "", 200)
        tool_input = hook_input.get("tool_input")
        relay_store.call_ran(session, agent, tool, tool_input)
        if tool == "SendMessage" and not agent and isinstance(tool_input, dict) \
                and is_coordinator(tool_input.get("to"), flags.value("coordinator.name") or "HUB"):
            relay_store.told_coordinator(session)
    elif event in ("Stop", "UserPromptSubmit") and not agent:
        relay_store.clear(session, keep=lambda record: record["kind"] != relay_store.PROMPT or record["agent"])
        if event == "Stop":
            relay_store.turn_ended(session, hook_input.get("background_tasks"))
        else:
            relay_store.turn_started(session)
    elif event == "SubagentStop" and agent:
        relay_store.clear(session, keep=lambda record: record["kind"] != relay_store.PROMPT
                          or record["agent"] != agent)
        relay_store.agent_ended(session, agent)
    elif event == "SessionEnd":
        relay_store.clear(session)
        relay_store.end_holds(session)

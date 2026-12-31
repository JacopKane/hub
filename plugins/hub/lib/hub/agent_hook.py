#!/usr/bin/env python3
"""The SubagentStart hook, which gives every agent hub's rules when it starts.

    python3 -I agent_hook.py   reads the hook input on stdin

It applies first when the settings changed (see apply.ensure_fresh), then
prints the agent text (slots.write_agent_text) as additionalContext. An empty
agent text prints nothing, and so does every start after the step's uninstall.
A fork gets nothing either, because it starts from its main chat's context,
which holds the start text and so the same rules already.
An error goes to errors.log, and the hook prints nothing, so a broken hub
never stops an agent from starting.
"""
import json
import os
import sys

LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import apply, files, private_chats, resolve, slots, uninstall  # noqa: E402

EVENT = "SubagentStart"
FORK = "fork"  # the agent_type Claude Code sends when a fork starts


def main():
    try:
        try:
            hook_input = json.loads(sys.stdin.read())
            session, agent_type = hook_input.get("session_id"), hook_input.get("agent_type")
        except (ValueError, AttributeError):
            session, agent_type = None, None
        if agent_type == FORK or uninstall.is_out():
            return 0
        apply.ensure_fresh(None if private_chats.is_private(session) else session)  # so a private chat's id is not kept
        text = files.read_text(slots.agent_path("claude_code")) or ""
    except Exception:  # a broken hub never stops an agent
        import traceback
        try:
            files.append_text(files.state_path("errors.log"), f"{resolve.now()} agent_hook\n{traceback.format_exc()}\n")
        except OSError:
            pass
        return 0
    if text:
        sys.stdout.write(slots.as_json(text, EVENT) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

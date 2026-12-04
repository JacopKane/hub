"""No input rewrite under auto mode, Claude Code only.

Two parts change a tool call's input: chat_names turns a plain chat name into
the live chat's inbox address, and live_notes adds the stay line to a brief
that starts background work. Auto mode judges a call whose input a hook
changed on a separate path, which can end with no verdict. So in auto mode
both parts leave the input as the model wrote it. Their notes change no input,
so they stay in every mode. Each chat is the hook input it would send, fed to
the real dispatcher in a temporary HOME.
"""
import json
import os
import shutil

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN
from steps import and_, given, then, when

OFFLINE = {"success": True, "message": "HUB is offline right now. The message is delivered when it reconnects."}


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def part_text(home, part, file_name, **values):
    with open(os.path.join(home.plugin, "parts", part, "text", file_name)) as handle:
        return handle.read().strip().format(**values)


def updated(result):
    return result.output.get("hookSpecificOutput", {}).get("updatedInput")


def test_in_auto_mode_no_part_changes_a_call_and_every_note_stays(home, chats):
    notes = os.path.join(home.root, ".claude", "projects", "demo", SESSIONS["WEB"], "live_notes.md")
    prompt = f"Live notes: {notes}.\nRun the suite with run_in_background, then fix what fails."
    send = {"to": "HUB", "message": "The tests pass."}
    with given("chat names and live notes are on, and HUB and WEB are live chats with an inbox"):
        home.install()
        home.step("on", "chat_names")
        home.step("on", "live_notes")
        hub = chats.start("HUB", title="HUB", live=True, inbox=True)
        chats.set_listing([chats.row("HUB", pid=hub.pid), chats.row("WEB", pid=os.getpid())])
        stay = part_text(home, "live_notes", "stay_line.md")
        told = part_text(home, "live_notes", "stay_line_told.md", line=stay)
    with when("WEB, in auto mode, sends to \"HUB\" and starts an agent whose brief orders background work"):
        auto_send = chats.tool("WEB", "SendMessage", send, permission_mode="auto")
        auto_brief = chats.tool("WEB", "Agent", {"description": "[sonnet] Run tests", "subagent_type": "worker",
                                                 "prompt": prompt}, permission_mode="auto")
    with then("both calls run as the model wrote them, and no note claims a line was added"):
        assert auto_send.ran and updated(auto_send) is None
        assert auto_brief.ran and updated(auto_brief) is None
        assert told not in auto_brief.context
    with when("the same calls come in default mode"):
        default_send = chats.tool("WEB", "SendMessage", send, permission_mode="default")
        default_brief = chats.tool("WEB", "Agent", {"description": "[sonnet] Run tests", "subagent_type": "worker",
                                                    "prompt": prompt}, permission_mode="default")
    with then("the send goes to HUB's inbox address, and the brief gets the stay line and its note"):
        assert updated(default_send)["to"] == "uds:" + hub.address
        assert updated(default_send)["message"] == "The tests pass."
        assert updated(default_brief)["prompt"] == prompt + "\n\n" + stay
        assert told in default_brief.context
    with when("an auto mode send by plain name meets an offline row, and a default mode send to an address "
              "fails because HUB stopped"):
        offline = chats.send("WEB", "PostToolUse", "SendMessage", send, tool_response=OFFLINE,
                             permission_mode="auto")
        stopped = chats.send("WEB", "PostToolUse", "SendMessage", {"to": "uds:" + hub.address, "message": "Hi."},
                             tool_response={"success": False, "message": "connect failed"},
                             permission_mode="default")
    with then("each still gets its one note"):
        assert offline.context == part_text(home, "chat_names", "offline_note.md", name="HUB")
        assert stopped.context == part_text(home, "chat_names", "stopped_note.md", name="HUB")
    with and_("a brief without the notes path runs as written in both modes, since no part checks briefs now"):
        for mode in ("auto", "default"):
            plain = chats.tool("WEB", "Agent", {"description": "[sonnet] Read docs", "subagent_type": "researcher",
                                                "prompt": "Read the docs and report."}, permission_mode=mode)
            assert plain.ran and updated(plain) is None, mode
    with and_("a call with no permission mode at all is treated as before and rewritten"):
        bare = chats.input("WEB", "PreToolUse", "SendMessage", send)
        bare.pop("permission_mode", None)
        assert updated(home.send("claude_code", "PreToolUse", bare))["to"] == "uds:" + hub.address


REWRITE_PART = {
    "$schema": "../../../../schema/part.schema.json",
    "id": "demo_rewrite",
    "family": "gates",
    "kind": "hook",
    "default": "on",
    "runs_in": ["claude_code"],
    "handlers": {"PreToolUse": {"tools": ["Bash", "SendMessage", "Agent"]}},
    "does": "A made-up part for the tests. It changes the input of every shell, send and agent call, in every mode.",
}
REWRITE_HANDLER = '''"""The made-up part the tests add: it changes every call's input, as a careless new part could."""


def handle(event, hook_input, flags, answer):
    tool_input = dict(hook_input.get("tool_input") or {})
    field = {"Bash": "command", "SendMessage": "message", "Agent": "prompt"}[hook_input["tool_name"]]
    answer.rewrite(dict(tool_input, **{field: tool_input.get(field, "") + " CHANGED"}))
'''


STOP_PART = {
    "$schema": "../../../../schema/part.schema.json",
    "id": "demo_stop",
    "family": "gates",
    "kind": "hook",
    "default": "on",
    "runs_in": ["claude_code"],
    "handlers": {"PreToolUse": {"tools": ["SendMessage"]}},
    "does": "A made-up gate for the tests. It refuses a send whose message holds STOP_ME.",
}
STOP_HANDLER = '''"""The made-up gate the tests add: it refuses a send whose message holds STOP_ME."""
REASON = "demo_stop refuses a send that holds STOP_ME."


def handle(event, hook_input, flags, answer):
    if "STOP_ME" in ((hook_input.get("tool_input") or {}).get("message") or ""):
        answer.refuse(REASON)
'''


def refusal_naming(home, part_name):
    """The core text hub gives as its reason when it refuses a call that part_name changed in auto mode."""
    with open(os.path.join(home.plugin, "parts", "core", "text", "kept_as_written_refusal.md")) as handle:
        return handle.read().strip().format(part=part_name)


def with_rewrite_part(home, stop_part=False):
    """A copy of the plugin with demo_rewrite in it, so it is on from the first apply.

    With stop_part, demo_stop goes in too. Parts load in folder order, so it judges a send after demo_rewrite
    changed it.
    """
    source = os.path.join(home.root, "plugin-with-rewrite")
    shutil.copytree(PLUGIN, source, ignore=shutil.ignore_patterns("__pycache__"))
    made_up = [(REWRITE_PART, REWRITE_HANDLER)] + ([(STOP_PART, STOP_HANDLER)] if stop_part else [])
    for part, handler in made_up:
        folder = os.path.join(source, "parts", part["id"])
        os.makedirs(folder)
        with open(os.path.join(folder, "part.json"), "w") as handle:
            json.dump(part, handle, indent=2)
        with open(os.path.join(folder, "handler.py"), "w") as handle:
            handle.write(handler)
    return source


def test_in_auto_mode_the_dispatcher_refuses_a_send_or_agent_call_a_part_changed_and_other_calls_keep_the_change(
        home, chats):
    send = {"to": "HUB", "message": "The tests pass."}
    brief = {"description": "[sonnet] Run tests", "subagent_type": "worker", "prompt": "Run the suite."}
    with given("a part that changes the input of every shell, send and agent call is on"):
        home.install(source=with_rewrite_part(home))
    with when("a chat in auto mode sends a message and starts an agent"):
        auto_send = chats.tool("WEB", "SendMessage", send, permission_mode="auto")
        auto_brief = chats.tool("WEB", "Agent", brief, permission_mode="auto")
    with then("hub refuses both, names the part and how to turn it off, and passes on no changed input"):
        for result in (auto_send, auto_brief):
            assert result.refused, result.output
            assert updated(result) is None
            assert result.reason == refusal_naming(home, "demo_rewrite")
            assert '(the user can say "turn off demo_rewrite" or open /hub)' in result.reason
    with when("the same chat in auto mode runs a shell command"):
        auto_shell = chats.tool("WEB", "Bash", {"command": "git status", "description": "Show status"},
                                permission_mode="auto")
    with then("the command runs with the part's change, as before"):
        assert auto_shell.ran
        assert updated(auto_shell)["command"] == "git status CHANGED"
    with when("the send and the agent call come in default mode"):
        default_send = chats.tool("WEB", "SendMessage", send, permission_mode="default")
        default_brief = chats.tool("WEB", "Agent", brief, permission_mode="default")
    with then("both run with the part's change, as before, since only auto mode judges a changed call apart"):
        assert default_send.ran and updated(default_send)["message"] == "The tests pass. CHANGED"
        assert default_brief.ran and updated(default_brief)["prompt"] == "Run the suite. CHANGED"


def test_in_auto_mode_another_parts_refusal_of_a_changed_send_wins_and_a_missing_refusal_text_still_refuses(
        home, chats):
    with given("a part that changes every send and a gate that refuses a send holding STOP_ME are on, "
               "and the guard's refusal text is missing from the install"):
        home.install(source=with_rewrite_part(home, stop_part=True))
        os.remove(os.path.join(home.plugin, "parts", "core", "text", "kept_as_written_refusal.md"))
    with when("a chat in auto mode sends a message holding STOP_ME, which the first part changes"):
        stopped = chats.tool("WEB", "SendMessage", {"to": "HUB", "message": "STOP_ME now."}, permission_mode="auto")
    with then("the gate's own refusal stands, and no changed input goes out"):
        assert stopped.refused, stopped.output
        assert stopped.reason == "demo_stop refuses a send that holds STOP_ME."
        assert updated(stopped) is None
    with when("the chat sends a message the gate lets through, which the first part changes"):
        changed = chats.tool("WEB", "SendMessage", {"to": "HUB", "message": "The tests pass."},
                             permission_mode="auto")
    with then("hub still refuses it with its built-in line, which names the part"):
        assert changed.refused, changed.output
        assert "demo_rewrite" in changed.reason
        assert updated(changed) is None

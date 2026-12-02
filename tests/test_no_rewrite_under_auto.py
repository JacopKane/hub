"""No input rewrite under auto mode, Claude Code only.

Two parts change a tool call's input: chat_names turns a plain chat name into
the live chat's inbox address, and live_notes adds the stay line to a brief
that starts background work. Auto mode judges a call whose input a hook
changed on a separate path, which can end with no verdict. So in auto mode
both parts leave the input as the model wrote it. Their notes and the brief
check change no input, so they stay in every mode. Each chat is the hook input
it would send, fed to the real dispatcher in a temporary HOME.
"""
import os

import pytest

from chats import SESSIONS, Chats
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


def test_in_auto_mode_no_part_changes_a_call_and_every_note_and_refusal_stays(home, chats):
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
    with and_("a brief without the notes path is refused in both modes, since a refusal changes no input"):
        for mode in ("auto", "default"):
            refused = chats.tool("WEB", "Agent", {"description": "[sonnet] Read docs", "subagent_type": "researcher",
                                                  "prompt": "Read the docs and report."}, permission_mode=mode)
            assert refused.refused, mode
            assert refused.reason == part_text(home, "live_notes", "brief_hint.md", path=notes)
    with and_("a call with no permission mode at all is treated as before and rewritten"):
        bare = chats.input("WEB", "PreToolUse", "SendMessage", send)
        bare.pop("permission_mode", None)
        assert updated(home.send("claude_code", "PreToolUse", bare))["to"] == "uds:" + hub.address

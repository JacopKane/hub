"""Phone names: the name and the Remote Control connection that the mod sends with /rename.

The mod reads the screen model as a child of its chat, so each chat here is a
small process that runs the real step the same way. Only the file Claude Code
keeps for a running chat is made up. The mod's side, which is when /rename
runs, is in plugins/hub/mod/tests/hub.test.tsx.
"""
import json
import os
import sys

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

PHONE_NAMES = "remote_control.phone_names"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def running_chat(home, chats):
    home.install()
    return chats.start("WEB", title="WEB", live=True, commands=True)


def claude_file(home, chat):
    return os.path.join(home.root, ".claude", "sessions", f"{chat.pid}.json")


def claude_writes(home, chat, text=None, **changes):
    """Write the chat's session file as Claude Code does, with a user's name and a connection, then the changes."""
    record = {"pid": chat.pid, "sessionId": chat.session, "cwd": home.work, "kind": "interactive",
              "entrypoint": "cli", "name": "WEB", "nameSource": "user", "bridgeSessionId": "bridge-one", **changes}
    os.makedirs(os.path.dirname(claude_file(home, chat)), exist_ok=True)
    with open(claude_file(home, chat), "w") as handle:
        handle.write(json.dumps({key: value for key, value in record.items() if value is not None})
                     if text is None else text)


def mod_reads(home, chat, through_shell=False):
    """The screen as the mod of `chat` reads it."""
    step = [sys.executable, "-I", os.path.join(home.plugin, "lib", "hub_switch.py"), "screen", "--json", "--band"]
    code, out, err = chat.run(["sh", "-c", '"$@"; exit $?', "sh", *step] if through_shell else step)
    assert code == 0, out + err
    return json.loads(out)


def test_the_phone_gets_the_name_the_user_gave_the_chat(home, chats):
    with given("hub on its defaults, and a running chat with a user's name and a Remote Control connection"):
        web = running_chat(home, chats)
        claude_writes(home, web)
    with when("the mod reads the screen"):
        first = mod_reads(home, web)["phone_name"]
    with then("it holds the name, the chat's session and a key for the connection, and not the connection itself"):
        assert first["name"] == "WEB" and first["session"] == SESSIONS["WEB"]
        assert first["connection"] and "bridge-one" not in json.dumps(first)
    with and_("a process between the chat and the step changes nothing"):
        assert mod_reads(home, web, through_shell=True)["phone_name"] == first
    with when("the user renames the chat, and Claude Code's file ends in a stray bracket"):
        claude_writes(home, web, name="Müller & sons \"v2\" 🚀")
        with open(claude_file(home, web), "a") as handle:
            handle.write("}")
    with then("the screen holds the new name and the same connection"):
        assert mod_reads(home, web)["phone_name"] == {**first, "name": "Müller & sons \"v2\" 🚀"}
    with when("Remote Control connects again"):
        claude_writes(home, web, bridgeSessionId="bridge-two")
        second = mod_reads(home, web)["phone_name"]
    with then("the connection is a new one"):
        assert second["name"] == "WEB" and second["connection"] != first["connection"]
    with when("the user switches to another conversation that keeps the connection"):
        claude_writes(home, web, sessionId=SESSIONS["DOCS"], name="DOCS", bridgeSessionId="bridge-two")
        other = mod_reads(home, web)["phone_name"]
    with then("the key is a new one too, because the other conversation has its own name"):
        assert (other["name"], other["session"]) == ("DOCS", SESSIONS["DOCS"])
        assert other["connection"] not in (first["connection"], second["connection"])
    with when("the user turns the switch off"):
        claude_writes(home, web)
        home.step("off", PHONE_NAMES)
    with then("the screen holds no name, and Remote Control itself stays on"):
        assert mod_reads(home, web)["phone_name"] is None
        assert home.show("--all")["flags"]["remote_control"]["runs"] is True
    with when("the user turns it on again"):
        home.step("on", PHONE_NAMES)
    with then("the name is back"):
        assert mod_reads(home, web)["phone_name"] == first
    with when("the user turns remote_control off"):
        home.step("off", "remote_control")
    with then("the screen holds no name"):
        assert mod_reads(home, web)["phone_name"] is None


def test_nothing_is_sent_when_hub_is_not_sure(home, chats):
    with given("a running chat whose name the mod reads"):
        web = running_chat(home, chats)
        claude_writes(home, web)
        sure = mod_reads(home, web)
        assert sure["phone_name"]["name"] == "WEB"
    unsure = {
        "Remote Control is not connected": {"bridgeSessionId": None},
        "the connection is empty": {"bridgeSessionId": ""},
        "the connection is not a text": {"bridgeSessionId": 7},
        "Claude Code made the name up": {"nameSource": "derived"},
        "nothing says who gave the name": {"nameSource": None},
        "the chat runs in the background": {"kind": "bg"},
        "the chat runs in an editor": {"entrypoint": "claude-vscode"},
        "no session is named": {"sessionId": None},
        "there is no name": {"name": None},
        "the name is empty": {"name": ""},
        "the name is only spaces": {"name": "   "},
        "the name is not a text": {"name": ["WEB"]},
        "the name has a line break": {"name": "WEB\n/clear"},
        "the name has a hidden direction mark": {"name": "WEB‮"},
        "the name is longer than 200 characters": {"name": "W" * 201},
    }
    for reason, changes in unsure.items():
        with when(reason):
            claude_writes(home, web, **changes)
        with then("the screen holds no name, and the rest of it is as before"):
            assert mod_reads(home, web) == {**sure, "phone_name": None}, reason
    broken = {"cut off": '{"sessionId": "0000', "empty": "", "a list": "[1]", "nested too deep": "[" * 60_000,
              "not UTF-8": None, "missing": None}
    for reason, text in broken.items():
        with when(f"Claude Code's file is {reason}"):
            claude_writes(home, web, text=text)
            if reason == "not UTF-8":
                with open(claude_file(home, web), "wb") as handle:
                    handle.write(b'{"name": "\xff"}')
            if reason == "missing":
                os.unlink(claude_file(home, web))
        with then("the screen holds no name, and the rest of it is as before"):
            assert mod_reads(home, web) == {**sure, "phone_name": None}, reason
    with when("the file is whole, but padded past the size hub reads"):
        claude_writes(home, web)
        with open(claude_file(home, web), "a") as handle:
            handle.write(" " * 5_000_000)
    with then("the screen holds no name"):
        assert mod_reads(home, web)["phone_name"] is None
    with when("the longest name that fits is set"):
        claude_writes(home, web, name="W" * 200)
    with then("the screen holds it"):
        assert mod_reads(home, web)["phone_name"]["name"] == "W" * 200

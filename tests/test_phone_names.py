"""Phone names: the name and the Remote Control connection that the mod sends with /rename.

The mod reads the screen model as a child of its chat, so each chat here is a
small process that runs the real step the same way. Only the session file and
the transcript, which Claude Code writes, are made up. The mod's side, which is when /rename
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
              "entrypoint": "cli", "name": "WEB", "nameSource": "user", "bridgeSessionId": "bridge-one", "status": "idle",
              **changes}
    os.makedirs(os.path.dirname(claude_file(home, chat)), exist_ok=True)
    with open(claude_file(home, chat), "w") as handle:
        handle.write(json.dumps({key: value for key, value in record.items() if value is not None})
                     if text is None else text)


def title(text, session=SESSIONS["WEB"]):
    return {"type": "custom-title", "customTitle": text, "sessionId": session}


COLOR_ROW = {"type": "agent-color", "agentColor": "blue", "sessionId": SESSIONS["WEB"]}


def message(text):
    return {"type": "user", "sessionId": SESSIONS["WEB"], "message": {"role": "user", "content": text}}


def claude_keeps(home, session, *records, folder="demo"):
    """Write a conversation's transcript as Claude Code does, one record a line. A text is written as it is."""
    path = os.path.join(home.root, ".claude", "projects", folder, f"{session}.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("".join((record if isinstance(record, str) else json.dumps(record)) + "\n" for record in records))
    return path


def mod_reads(home, chat, through_shell=False):
    """The screen as the mod of `chat` reads it, without the chat's color, which follows the same files.

    test_chat_colors.py checks the color."""
    step = [sys.executable, "-I", os.path.join(home.plugin, "lib", "hub_switch.py"), "screen", "--json", "--band"]
    code, out, err = chat.run(["sh", "-c", '"$@"; exit $?', "sh", *step] if through_shell else step)
    assert code == 0, out + err
    screen = json.loads(out)
    del screen["chat_color"]
    return screen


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
        "a dialog is open, such as the /resume picker": {"status": "waiting"},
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


def test_a_conversation_gets_only_the_name_it_holds_itself(home, chats):
    web_session, long_message = SESSIONS["WEB"], message("x" * 300_000)
    # With the title's line before it, this message fills the 256 KB that hub reads.
    title_line, empty_message = json.dumps(title("WEB")) + "\n", json.dumps(message("")) + "\n"
    filling_message = message("x" * (256 * 1024 - len(title_line) - len(empty_message)))
    with given("a chat named WEB that has no transcript yet, because nobody has sent a prompt"):
        web = running_chat(home, chats)
        claude_writes(home, web)
        sure = mod_reads(home, web)
    with then("the screen holds the name"):
        assert sure["phone_name"]["name"] == "WEB"
    with_the_name = {
        "the conversation holds that title": [message("hello"), title("WEB"), message("more")],
        "it had another title before": [title("OLD"), title("WEB")],
        "another conversation's title comes after it": [title("WEB"), title("DOCS", SESSIONS["DOCS"])],
        "a message after it quotes a title record": [title("WEB"), message(json.dumps(title("DOCS")))],
        "a tool's answer after it holds another title record": [
            title("WEB"), {**message("done"), "toolUseResult": title("DOCS")}],
        "a longer message comes before it": [long_message, title("WEB")],
        "it is the first line of a transcript that hub reads whole": [title("WEB"), filling_message],
        "a new chat holds only its color": [COLOR_ROW],
        "a new chat holds its color and the rows that Claude Code adds": [
            {"type": "mode", "mode": "normal", "sessionId": web_session}, {"type": "attachment", "attachment": {}},
            COLOR_ROW, {"type": "system", "subtype": "local_command", "content": "/color"}],
        "Claude Code is still writing the last line": [title("WEB"), '{"type": "custom-title", "customTi'],
    }
    for reason, records in with_the_name.items():
        with when(reason):
            claude_keeps(home, web_session, *records)
        with then("the screen holds the name"):
            assert mod_reads(home, web) == sure, reason
    # After /resume to a conversation without a name, Claude Code's session file keeps the old chat's name.
    without_the_name = {
        "the conversation has no title": [message("hello")],
        "its transcript is empty": [],
        "it has a color and a message, and no title": [COLOR_ROW, message("hello")],
        "it has a color and another title": [COLOR_ROW, title("DOCS")],
        "it has another title": [title("WEB"), title("DOCS")],
        "its title was emptied": [title("WEB"), title(None)],
        "only a message quotes a title record": [message(json.dumps(title("WEB")))],
        "only a tool's answer holds a title record": [{**message("done"), "toolUseResult": title("WEB")}],
        "only another conversation's title is in it": [title("WEB", SESSIONS["DOCS"])],
        "the last title comes before the part hub reads": [title("WEB"), long_message],
        "the part hub reads starts at a title inside a line that was never finished": [
            '{"toolUseResult": ' + json.dumps(title("WEB")), filling_message],
        "a title line is no record": ['["custom-title"]', '"custom-title"', '{"custom-title": ' + "[" * 60_000],
    }
    for reason, records in without_the_name.items():
        with when(reason):
            claude_keeps(home, web_session, *records)
        with then("the screen holds no name, and the rest of it is as before"):
            assert mod_reads(home, web) == {**sure, "phone_name": None}, reason
    with when("Claude Code writes the title again after the long message"):
        claude_keeps(home, web_session, title("WEB"), long_message, title("WEB"))
    with then("the name is back"):
        assert mod_reads(home, web) == sure
    projects = os.path.join(home.root, ".claude", "projects")
    with and_("a file beside the project folders changes nothing"):
        open(os.path.join(projects, ".DS_Store"), "w").close()
        assert mod_reads(home, web) == sure
    with when("a second project folder holds the same conversation under another title"):
        second = claude_keeps(home, web_session, title("DOCS"), folder="other")
    with then("the screen holds no name, because hub can not tell which one is right"):
        assert mod_reads(home, web)["phone_name"] is None
        os.unlink(second)
    for folder in (projects, os.path.join(projects, "demo")):
        with when(f"hub cannot look into the folder {os.path.basename(folder)}"):
            os.chmod(folder, 0)
            try:
                unseen = mod_reads(home, web)
            finally:
                os.chmod(folder, 0o700)
        with then("the screen holds no name, because the transcript may hold another one"):
            assert unseen == {**sure, "phone_name": None}, folder
    with when("the session id is a pattern that would match the transcript"):
        claude_keeps(home, web_session, title("DOCS"))
        claude_writes(home, web, sessionId="*")
    with then("the pattern finds no transcript"):
        assert mod_reads(home, web)["phone_name"]["session"] == "*"
    with when("the session id is one that no file can have"):
        claude_writes(home, web, sessionId="WEB\0")
    with then("the screen holds no name, and the rest of it is as before"):
        assert mod_reads(home, web) == {**sure, "phone_name": None}

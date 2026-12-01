"""An install from before hub removed its message queue updates and uninstalls with no message lost.

Older versions held a message to an idle chat in hub's state folder for a
few minutes, so two quick messages woke it once. hub no longer holds
anything. Each chat is the hook input it would send, fed to the real
dispatcher, and the steps are the real hub_switch.py under a fake HOME.
"""
import json
import os

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

QUEUE_FLAGS = {"queue": {"by": "model", "value": "on"}, "queue.hold_seconds": {"by": "user", "value": 600},
               "queue.version_guard.versions": {"by": "user", "value": ["2.1.319"]},
               "queue.flush_job": {"by": "user", "value": "on"}}


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def queue_folder(home, *parts):
    return os.path.join(home.state, "queue", *parts)


def kept_file(home):
    return os.path.join(home.state, "held", "queue-undelivered.jsonl")


def held_item(sender="LOBBY", receiver="WEB", body="The build is green.", **changes):
    """One message as an older hub held it, in that hub's own shape."""
    item = {"held_at": 1764590000.0, "receiver_socket": "/tmp/web.sock", "receiver_session": SESSIONS[receiver],
            "receiver_name": receiver, "sender_address": "uds:/tmp/lobby.sock", "sender_session": SESSIONS[sender],
            "sender_name": sender, "sender_class": "main", "hop_chain": [], "body": body, "quiet": 120,
            "limit": 300, "versions": ["2.1.316", "2.1.318", "2.1.319"]}
    item.update(changes)
    return item


def old_queue_state(home, held_lines, receiver="WEB"):
    """What an older hub's queue left in the state folder: held messages, its switch, lock, log and a saved copy."""
    os.makedirs(queue_folder(home, "held"), exist_ok=True)
    if held_lines is not None:
        with open(queue_folder(home, "held", SESSIONS[receiver] + ".jsonl"), "w") as handle:
            handle.write("".join(line + "\n" for line in held_lines))
    for name, text in (("off", ""), ("lock", ""), ("heartbeat", "1764590000\n"),
                       ("events.jsonl", json.dumps({"event": "held", "at": 1764590000.0}) + "\n"),
                       ("undelivered.jsonl", json.dumps(held_item(body="An older copy.", why="that chat is gone"))
                        + "\n")):
        with open(queue_folder(home, name), "w") as handle:
            handle.write(text)


def kept(home):
    if not os.path.exists(kept_file(home)):
        return []
    with open(kept_file(home)) as handle:
        return [json.loads(line) for line in handle]


def test_a_message_the_old_queue_held_goes_back_to_its_sender_and_the_queue_folder_goes(home, chats):
    with given("an older install whose queue holds LOBBY's message to WEB, a chat on 2.1.319"):
        home.install()
        old_queue_state(home, [json.dumps(held_item())])
    with and_("a restart run that was cut off left its mark on WEB, which only the queue read"):
        restart_mark = os.path.join(home.state, "sessions", "restarting", SESSIONS["WEB"] + ".json")
        os.makedirs(os.path.dirname(restart_mark))
        home.write_json(restart_mark, {"pid": 1, "time": 1764590000.0})
    with when("the updated hub applies its settings"):
        applied = home.step("apply")
    with then("apply says the message went back to LOBBY, and the queue's folder and the restart marks are gone"):
        assert "1 message the removed message queue held went back to the chat that sent it" in applied.stdout
        assert not os.path.exists(queue_folder(home)) and not os.path.exists(os.path.dirname(restart_mark))
        assert os.path.isdir(os.path.join(home.state, "sessions"))
        assert "Traceback" not in applied.stdout + applied.stderr and home.errors() == ""
    with and_("the copy the queue had saved of an older undelivered message is kept for the user"):
        assert [item["body"] for item in kept(home)] == ["An older copy."]
    with when("LOBBY takes its next turn"):
        turn = chats.send("LOBBY", "UserPromptSubmit", prompt="next task")
    with then("LOBBY is told its message to WEB was not delivered, with the whole text to send again"):
        assert "WEB" in turn.context and "The build is green." in turn.context
        assert "Send it again" in turn.context
    with and_("WEB is told nothing, and LOBBY's next turn does not repeat it"):
        assert "The build is green." not in chats.send("WEB", "UserPromptSubmit", prompt="hi").context
        assert "The build is green." not in chats.send("LOBBY", "UserPromptSubmit", prompt="again").context
    with when("apply runs again"):
        again = home.step("apply")
    with then("it says nothing about the queue, and no folder comes back"):
        assert "queue" not in again.stdout and not os.path.exists(queue_folder(home))
        assert [item["body"] for item in kept(home)] == ["An older copy."]


def test_a_message_with_no_sender_or_a_broken_line_is_kept_for_the_user(home, chats):
    with given("an older install whose queue holds a message with no sender session and a line it can not read"):
        home.install()
        old_queue_state(home, [json.dumps(held_item(body="Who sent me?", sender_session=None)), "{not json"])
    with when("the updated hub applies its settings"):
        applied = home.step("apply")
    with then("both are kept beside the older copy, apply names the file, and the queue's folder is gone"):
        assert [item.get("body") for item in kept(home)] == ["An older copy.", "Who sent me?", None]
        assert kept(home)[2]["unreadable_line"] == "{not json"
        assert "2 messages the removed message queue held could not go back to a chat" in applied.stdout
        assert kept_file(home) in applied.stdout
        assert not os.path.exists(queue_folder(home))
    with given("an older install whose queue left only an empty held folder"):
        old_queue_state(home, None)
        os.unlink(queue_folder(home, "undelivered.jsonl"))
    with when("apply runs"):
        applied = home.step("apply")
    with then("it works, says nothing about the queue, and the folder is gone"):
        assert "queue" not in applied.stdout and not os.path.exists(queue_folder(home))
        assert home.errors() == ""


def test_uninstall_keeps_a_message_the_old_queue_held_for_the_user(home):
    with given("an older install whose queue holds LOBBY's message to WEB"):
        home.install()
        old_queue_state(home, [json.dumps(held_item(body="Do not drop me."))])
    with when("the user uninstalls hub before any update applied"):
        removed = home.step("uninstall")
    with then("the message is kept in hub's held folder, which uninstall keeps and names"):
        assert [item["body"] for item in kept(home)] == ["An older copy.", "Do not drop me."]
        assert "could not go back to a chat" in removed.stdout
        assert "to delete the files hub held for you" in removed.stdout
    with and_("nothing else of the queue is left"):
        assert not os.path.exists(queue_folder(home))


def test_old_queue_settings_load_clean_and_a_send_to_an_idle_chat_is_never_held(home, chats):
    with given("a settings file from an older hub with the queue on, by a model, and its options set"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {}).update(QUEUE_FLAGS)
        home.write_json(home.user_file, data)
        home.step("apply")
    with then("no step lists a queue flag, and the doctor names none"):
        shown = home.show("--all")["flags"]
        assert not [name for name in shown if name.split(".", 1)[0] == "queue"]
        assert "restart" in shown
        doctor = home.step("doctor", check=False).stdout.replace(home.root, "HOME")  # the path holds this test's name
        assert "queue" not in doctor
    with and_("no queue flag can be set any more"):
        refused = home.step("set", "queue.hold_seconds", "60", check=False)
        assert refused.returncode == 1 and "no flag named" in refused.stderr
    with when("the user changes another value, so hub writes the settings file"):
        home.step("set", "restart.ask_first", "off")
    with then("the file holds the new value and no longer names the queue"):
        flags = home.settings()["flags"]
        assert flags["restart.ask_first"]["value"] == "off"
        assert not [name for name in flags if name.split(".", 1)[0] == "queue"]
    with given("LOBBY and WEB are live, idle main chats on Claude Code 2.1.319"):
        chats.set_version("2.1.319")
        live = {name: chats.start(name, title=name, live=True, inbox=True) for name in ("LOBBY", "WEB")}
        for name in live:
            transcript = chats.input(name, "Stop")["transcript_path"]
            os.makedirs(os.path.dirname(transcript), exist_ok=True)
            with open(transcript, "w") as handle:
                handle.write(json.dumps({"type": "user", "message": {"role": "user", "content": "go"}}) + "\n")
        chats.set_listing([chats.row(name, pid=chat.pid, status="idle") for name, chat in live.items()])
    with when("LOBBY sends WEB a message"):
        home.env["CLAUDE_CODE_MESSAGING_SOCKET"] = live["LOBBY"].address
        try:
            sent = chats.tool("LOBBY", "SendMessage", {"to": "uds:" + live["WEB"].address, "message": "Hi WEB."})
        finally:
            del home.env["CLAUDE_CODE_MESSAGING_SOCKET"]
    with then("the send runs natively: no refusal, no ask, no signal, and nothing is held"):
        assert not sent.refused and "queue" not in json.dumps(sent.output).lower()
        assert not [signal for signal in home.signals() if "queue" in json.dumps(signal)]
        assert not os.path.exists(queue_folder(home))

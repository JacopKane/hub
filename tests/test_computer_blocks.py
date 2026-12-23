"""Every step refusal of the computer tools starts off, and the user turns each one on as a block in plain words.

The switch step maps a sentence such as "block send buttons" to computer_control.blocks.send_buttons. The launcher
reads the blocks at each call, so a block turned on or off reaches a running chat at its next call. The user's own
words, such as Delete, block rows and menu items that say them, and an empty list blocks nothing. The Bash refusal
of cua-driver and the user's words for adding an app are blocks too, and every change to the app list goes into
hub's history, so undo takes it back.

These scenarios talk to the launcher as Claude Code does, through the fake cua-driver of
tests/test_computer_control.py and TextEdit's made-up rows. The fake refuses kill_app on an app it did not launch
while the manifest hub writes says terminate: driver_launched, as the real driver's manifest rule does.
"""
import json
import os
import shlex
import sys

from chats import SESSIONS
from steps import and_, given, then, when
from test_computer_apps import (SEEDS, SEEDS_ID, SENSOR, WATER, WATER_ID, add, app, apps_folder, command_line,
                                in_chat, listed, log, one_chat, refused, run_in_chat)
from test_computer_control import (ALLOWED, NOT_AROUND, TEXTEDIT, apps_state, assert_refused, fake_driver,
                                   never_state, records, started_launcher, text)
from test_state_files import chats  # noqa: F401

BLOCKS = "computer_control.blocks."
SEND, FORCE_QUIT, WORDS, SHORTCUTS = (BLOCKS + name for name in ("send_buttons", "force_quit", "words", "shortcuts"))
DRIVER_IN_BASH, APP_WORDS = BLOCKS + "driver_in_bash", BLOCKS + "app_words"
token = "s00000009:{}".format  # the rows of textedit_made_up_rows.json
PASSWORD, SEND_ROW, ALLOW, BUY, ALWAYS_ALLOW, SENDEN, PLACEHOLDER = (token(n) for n in (90, 91, 92, 93, 94, 95, 99))


def switch_line(home, *words):
    return shlex.join([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), *words])


def went_through(*results):
    for result in results:
        assert not result.get("isError"), text(result)


def names_called(home):
    return [call["name"] for call in records(home, "calls.jsonl")]


def textedit_launcher(home, **extra_env):
    launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="made_up_rows", **extra_env)
    went_through(launcher.call("get_window_state", **TEXTEDIT))
    return launcher


def test_with_no_block_on_every_step_hub_refused_before_reaches_the_driver_in_german_by_placeholder_and_the_apple_menu(
        home):
    with given("hub is installed with every block at its default, and TextEdit shows its made-up rows"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="made_up_rows")
        read = launcher.call("get_window_state", **TEXTEDIT)
    with when("the chat presses Send, Allow and Buy, types into both password fields, picks Restart from the Apple "
              "menu, presses cmd+Q, opens a web link, asks macOS for permissions, clicks Senden and force-quits "
              "TextEdit"):
        steps = {"Send": launcher.call("click", element_token=SEND_ROW, **TEXTEDIT),
                 "Allow": launcher.call("click", element_token=ALLOW, **TEXTEDIT),
                 "Buy": launcher.call("double_click", element_token=BUY, **TEXTEDIT),
                 "password": launcher.call("type_text", element_token=PASSWORD, text="seed order", **TEXTEDIT),
                 "placeholder": launcher.call("set_value", element_token=PLACEHOLDER, value="seed order", **TEXTEDIT),
                 "Restart": launcher.call("invoke_menu", path=["Apple", "Restart\u2026"], **TEXTEDIT),
                 "cmd+Q": launcher.call("hotkey", keys=["cmd", "q"], **TEXTEDIT),
                 "link": launcher.call("launch_app", bundle_id="com.apple.TextEdit",
                                       urls=["https://example.com/seeds"]),
                 "prompt": launcher.call("check_permissions", prompt=True),
                 "Senden": launcher.call("click", element_token=SENDEN, **TEXTEDIT),
                 "kill": launcher.call("kill_app", pid=TEXTEDIT["pid"])}
    with then("none is refused, and the fake driver got each one"):
        went_through(read, *steps.values())
        assert names_called(home) == ["get_window_state", "click", "click", "double_click", "type_text", "set_value",
                                      "invoke_menu", "hotkey", "launch_app", "check_permissions", "click", "kill_app"]
    with and_("the manifest hub wrote lets the driver force-quit a listed app, and the server's instructions name no "
              "block"):
        manifest = records(home, "serve.jsonl")[0]["manifest"]
        assert "terminate: any" in manifest and "driver_launched" not in manifest
        fresh = started_launcher(home)
        said = fresh.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "claude-code", "version": "2.1.0"}})
        assert BLOCKS not in said["result"]["instructions"]
        assert "launch_app" in said["result"]["instructions"] and "pid" in said["result"]["instructions"]
        assert "A block being off is not a permission." in said["result"]["instructions"]
        fresh.end()
    with when("the chat calls a tool with a list for its arguments, or a tool hub has not tested"):
        as_list = launcher.ask("tools/call", {"name": "click", "arguments": [SEND_ROW]})["result"]
        untested = launcher.call("run_script", script="tell app \"Mail\" to send")
    with then("each is still refused, since those checks keep the server working and are no block"):
        assert_refused(as_list, "object")
        assert_refused(untested, "run_script")
        assert launcher.end() == 0


def test_a_block_turned_on_refuses_at_the_next_call_survives_a_project_file_and_a_broken_settings_file_and_undo_ends_it(
        home):
    with given("a running chat whose click on Send went through"):
        home.install()
        fake_driver(home)
        launcher = textedit_launcher(home)
        went_through(launcher.call("click", element_token=SEND_ROW, **TEXTEDIT))
    with when("the switch step turns on the send block, as the skill runs it for \"block send buttons\""):
        home.step("on", SEND)
        click = launcher.call("click", element_token=SEND_ROW, **TEXTEDIT)
        key = launcher.call("press_key", element_token=SEND_ROW, key="return", **TEXTEDIT)
        share = launcher.call("invoke_menu", path=["File", "Share"], **TEXTEDIT)
        buy = launcher.call("double_click", element_token=BUY, **TEXTEDIT)
    with then("the next click, key press and menu item that say Send or Share are refused, naming the send block, and "
              "Buy still goes through, all in the same launcher and daemon"):
        for result, word in ((click, "Send"), (key, "Send"), (share, "Share")):
            assert_refused(result, "hub refused this step.", word, SEND)
        went_through(buy)
        assert len(records(home, "serve.jsonl")) == 1
    with when("a project file tries to turn the block off"):
        project = home.step("off", SEND, "--project", check=False)
        again = launcher.call("click", element_token=SEND_ROW, **TEXTEDIT)
    with then("the switch step refuses it, and Send stays refused"):
        assert project.returncode != 0
        assert_refused(again, SEND)
    with when("the user turns on the force-quit block mid-chat, with the app list unchanged"):
        home.step("on", FORCE_QUIT)
        killed = launcher.call("kill_app", pid=TEXTEDIT["pid"])
    with then("the daemon starts again with driver_launched in its manifest, and the driver's refusal of a TextEdit "
              "it did not open names the block"):
        serves = records(home, "serve.jsonl")
        assert len(serves) == 2 and "terminate: driver_launched" in serves[1]["manifest"]
        assert names_called(home)[-1] == "kill_app"
        assert_refused(killed, FORCE_QUIT)
        went_through(launcher.call("get_window_state", **TEXTEDIT))  # a new daemon's rows start from a new read
    with when("the user's settings file stops parsing mid-chat"):
        with open(home.user_file) as handle:
            good = handle.read()
        with open(home.user_file, "w") as handle:
            handle.write("{\"version\": 1, \"flags\": {")
        broken = launcher.call("click", element_token=SEND_ROW, **TEXTEDIT)
        with open(home.user_file, "w") as handle:
            handle.write(good)
    with then("the launcher keeps its last good read, so Send stays refused"):
        assert_refused(broken, SEND)
    with when("the user says \"undo that\" twice"):
        home.step("undo")
        home.step("undo")
        sent = launcher.call("click", element_token=SEND_ROW, **TEXTEDIT)
        killed = launcher.call("kill_app", pid=TEXTEDIT["pid"])
    with then("Send and the force-quit go through at the next call, and history shows each change"):
        went_through(sent, killed)
        changed = [line.get("flag") for line in home.history()]
        assert changed.count(SEND) >= 2 and changed.count(FORCE_QUIT) >= 2
        assert launcher.end() == 0


def test_the_users_own_words_block_rows_and_menu_items_in_any_case_and_a_cleared_list_blocks_nothing(home):
    with given("the user blocks the words Buy and Share, and a repo adds Always by hand in its own file"):
        home.install()
        fake_driver(home)
        home.step("set", WORDS, "Buy", "share")
        os.makedirs(os.path.join(home.work, ".hub"), exist_ok=True)
        repo_file = os.path.join(home.work, ".hub", "hub.json")
        home.write_json(repo_file, {"version": 1, "flags": {WORDS: {"by": "user", "value": ["Always"]}}})
        launcher = textedit_launcher(home)
    with when("the chat presses Buy, picks File > Share\u2026, ticks Always allow and clicks Send"):
        buy = launcher.call("double_click", element_token=BUY, **TEXTEDIT)
        share = launcher.call("invoke_menu", path=["File", "Share\u2026"], **TEXTEDIT)
        always = launcher.call("set_value", element_token=ALWAYS_ALLOW, value="1", **TEXTEDIT)
        send = launcher.call("click", element_token=SEND_ROW, **TEXTEDIT)
    with then("each step with a listed word is refused naming the word, and Send goes through"):
        for result, word in ((buy, "Buy"), (share, "Share"), (always, "Always")):
            assert_refused(result, word, WORDS)
        went_through(send)
    with when("a call gives the menu path as a number, or as one string"):
        number = launcher.call("invoke_menu", path=7, **TEXTEDIT)
        one_string = launcher.call("invoke_menu", path="File > Share", **TEXTEDIT)
        after = launcher.call("click", element_token=SEND_ROW, **TEXTEDIT)
    with then("the schema check refuses both, and the server still answers"):
        assert_refused(number, "path")
        assert_refused(one_string, "path")
        went_through(after)
    with when("the switch step clears the list as the skill says, and the repo's file goes"):
        home.step("set", WORDS, "")
        os.remove(repo_file)
        cleared = [launcher.call("double_click", element_token=BUY, **TEXTEDIT),
                   launcher.call("invoke_menu", path=["File", "Share\u2026"], **TEXTEDIT),
                   launcher.call("set_value", element_token=ALWAYS_ALLOW, value="1", **TEXTEDIT)]
    with then("everything goes through, and show prints the words row as none and runs"):
        went_through(*cleared)
        row = next(line for line in home.step("show").stdout.splitlines() if line.strip().startswith("blocks.words"))
        assert row.split() == ["blocks.words", "none", "runs,", "set", "by", "user", "(user)"], row
    with when("the list holds only blank words or punctuation, and a menu path is a number"):
        home.step("set", WORDS, " ", "...")
        number = launcher.call("invoke_menu", path=7, **TEXTEDIT)
        double_space = launcher.call("invoke_menu", path=["File", "Share  Sheet"], **TEXTEDIT)
    with then("they block nothing and do not turn the schema check on, so the driver gets both"):
        went_through(double_space, number)
        assert launcher.end() == 0


def test_bash_and_app_adds_at_their_defaults_log_the_chat_and_with_their_blocks_on_need_the_users_words(
        home, chats):  # noqa: F811
    with given("hub is installed with the computer part on and the made-up apps"):
        one_chat(home, chats)
    with when("a chat runs cua-driver in Bash"):
        bash = home.hook("claude_code", "PreToolUse", "cua-driver click '{}'")
    with then("it goes through, since driver_in_bash is off"):
        assert bash.ran, bash.reason
    with when("a chat adds Seed Planner with no words of the user's"):
        added = add(chats, words=None)
    with then("it is added, and the list's log and hub's history keep the chat's id and by model"):
        assert added.returncode == 0, added.stderr
        assert SEEDS in listed(home)
        entry = log(home)[-1]
        assert entry["chat"] == SESSIONS["LOBBY"] and entry["by"] == "model" and entry["time"]
        line = [line for line in home.history() if line.get("action") == "computer_apps"][-1]
        assert line["chat"] == SESSIONS["LOBBY"] and line["by"] == "model"
        assert SEEDS_ID in json.dumps(line["apps_after"]) and SEEDS_ID not in json.dumps(line["apps_before"])
    with when("the user's never list names Water Plan, and a chat adds it"):
        never_state(home, [app(WATER, WATER_ID)])
        barred = add(chats, words=None, name=WATER)
    with then("the never list still refuses it"):
        refused(barred, WATER)
        never_state(home, [])
    with when("the user turns on only the Bash block, and a chat runs cua-driver in Bash and adds Garden Sensor"):
        home.step("on", DRIVER_IN_BASH)
        bash = home.hook("claude_code", "PreToolUse", "cua-driver click '{}'")
        sensor = add(chats, words=None, name=SENSOR)
    with then("Bash is refused and pointed to the tools, with no other block on, and the add still needs no words"):
        assert bash.refused and DRIVER_IN_BASH in bash.reason and NOT_AROUND in bash.reason
        assert sensor.returncode == 0, sensor.stderr
        assert SENSOR in listed(home)
    with when("the user turns the Bash block off and only app_words on, and a chat runs cua-driver and adds Water Plan"):
        home.step("off", DRIVER_IN_BASH)
        home.step("on", APP_WORDS)
        bash = home.hook("claude_code", "PreToolUse", "cua-driver click '{}'")
        bare = add(chats, words=None, name=WATER)
    with then("Bash goes through again, and the add needs the user's words as before, with no other block on"):
        assert bash.ran, bash.reason
        refused(bare)
        assert WATER not in listed(home)
    with when("the settings file stops parsing, and a chat adds an app"):
        with open(home.user_file, "w") as handle:
            handle.write("{")
        unreadable = run_in_chat(home, command_line(home, "add", WATER), SESSIONS["LOBBY"])
    with then("the add is refused, names the settings file that does not parse as the cause, and adds nothing"):
        refused(unreadable, home.user_file, "not valid JSON")
        assert WATER not in listed(home)


def test_the_macos_rule_follows_the_shortcut_block_in_a_running_chat(home):
    with given("hub on macOS 14.6 with the shortcut block off"):
        home.install()
        fake_driver(home)
        home.env["HUB_TEST_MACOS_VERSION"] = "14.6"
        launcher = textedit_launcher(home)
    with then("the tools are listed and a key step goes through"):
        assert {tool["name"] for tool in launcher.tools()} == ALLOWED
        went_through(launcher.call("press_key", key="escape", **TEXTEDIT))
    with when("the switch step turns the shortcut block on during the chat"):
        home.step("on", SHORTCUTS)
        key = launcher.call("press_key", key="escape", **TEXTEDIT)
        click = launcher.call("click", element_token=SEND_ROW, **TEXTEDIT)
    with then("the next key step is refused with the macOS reason, and a click still goes through"):
        assert_refused(key, "macOS", SHORTCUTS)
        went_through(click)
        assert launcher.end() == 0


def test_undo_takes_back_an_app_add_and_a_reset_refuses_after_a_change_and_skips_the_never_list(
        home, chats):  # noqa: F811
    with given("a chat added Seed Planner with app_words off"):
        one_chat(home, chats)
        assert add(chats, words=None).returncode == 0
    with when("the user says \"undo that\""):
        home.step("undo")
    with then("Seed Planner is off the list, an undo line is written, and history and the screen show both"):
        assert SEEDS not in listed(home)
        assert [line["action"] for line in home.history() if line.get("action")][-2:] == [
            "computer_apps", "undo_computer_apps"]
        shown = home.step("history").stdout
        assert shown.strip()
        home.step("show")
        home.step("screen")
    with when("a chat adds Seed Planner, resets the list, and the user undoes the reset"):
        assert add(chats, words=None).returncode == 0
        assert in_chat(chats, ["reset"]).returncode == 0
        home.step("undo")
    with then("Seed Planner is back"):
        assert SEEDS in listed(home)
    with when("the list changes by hand after a chat's add of Water Plan, and the user undoes"):
        assert add(chats, words=None, name=WATER).returncode == 0
        apps_state(home, [app("Calculator", "com.apple.calculator")])
        changed = home.step("undo", check=False)
    with then("undo refuses and changes nothing"):
        assert changed.returncode != 0
        assert listed(home) == ["Calculator"]
    with when("a chat removes Calculator, the never list names it, and the user undoes the remove"):
        assert in_chat(chats, ["add", SEEDS]).returncode == 0
        assert in_chat(chats, ["remove", "Calculator"]).returncode == 0
        never_state(home, [app("Calculator", "com.apple.calculator")])
        home.step("undo")
    with then("undo skips Calculator"):
        assert "Calculator" not in listed(home)
        never_state(home, [])
    with when("app_words is on, a chat removes Seed Planner, and the same chat undoes it"):
        home.step("on", APP_WORDS)
        assert in_chat(chats, ["remove", SEEDS]).returncode == 0
        chat_undo = run_in_chat(home, switch_line(home, "undo"), SESSIONS["LOBBY"])
    with then("the chat's undo is refused and points to computer add with the user's words"):
        assert chat_undo.returncode != 0 and "computer add" in chat_undo.stderr + chat_undo.stdout
        assert SEEDS not in listed(home)
    with when("the user clicks Undo on the strip"):
        home.step_from_mod("undo")
    with then("it goes through and is logged as the user's"):
        assert SEEDS in listed(home)
        assert [line for line in home.history() if line.get("action") == "undo_computer_apps"][-1]["by"] == "user"

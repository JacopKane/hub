"""Every step refusal of the computer tools starts off, and the user turns each one on as a block in plain words.

The switch step maps a sentence such as "block send buttons" to computer_control.blocks.send_buttons. The launcher
reads the blocks at each call, so a block turned on or off reaches a running chat at its next call. The user's own
words, such as Delete, block rows and menu items that say them, and an empty list blocks nothing. The Bash refusal
of cua-driver and the user's words for unblocking an app are blocks too, and every change to the block list goes
into hub's history, so undo takes it back.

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
from test_computer_apps import (BLOCKED_FILE, BLOCKED_LINE, BLOCKS_ACTION, SAFE_ROW, SEEDS, SEEDS_ID, SEEDS_PID,
                                SENSOR, TERMINAL_PID, UNDO_BLOCKS_ACTION, WATER, WATER_ID, WATER_PID, app, apps_folder,
                                block, blocked_names, blocks_log, command_line, in_chat, last_manifest,
                                manifest_entries, one_chat, refused, run_in_chat, serves, unblock, user_blocks, window)
from test_computer_control import (ALLOWED, NOT_AROUND, PART, TEXTEDIT, apps_state, assert_nothing_left,
                                   assert_refused, fake_driver, made_up_app, never_state, records,
                                   ship_terminal_rows, started_launcher, text)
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


def test_bash_and_app_blocks_at_their_defaults_log_the_chat_and_with_their_blocks_on_an_unblock_needs_the_users_words(
        home, chats):  # noqa: F811
    with given("hub is installed with the computer part on and the made-up apps"):
        one_chat(home, chats)
    with when("a chat runs cua-driver in Bash"):
        bash = home.hook("claude_code", "PreToolUse", "cua-driver click '{}'")
    with then("it goes through, since driver_in_bash is off"):
        assert bash.ran, bash.reason
    with when("a chat blocks Seed Planner, which needs no words of the user's"):
        blocked = block(chats, SEEDS)
    with then("it is blocked, and the file's log and hub's history keep the chat's id and by model"):
        assert blocked.returncode == 0, blocked.stderr
        assert blocked_names(home) == [SEEDS]
        entry = blocks_log(home)[-1]
        assert entry["chat"] == SESSIONS["LOBBY"] and entry["by"] == "model" and entry["time"]
        line = [line for line in home.history() if line.get("action") == BLOCKS_ACTION][-1]
        assert line["chat"] == SESSIONS["LOBBY"] and line["by"] == "model"
        assert SEEDS_ID in json.dumps(line["blocked_after"]) and SEEDS_ID not in json.dumps(line["blocked_before"])
    with when("the user's never list names Water Plan, and a chat unblocks it"):
        never_state(home, [app(WATER, WATER_ID)])
        barred = unblock(chats, WATER)
    with then("it is refused with the never list named, and nothing changes"):
        refused(barred, WATER, "computer-never.json")
        assert blocked_names(home) == [SEEDS]
        never_state(home, [])
    with when("the user turns on only the Bash block, and a chat runs cua-driver in Bash and blocks and unblocks "
              "Garden Sensor"):
        home.step("on", DRIVER_IN_BASH)
        bash = home.hook("claude_code", "PreToolUse", "cua-driver click '{}'")
        sensor_on, sensor_off = block(chats, SENSOR), unblock(chats, SENSOR)
    with then("Bash is refused and pointed to the tools, with no other block on, and the unblock needs no words"):
        assert bash.refused and DRIVER_IN_BASH in bash.reason and NOT_AROUND in bash.reason
        assert sensor_on.returncode == 0 and sensor_off.returncode == 0, (sensor_on, sensor_off)
        assert blocked_names(home) == [SEEDS]
    with when("the user turns the Bash block off and only app_words on, and a chat runs cua-driver, blocks Water Plan "
              "and unblocks it with no words"):
        home.step("off", DRIVER_IN_BASH)
        home.step("on", APP_WORDS)
        bash = home.hook("claude_code", "PreToolUse", "cua-driver click '{}'")
        water = block(chats, WATER)
        bare = unblock(chats, WATER)
    with then("Bash goes through again, the block needs no words, and the unblock needs the user's words, with no "
              "other block on"):
        assert bash.ran, bash.reason
        assert water.returncode == 0, water.stderr
        refused(bare)
        assert blocked_names(home) == [SEEDS, WATER]
    with when("the settings file stops parsing, and a chat unblocks an app"):
        with open(home.user_file, "w") as handle:
            handle.write("{")
        unreadable = run_in_chat(home, command_line(home, "unblock", WATER), SESSIONS["LOBBY"])
    with then("the unblock is refused, names the settings file that does not parse as the cause, and changes nothing"):
        refused(unreadable, home.user_file, "not valid JSON")
        assert blocked_names(home) == [SEEDS, WATER]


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


def test_undo_takes_back_a_block_and_a_reset_refuses_after_a_hand_edit_and_a_chats_undo_that_gives_an_app_back(
        home, chats):  # noqa: F811
    with given("a chat blocked Seed Planner with app_words off"):
        one_chat(home, chats)
        assert block(chats, SEEDS).returncode == 0
    with when("the user says \"undo that\""):
        home.step("undo")
    with then("Seed Planner is not blocked, an undo line is written, and history and the screen show both"):
        assert blocked_names(home) == []
        assert [line["action"] for line in home.history() if line.get("action")][-2:] == [
            BLOCKS_ACTION, UNDO_BLOCKS_ACTION]
        shown = home.step("history").stdout
        assert "Seed Planner" in shown, shown
        home.step("show")
        home.step("screen")
    with when("a chat blocks Seed Planner, resets the block list, and the user undoes the reset"):
        assert block(chats, SEEDS).returncode == 0
        assert in_chat(chats, ["reset"]).returncode == 0
        assert blocked_names(home) == []
        home.step("undo")
    with then("Seed Planner is blocked again"):
        assert blocked_names(home) == [SEEDS]
    with when("a chat blocks Water Plan, the file is edited by hand, and the user undoes"):
        assert block(chats, WATER).returncode == 0
        edited = dict(user_blocks(home), blocked=[app(SEEDS, SEEDS_ID)])
        home.write_json(os.path.join(home.state, BLOCKED_FILE), edited)
        changed = home.step("undo", check=False)
    with then("undo refuses, names the fingerprint and changes nothing"):
        assert changed.returncode != 0 and "fingerprint" in changed.stdout + changed.stderr, changed
        assert user_blocks(home) == edited
    with when("the user resets the broken file, and then undoes the reset"):
        assert home.step("computer", "reset").returncode == 0
        undone = home.step("undo", check=False)
    with then("the reset goes through, and its undo refuses, since nothing could be read before it"):
        assert blocked_names(home) == [] and blocks_log(home)[-1]["change"] == "reset"
        assert undone.returncode != 0 and blocked_names(home) == [], undone
    with when("app_words is on, a chat blocks Seed Planner, and the same chat undoes it"):
        home.step("on", APP_WORDS)
        assert block(chats, SEEDS).returncode == 0
        chat_undo = run_in_chat(home, switch_line(home, "undo"), SESSIONS["LOBBY"])
    with then("the chat's undo is refused and points to computer unblock with the user's words"):
        said = chat_undo.stderr + chat_undo.stdout
        assert chat_undo.returncode != 0 and "computer unblock 'Seed Planner'" in said and "--words" in said, said
        assert blocked_names(home) == [SEEDS]
    with when("the user clicks Undo on the strip"):
        home.step_from_mod("undo")
    with then("it goes through and is logged as the user's"):
        assert blocked_names(home) == []
        assert [line for line in home.history() if line.get("action") == UNDO_BLOCKS_ACTION][-1]["by"] == "user"


def binary_of(folder, name):
    """The real path of a made-up app's executable, as the OS would attest it for its process."""
    return os.path.realpath(os.path.join(folder, name + ".app", "Contents", "MacOS", name))


def entries_with(manifest, key, value):
    return [entry for entry in manifest_entries(manifest) if entry.get(key) == value]


def test_the_start_text_says_every_app_works_but_the_blocked_ones_and_a_block_mid_chat_reaches_the_next_call(home):
    skill = os.path.join(home.root, ".claude", "skills", f"hub-{PART}", "SKILL.md")
    with given("a hub that ships Terminal and VS Code rows is installed with cua-driver, and a folder of apps with "
               "Terminal"):
        home.install()
        ship_terminal_rows(home)
        fake_driver(home)
        apps_folder(home)
    with when("a chat starts the part's server"):
        launcher = started_launcher(home)
        said = launcher.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                           "clientInfo": {"name": "claude-code", "version": "2.1.0"}})
        words = said["result"]["instructions"]
    with then("the start text says every app in the app folders works but the blocked ones, names Terminal as "
              "blocked, says a block or unblock reaches the tools at their next call, and puts hub's tools before "
              "the computer-use tool, whose approval card needs a click at the Mac"):
        assert "app folders" in words and "blocked" in words, words
        assert "Terminal" in words, words
        assert "computer block" in words and "computer unblock" in words and "next call" in words, words
        assert "computer-use" in words and "approval" in words, words
    with when("the chat launches Seed Planner, and the user blocks it mid-chat"):
        went_through(launcher.call("launch_app", name=SEEDS))
        assert home.step("computer", "block", SEEDS).returncode == 0
        again = launcher.call("launch_app", name=SEEDS)
    with then("the next launch is refused with the block list named, in the same launcher"):
        assert_refused(again, *BLOCKED_LINE)
        assert launcher.process.poll() is None
    with when("the user turns on the force-quit block mid-chat"):
        before = serves(home)
        home.step("on", FORCE_QUIT)
        went_through(launcher.call("get_window_state", **TEXTEDIT))
    with then("a new daemon starts with driver_launched in its manifest"):
        assert serves(home) == before + 1 and "terminate: driver_launched" in last_manifest(home)
        assert launcher.end() == 0
        assert_nothing_left(home)
    with and_("the skill asks no \"Add <App name>\" question, and says a token holds only for the read it came "
              "from, so the chat reads the window again after the app shows another chat, page or window"):
        with open(skill) as handle:
            guide = handle.read()
        assert "Add <App name>" not in guide and '"Add ' not in guide
        assert "read it came from" in guide, guide
        assert "reads the window again" in guide or "read the window again" in guide, guide


def test_keys_and_a_click_by_position_in_the_foreground_reach_the_driver_with_only_the_default_blocks(home):
    with given("hub is installed with only the default blocks, and a chat that read TextEdit with a picture, which a "
               "click by position needs"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home)
        went_through(launcher.call("get_window_state", include_screenshot=True, **TEXTEDIT))
    with when("the chat sends press_key and hotkey in the foreground, and a click by position in the foreground, "
              "to TextEdit's pid"):
        steps = [launcher.call("press_key", key="return", delivery_mode="foreground", **TEXTEDIT),
                 launcher.call("hotkey", keys=["cmd", "s"], delivery_mode="foreground", **TEXTEDIT),
                 launcher.call("click", x=120, y=200, delivery_mode="foreground", **TEXTEDIT)]
    with then("hub passes each one to the driver, which is the gap: a terminal window on top would get them"):
        went_through(*steps)
        sent = records(home, "calls.jsonl")[-3:]
        assert [call["name"] for call in sent] == ["press_key", "hotkey", "click"]
        assert all(call["arguments"].get("delivery_mode") == "foreground" for call in sent), sent
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_chat_ends_the_app_it_opened_by_its_executable_and_after_a_new_daemon_quits_it_by_its_menu(home):
    with given("a hub that ships Terminal and VS Code rows is installed with cua-driver, a folder of apps, and Rain "
               "Gauge, whose Info.plist names no executable"):
        home.install()
        ship_terminal_rows(home)
        fake_driver(home)
        folder = apps_folder(home)
        made_up_app(home, folder, "Rain Gauge", "com.example.raingauge", pid=61210, executable=None)
        seeds_binary = binary_of(folder, SEEDS)
        launcher = started_launcher(home)
    with when("the chat opens Seed Planner, reads its window and ends it with kill_app"):
        opened = launcher.call("launch_app", name=SEEDS)
        read = launcher.call("get_window_state", **window(SEEDS_PID))
        killed = launcher.call("kill_app", pid=SEEDS_PID)
    with then("all three go through, and the manifest lists Seed Planner by bundle id and by its executable"):
        went_through(opened, read, killed)
        assert entries_with(last_manifest(home), "bundle_id", SEEDS_ID), last_manifest(home)
        assert entries_with(last_manifest(home), "executable", seeds_binary), last_manifest(home)
    with when("the chat ends Terminal's pid, and opens, reads and ends Rain Gauge"):
        terminal = launcher.call("kill_app", pid=TERMINAL_PID)
        rain = [launcher.call("launch_app", name="Rain Gauge"), launcher.call("get_window_state", **window(61210))]
        rain_killed = launcher.call("kill_app", pid=61210)
    with then("Terminal is refused, and Rain Gauge works but cannot be ended, since it has only a bundle entry"):
        assert_refused(terminal)
        went_through(*rain)
        assert_refused(rain_killed, "process pid 61210 is outside the capability manifest")
        rows = entries_with(last_manifest(home), "bundle_id", "com.example.raingauge")
        assert rows and not any(row.get("executable") for row in rows), rows

    with when("the user turns on the force-quit block, and the chat opens Seed Planner under the session garden"):
        home.step("on", FORCE_QUIT)
        went_through(launcher.call("launch_app", name=SEEDS, session="garden"))
        other_session = launcher.call("kill_app", pid=SEEDS_PID, session="porch")
        users_app = launcher.call("kill_app", pid=WATER_PID, session="garden")
        second = started_launcher(home)
        second_chat = second.call("kill_app", pid=SEEDS_PID)
    with then("a kill under another session, from a second chat, or of an app the user opened is refused with the "
              "force-quit block named"):
        for result in (other_session, users_app, second_chat):
            assert_refused(result, FORCE_QUIT)
        assert second.end() == 0
    with when("the chat ends Seed Planner under garden, and opens and ends it again with no session"):
        same_session = launcher.call("kill_app", pid=SEEDS_PID, session="garden")
        went_through(launcher.call("launch_app", name=SEEDS))
        implicit = launcher.call("kill_app", pid=SEEDS_PID)
    with then("both go through, the second under the connection's own session"):
        went_through(same_session, implicit)

    with when("the chat opens Seed Planner, and the daemon starts again because an app was copied into the folder"):
        went_through(launcher.call("launch_app", name=SEEDS))
        before = serves(home)
        made_up_app(home, folder, "Moon Garden", "com.example.moongarden", pid=61206)
        went_through(launcher.call("get_window_state", **window(SEEDS_PID)))
        stale = launcher.call("kill_app", pid=SEEDS_PID)
    with then("the kill is refused with a line that points to the app's Quit menu item, and invoke_menu Quit closes "
              "it"):
        assert serves(home) == before + 1
        assert_refused(stale, "Quit", "invoke_menu")
        went_through(launcher.call("invoke_menu", path=[SEEDS, f"Quit {SEEDS}"], **window(SEEDS_PID)))
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_wrapper_into_terminal_gets_no_path_entry_and_the_manifest_holds_each_identity_once(home):
    with given("a hub that ships Terminal and VS Code rows, a folder of apps with Porch Shell, whose binary links into "
               "Terminal's, Hose Timer, whose binary is outside its .app, Frost Check on the user's never list with a "
               "binary that links to Water Plan's, a second copy of Seed Planner in another folder, and the old "
               "list's Calculator and TextEdit"):
        home.install()
        ship_terminal_rows(home)
        fake_driver(home)
        folder = apps_folder(home)
        terminal_binary, water_binary = binary_of(folder, "Terminal"), binary_of(folder, WATER)
        made_up_app(home, folder, "Porch Shell", "com.example.porchshell", pid=61211, link_to=terminal_binary)
        outside = os.path.join(home.root, "tools", "hose-timer")
        os.makedirs(os.path.dirname(outside), exist_ok=True)
        with open(outside, "w") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(outside, 0o755)
        made_up_app(home, folder, "Hose Timer", "com.example.hosetimer", link_to=outside)
        made_up_app(home, folder, "Frost Check", "com.example.frostcheck", link_to=water_binary)
        never_state(home, [app("Frost Check", "com.example.frostcheck")])
        elsewhere = os.path.join(home.root, "Elsewhere")
        made_up_app(home, elsewhere, SEEDS, SEEDS_ID)
        apps_state(home, [app("Calculator", "com.apple.calculator"), app("TextEdit", "com.apple.TextEdit")])
        launcher = started_launcher(home)
    with when("a chat launches Porch Shell, and reads, clicks and presses a key on Terminal's pid"):
        porch = launcher.call("launch_app", bundle_id="com.example.porchshell")
        read = launcher.call("get_window_state", **window(TERMINAL_PID))
        click = launcher.call("click", element_token=SAFE_ROW, **window(TERMINAL_PID))
        key = launcher.call("press_key", key="return", **window(TERMINAL_PID))
    with then("Porch Shell opens, its manifest entry is by bundle id only, and Terminal's pid stays refused"):
        went_through(porch)
        manifest = last_manifest(home)
        assert entries_with(manifest, "bundle_id", "com.example.porchshell"), manifest
        assert not entries_with(manifest, "executable", terminal_binary), manifest
        assert_refused(read, "outside the capability manifest")
        assert_refused(click)
        assert_refused(key)
    with and_("Hose Timer has no path entry, and Frost Check's link took Water Plan's path entry away"):
        assert entries_with(manifest, "bundle_id", "com.example.hosetimer"), manifest
        assert not entries_with(manifest, "executable", os.path.realpath(outside)), manifest
        assert not entries_with(manifest, "bundle_id", "com.example.frostcheck"), manifest
        assert entries_with(manifest, "bundle_id", WATER_ID), manifest
        assert not entries_with(manifest, "executable", water_binary), manifest
    with and_("each bundle id and each executable path is in the manifest once, both Seed Planner copies too, so "
              "the daemon started"):
        bundles = [entry["bundle_id"] for entry in manifest_entries(manifest) if entry.get("bundle_id")]
        paths = [entry["executable"] for entry in manifest_entries(manifest) if entry.get("executable")]
        assert len(bundles) == len(set(bundles)) and len(paths) == len(set(paths)), manifest
        assert bundles.count(SEEDS_ID) == 1 and "com.apple.calculator" in bundles and "com.apple.TextEdit" in bundles
        assert {binary_of(folder, SEEDS), binary_of(elsewhere, SEEDS)} <= set(paths), manifest
        assert launcher.end() == 0
        assert_nothing_left(home)

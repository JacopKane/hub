"""A chat attaches a file through the open-file window of an app it works in.

macOS runs an app's open-file window in a process of its own, one per app,
and holds the app responsible for it. hub's manifest lists that program by its
path, so the bounded daemon reaches the file window of every app. hub lets a
call through to a file window only when the chat launched its app or read one
of the app's windows under the current daemon, and drops the file windows of
other apps from window lists. The step blocks still check every row in it.

The fake driver and the helpers are those of tests/test_computer_control.py.
No real read of a file window is kept, so tests/fixtures/computer_control/
open_panel.json is made up: an Open window with a file list, a Send, a Cancel
and an Open button, and the Go to the folder sheet with its path field.
"""
import json
import os
import re

from steps import and_, given, then, when
from test_computer_control import (BLOCKS, STEP_BLOCKS, assert_nothing_left, assert_refused, fake_driver,
                                   made_up_app, records, started_launcher, text)

STAR_PILOT = {"pid": 70001, "window_id": 70002}
STAR_PILOT_PANEL = {"pid": 70501, "window_id": 71001}
MOON_ROVER = {"pid": 72001, "window_id": 72002}
MOON_ROVER_PANEL = {"pid": 72501, "window_id": 73001}
# The rows of open_panel.json, snapshot s0000000e.
FILE_LIST, SEND, OPEN, PATH_FIELD = "s0000000e:1", "s0000000e:3", "s0000000e:5", "s0000000e:7"
CV = "/Users/sam/Documents/cv.pdf"
OTHER_APP = "belongs to another app"


def table(home):
    with open(home.env["FAKE_CUA_APPS"]) as handle:
        return json.load(handle)


def running_app(home, name, bundle_id, window):
    """A made-up app in the test app folder, running with one window."""
    made_up_app(home, home.env["HUB_TEST_APP_FOLDERS"], name, bundle_id, pid=window["pid"])
    rows = table(home)
    rows[str(window["pid"])].update(name=name, windows=[{"window_id": window["window_id"], "title": name}])
    home.write_json(home.env["FAKE_CUA_APPS"], rows)


def open_file_window(home, host, panel):
    """The file window host opened: a process that runs the panel program, with host responsible for it."""
    program = home.env["HUB_TEST_PANEL_SERVICE"]
    os.makedirs(os.path.dirname(program), exist_ok=True)
    with open(program, "w") as handle:
        handle.write("#!/bin/sh\nexit 0\n")
    rows = table(home)
    rows[str(panel["pid"])] = {"bundle_id": "com.apple.appkit.xpc.openAndSavePanelService",
                               "executable": os.path.realpath(program), "responsible": host["pid"],
                               "name": "Open and Save Panel Service", "read": "open_panel",
                               "windows": [{"window_id": panel["window_id"], "title": "Open"}]}
    home.write_json(home.env["FAKE_CUA_APPS"], rows)


def panel_entries(manifest, program):
    """The manifest's app entries that name the panel program, each as its lines."""
    entries = re.split(r"^    - ", app_section(manifest), flags=re.MULTILINE)[1:]
    return [[line.strip() for line in entry.strip().splitlines()] for entry in entries
            if json.dumps(os.path.realpath(program)) in entry]


def app_section(manifest):
    return manifest.split("\n  apps:\n", 1)[1].split("\n  desktop:", 1)[0]


def calls_to(home, pid):
    return [call for call in records(home, "calls.jsonl")
            if pid in (call["arguments"].get("pid"), (call["arguments"].get("target") or {}).get("pid"))]


def assert_went_through(result):
    assert not result.get("isError"), text(result)


def test_a_chat_attaches_a_file_through_the_file_window_of_the_app_it_works_in(home):
    with given("hub is installed with cua-driver and every step block on, Star Pilot runs, and its file window is "
               "open"):
        home.switch_on(*STEP_BLOCKS)
        home.install()
        fake_driver(home)
        running_app(home, "Star Pilot", "com.example.starpilot", STAR_PILOT)
        open_file_window(home, STAR_PILOT, STAR_PILOT_PANEL)
        launcher = started_launcher(home)
    with when("the chat launches Star Pilot and lists its windows by its pid"):
        launched = launcher.call("launch_app", bundle_id="com.example.starpilot")
        listed = launcher.call("list_windows", pid=STAR_PILOT["pid"])
    with then("the list shows the file window, with the pid of the process it runs in"):
        assert_went_through(launched)
        assert {"pid": STAR_PILOT_PANEL["pid"], "window_id": STAR_PILOT_PANEL["window_id"]}.items() <= next(
            row for row in listed["structuredContent"]["windows"] if row["title"] == "Open").items()
        assert str(STAR_PILOT_PANEL["window_id"]) in text(listed)
    with and_("the manifest names the panel program by its path once, which it only reaches and never opens or "
              "ends, and nothing else in the manifest changed"):
        manifest = records(home, "serve.jsonl")[-1]["manifest"]
        program = home.env["HUB_TEST_PANEL_SERVICE"]
        assert panel_entries(manifest, program) == [[f"executable: {json.dumps(os.path.realpath(program))}",
                                                     "launch: false", "windows: all", "terminate: deny"]]
        assert len(re.findall(r"^    - ", app_section(manifest), re.MULTILINE)) == 7  # three apps by bundle id and by path, and the panel
        assert manifest.count("bundle_id:") == 3 and "display: false" in manifest
    with when("the chat reads the file window, types / on the file list, types the full path of the CV into the Go to "
              "the folder field, presses Return and then Open"):
        read = launcher.call("get_window_state", **STAR_PILOT_PANEL)
        slash = launcher.call("press_key", key="/", element_token=FILE_LIST)
        typed = launcher.call("type_text", element_token=PATH_FIELD, text=CV)
        returned = launcher.call("press_key", key="return", element_token=PATH_FIELD)
        opened = launcher.call("click", element_token=OPEN)
    with then("every step goes through to the file window's own process"):
        for result in (read, slash, typed, returned, opened):
            assert_went_through(result)
        assert "AXButton \"Open\"" in text(read)
        steps = calls_to(home, STAR_PILOT_PANEL["pid"])
        assert [call["name"] for call in steps] == ["get_window_state", "press_key", "type_text", "press_key",
                                                    "click"]
        assert steps[2]["arguments"]["text"] == CV and steps[4]["arguments"]["element_token"] == OPEN
    with when("an app is added to an app folder, so the daemon starts again, and the chat goes back to the file "
              "window"):
        made_up_app(home, home.env["HUB_TEST_APP_FOLDERS"], "Moon Rover", "com.example.moonrover")
        again = launcher.call("get_window_state", **STAR_PILOT_PANEL)
    with then("it is refused until the chat reads one of Star Pilot's windows under the new daemon"):
        assert len(records(home, "serve.jsonl")) == 2
        assert_refused(again, OTHER_APP)
        assert_went_through(launcher.call("get_window_state", **STAR_PILOT))
        assert_went_through(launcher.call("get_window_state", **STAR_PILOT_PANEL))
    with when("the chat ends"):
        code = launcher.end()
    with then("nothing is left behind"):
        assert code == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_the_file_window_of_another_app_is_refused_and_left_out_of_lists(home):
    with given("hub is installed with cua-driver, the chat works in Star Pilot, and Moon Rover, which the chat never "
               "touched, has its file window open too"):
        home.install()
        fake_driver(home)
        running_app(home, "Star Pilot", "com.example.starpilot", STAR_PILOT)
        running_app(home, "Moon Rover", "com.example.moonrover", MOON_ROVER)
        open_file_window(home, STAR_PILOT, STAR_PILOT_PANEL)
        open_file_window(home, MOON_ROVER, MOON_ROVER_PANEL)
        launcher = started_launcher(home)
        assert_went_through(launcher.call("launch_app", bundle_id="com.example.starpilot"))
    with when("the chat reads, lists, clicks and types into Moon Rover's file window, by its pid, by a target, as a "
              "pid written as text, and by a row of a read hub never let through"):
        target = {"kind": "window", **MOON_ROVER_PANEL}
        tries = {
            "read": launcher.call("get_window_state", **MOON_ROVER_PANEL),
            "list": launcher.call("list_windows", pid=MOON_ROVER_PANEL["pid"]),
            "click": launcher.call("click", element_token=OPEN, **MOON_ROVER_PANEL),
            "typed by target": launcher.call("type_text", target=target, text=CV),
            "pid as text": launcher.call("get_window_state", pid=str(MOON_ROVER_PANEL["pid"]),
                                         window_id=MOON_ROVER_PANEL["window_id"]),
        }
    with then("hub refuses each one before it reaches the driver, and tells the chat not to try another way"):
        for name, result in tries.items():
            assert_refused(result, OTHER_APP), name
        assert calls_to(home, MOON_ROVER_PANEL["pid"]) == []
        assert calls_to(home, str(MOON_ROVER_PANEL["pid"])) == []
    with when("the chat lists the windows of every file window by the panel's name"):
        listed = launcher.call("list_windows", app="Open and Save")
    with then("the list keeps Star Pilot's file window and leaves out Moon Rover's, in its rows and in its text"):
        rows = listed["structuredContent"]["windows"]
        assert [row["pid"] for row in rows] == [STAR_PILOT_PANEL["pid"]]
        assert str(STAR_PILOT_PANEL["window_id"]) in text(listed)
        assert str(MOON_ROVER_PANEL["window_id"]) not in text(listed)
        assert str(MOON_ROVER_PANEL["pid"]) not in json.dumps(listed)
    with when("the chat starts working in Moon Rover and reads its window"):
        assert_went_through(launcher.call("get_window_state", **MOON_ROVER))
        read = launcher.call("get_window_state", **MOON_ROVER_PANEL)
    with then("Moon Rover's file window is the file window of an app the chat works in, so it goes through"):
        assert_went_through(read)
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_the_blocks_still_apply_inside_the_file_window(home):
    with given("hub is installed with cua-driver and the send button block on, and the chat reads Star Pilot's file "
               "window"):
        home.switch_on(BLOCKS + "send_buttons")
        home.install()
        fake_driver(home)
        running_app(home, "Star Pilot", "com.example.starpilot", STAR_PILOT)
        open_file_window(home, STAR_PILOT, STAR_PILOT_PANEL)
        launcher = started_launcher(home)
        assert_went_through(launcher.call("launch_app", bundle_id="com.example.starpilot"))
        assert_went_through(launcher.call("get_window_state", **STAR_PILOT_PANEL))
    with when("the chat presses Send in the file window, then Open"):
        sent = launcher.call("click", element_token=SEND)
        opened = launcher.call("click", element_token=OPEN)
    with then("Send is refused by its block before it reaches the driver, and Open goes through"):
        assert_refused(sent, "send_buttons")
        assert_went_through(opened)
        clicks = [call["arguments"]["element_token"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])
                  if call["name"] == "click"]
        assert clicks == [OPEN]
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_pid_written_with_a_plus_sign_or_spaces_still_names_another_apps_file_window(home):
    with given("hub is installed with cua-driver and no step block on, the chat works in Star Pilot, and Moon Rover, "
               "which the chat never touched, has its file window open"):
        home.install()
        fake_driver(home)
        running_app(home, "Star Pilot", "com.example.starpilot", STAR_PILOT)
        running_app(home, "Moon Rover", "com.example.moonrover", MOON_ROVER)
        open_file_window(home, MOON_ROVER, MOON_ROVER_PANEL)
        launcher = started_launcher(home)
        assert_went_through(launcher.call("launch_app", bundle_id="com.example.starpilot"))
    with when("the chat names Moon Rover's file window by a pid written as +pid, and as +pid between spaces, both "
              "of which the driver reads as that pid"):
        plus = "+" + str(MOON_ROVER_PANEL["pid"])
        tries = {
            "plus": launcher.call("get_window_state", pid=plus, window_id=MOON_ROVER_PANEL["window_id"]),
            "spaces": launcher.call("click", pid=f" {plus} ", window_id=MOON_ROVER_PANEL["window_id"],
                                    element_token=OPEN),
        }
    with then("hub refuses each one as the file window of another app, before it reaches the driver"):
        for name, result in tries.items():
            assert_refused(result, OTHER_APP), name
        assert calls_to(home, plus) == [] and calls_to(home, f" {plus} ") == []
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_session_call_that_names_a_pid_does_not_count_as_working_in_that_app(home):
    with given("hub is installed with cua-driver and no step block on, and Moon Rover, which the chat never "
               "launched or read, has its file window open"):
        home.install()
        fake_driver(home)
        running_app(home, "Moon Rover", "com.example.moonrover", MOON_ROVER)
        open_file_window(home, MOON_ROVER, MOON_ROVER_PANEL)
        launcher = started_launcher(home)
    with when("the chat starts, reads and ends a session with Moon Rover's pid as an extra field, which those calls "
              "do not take"):
        sessions = [launcher.call(name, pid=MOON_ROVER["pid"]) for name in ("start_session", "get_session",
                                                                           "end_session")]
        read = launcher.call("get_window_state", **MOON_ROVER_PANEL)
    with then("the driver answers the session calls, but Moon Rover's file window is still refused as another "
              "app's"):
        for result in sessions:
            assert_went_through(result)
        assert_refused(read, OTHER_APP)
        assert calls_to(home, MOON_ROVER_PANEL["pid"]) == []
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_the_file_window_program_stays_out_of_the_manifest_when_hub_cannot_tell_which_app_owns_it(home):
    with given("hub is installed with cua-driver, Star Pilot runs with its file window open, and hub cannot look up "
               "which app a process belongs to"):
        home.install()
        fake_driver(home)
        running_app(home, "Star Pilot", "com.example.starpilot", STAR_PILOT)
        open_file_window(home, STAR_PILOT, STAR_PILOT_PANEL)
        launcher = started_launcher(home, HUB_TEST_PROCESSES=os.path.join(home.root, "no-process-table.json"))
    with when("the chat launches Star Pilot and reads its file window"):
        assert_went_through(launcher.call("launch_app", bundle_id="com.example.starpilot"))
        read = launcher.call("get_window_state", **STAR_PILOT_PANEL)
    with then("the manifest leaves the file window program out, so the daemon refuses the file window of every "
              "app, and the rest of the manifest is as before"):
        manifest = records(home, "serve.jsonl")[-1]["manifest"]
        assert panel_entries(manifest, home.env["HUB_TEST_PANEL_SERVICE"]) == []
        assert len(re.findall(r"^    - ", app_section(manifest), re.MULTILINE)) == 6
        assert read.get("isError") is True and "outside the capability manifest" in text(read), text(read)
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_call_that_names_two_apps_counts_as_working_in_neither(home):
    with given("hub is installed with cua-driver and no step block on, the chat works in Star Pilot, and Moon Rover, "
               "which the chat never launched or read, has its file window open"):
        home.install()
        fake_driver(home)
        running_app(home, "Star Pilot", "com.example.starpilot", STAR_PILOT)
        running_app(home, "Moon Rover", "com.example.moonrover", MOON_ROVER)
        open_file_window(home, MOON_ROVER, MOON_ROVER_PANEL)
        launcher = started_launcher(home)
        assert_went_through(launcher.call("launch_app", bundle_id="com.example.starpilot"))
    with when("the chat types with Star Pilot's pid at the top level and a target with Moon Rover's pid and window, "
              "which the driver answers by the top-level pid alone"):
        typed = launcher.call("type_text", pid=STAR_PILOT["pid"], target={"kind": "window", **MOON_ROVER}, text="hi")
        read = launcher.call("get_window_state", **MOON_ROVER_PANEL)
    with then("the driver answers the call, but Moon Rover's file window is still refused as another app's"):
        assert_went_through(typed)
        assert_refused(read, OTHER_APP)
        assert calls_to(home, MOON_ROVER_PANEL["pid"]) == []
    with when("the chat types with Moon Rover's pid both at the top level and in its target"):
        assert_went_through(launcher.call("type_text", pid=MOON_ROVER["pid"], target={"kind": "window", **MOON_ROVER},
                                          text="hi"))
        read = launcher.call("get_window_state", **MOON_ROVER_PANEL)
    with then("the call names one app, so the chat works in Moon Rover and its file window goes through"):
        assert_went_through(read)
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)

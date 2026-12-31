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

from conftest import PLUGIN
from steps import and_, given, then, when
from test_computer_control import (BLOCKS, STEP_BLOCKS, assert_nothing_left, assert_refused, fake_driver,
                                   made_up_app, records, started_launcher, text)

STAR_PILOT = {"pid": 70001, "window_id": 70002}
STAR_PILOT_PANEL = {"pid": 70501, "window_id": 71001}
MOON_ROVER = {"pid": 72001, "window_id": 72002}
MOON_ROVER_PANEL = {"pid": 72501, "window_id": 73001}
# The rows of open_panel.json, snapshot s0000000e.
FILE_LIST, SEND, OPEN, PATH_FIELD = "s0000000e:1", "s0000000e:3", "s0000000e:5", "s0000000e:7"
DOCUMENTS, CANCEL, GO, NEW_FOLDER, SEARCH = "s0000000e:2", "s0000000e:4", "s0000000e:8", "s0000000e:9", "s0000000e:10"
MOVE_TO_TRASH, ODD_OPEN, OPEN_IN_NEW_WINDOW = "s0000000e:11", "s0000000e:12", "s0000000e:13"
# The rows of save_panel.json, snapshot s0000000f: a Save window with a Replace sheet.
SAVE_PANEL = {"pid": 70601, "window_id": 71101}
SAVE_AS, SAVE_NEW_FOLDER, SAVE_CANCEL, SAVE = "s0000000f:1", "s0000000f:2", "s0000000f:3", "s0000000f:4"
SAVE_GO_TO, REPLACE, SAVE_OPEN = "s0000000f:6", "s0000000f:7", "s0000000f:8"
SCOPE = "In a file window hub lets through only"
WHOLE_WINDOW = "Read the whole file window first"
OTHER_APP = "belongs to another app"


def a_file(home, name):
    """A file the chat may attach, by its full path. hub lets a typed path through only when it names a file on this
    Mac."""
    folder = os.path.join(home.root, "Documents")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "w") as handle:
        handle.write("made up\n")
    return path


def table(home):
    with open(home.env["FAKE_CUA_APPS"]) as handle:
        return json.load(handle)


def running_app(home, name, bundle_id, window):
    """A made-up app in the test app folder, running with one window."""
    made_up_app(home, home.env["HUB_TEST_APP_FOLDERS"], name, bundle_id, pid=window["pid"])
    rows = table(home)
    rows[str(window["pid"])].update(name=name, windows=[{"window_id": window["window_id"], "title": name}])
    home.write_json(home.env["FAKE_CUA_APPS"], rows)


def open_file_window(home, host, panel, read="open_panel", title="Open"):
    """The file window host opened: a process that runs the panel program, with host responsible for it."""
    program = home.env["HUB_TEST_PANEL_SERVICE"]
    os.makedirs(os.path.dirname(program), exist_ok=True)
    with open(program, "w") as handle:
        handle.write("#!/bin/sh\nexit 0\n")
    rows = table(home)
    rows[str(panel["pid"])] = {"bundle_id": "com.apple.appkit.xpc.openAndSavePanelService",
                               "executable": os.path.realpath(program), "responsible": host["pid"],
                               "name": "Open and Save Panel Service", "read": read,
                               "windows": [{"window_id": panel["window_id"], "title": title}]}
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
        cv = a_file(home, "cv.pdf")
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
        typed = launcher.call("type_text", element_token=PATH_FIELD, text=cv)
        returned = launcher.call("press_key", key="return", element_token=PATH_FIELD)
        opened = launcher.call("click", element_token=OPEN)
    with then("every step goes through to the file window's own process"):
        for result in (read, slash, typed, returned, opened):
            assert_went_through(result)
        assert "AXButton \"Open\"" in text(read)
        steps = calls_to(home, STAR_PILOT_PANEL["pid"])
        assert [call["name"] for call in steps] == ["get_window_state", "press_key", "type_text", "press_key",
                                                    "click"]
        assert steps[2]["arguments"]["text"] == cv and steps[4]["arguments"]["element_token"] == OPEN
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
        cv = a_file(home, "cv.pdf")
        assert_went_through(launcher.call("launch_app", bundle_id="com.example.starpilot"))
    with when("the chat reads, lists, clicks and types into Moon Rover's file window, by its pid, by a target, as a "
              "pid written as text, and by a row of a read hub never let through"):
        target = {"kind": "window", **MOON_ROVER_PANEL}
        tries = {
            "read": launcher.call("get_window_state", **MOON_ROVER_PANEL),
            "list": launcher.call("list_windows", pid=MOON_ROVER_PANEL["pid"]),
            "click": launcher.call("click", element_token=OPEN, **MOON_ROVER_PANEL),
            "typed by target": launcher.call("type_text", target=target, text=cv),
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
        assert_went_through(launcher.call("type_text", element_token=PATH_FIELD, text=a_file(home, "cv.pdf")))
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


def chat_in_star_pilots_file_window(home, *blocks, read="open_panel", panel=STAR_PILOT_PANEL, title="Open"):
    """hub with cua-driver and the given blocks, the chat in Star Pilot, and the file window read once."""
    if blocks:
        home.switch_on(*blocks)
    home.install()
    fake_driver(home)
    running_app(home, "Star Pilot", "com.example.starpilot", STAR_PILOT)
    open_file_window(home, STAR_PILOT, panel, read=read, title=title)
    launcher = started_launcher(home)
    assert_went_through(launcher.call("launch_app", bundle_id="com.example.starpilot"))
    assert_went_through(launcher.call("list_windows", pid=STAR_PILOT["pid"]))
    assert_went_through(launcher.call("get_window_state", **panel))
    return launcher


def assert_each_refused_before_the_driver(home, launcher, tries, panel=STAR_PILOT_PANEL):
    before = len(records(home, "calls.jsonl"))
    results = {name: launcher.call(tool, **arguments) for name, (tool, arguments) in tries.items()}
    for name, result in results.items():
        assert result.get("isError") is True and SCOPE in text(result), (name, text(result))
    reached = [call for call in records(home, "calls.jsonl")[before:] if call["name"] != "get_window_state"]
    assert reached == [], reached


def test_one_file_by_full_path_then_open_goes_through_and_so_do_go_cancel_escape_and_an_oddly_written_open(home):
    with given("hub is installed with cua-driver and no block on, the chat works in Star Pilot and has read its "
               "file window"):
        launcher = chat_in_star_pilots_file_window(home)
        cv = a_file(home, "cv.pdf")
    with when("the chat opens the Go to the folder field with Cmd-Shift-G, types one full path, presses Return and "
              "Go, presses Open, types the path again, presses Open written in odd letter case with a "
              "zero-width space, then Escape and Cancel, and reads, lists, zooms and checks the window"):
        steps = {
            "cmd shift g": ("hotkey", {"keys": ["cmd", "shift", "g"], "element_token": FILE_LIST}),
            "path": ("type_text", {"element_token": PATH_FIELD, "text": cv}),
            "return": ("press_key", {"key": "Return", "element_token": PATH_FIELD}),
            "go": ("click", {"element_token": GO}),
            "open": ("click", {"element_token": OPEN}),
            "path again": ("type_text", {"element_token": PATH_FIELD, "text": cv}),
            "odd open": ("click", {"element_token": ODD_OPEN}),
            "slash": ("press_key", {"key": "/", "element_token": FILE_LIST}),
            "escape": ("press_key", {"key": "escape", "element_token": FILE_LIST}),
            "cancel": ("click", {"element_token": CANCEL}),
            "list": ("list_windows", {"pid": STAR_PILOT_PANEL["pid"]}),
            "zoom": ("zoom", {**STAR_PILOT_PANEL, "x1": 0, "y1": 0, "x2": 10, "y2": 10}),
            "read": ("get_window_state", {**STAR_PILOT_PANEL, "include_screenshot": True}),
        }
        results = {name: launcher.call(tool, **arguments) for name, (tool, arguments) in steps.items()}
    with then("each step reaches the file window's own process, with the path as the chat typed it"):
        for name, result in results.items():
            assert not result.get("isError"), (name, text(result))
        reached = [call["name"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])][1:]
        assert reached == [tool for tool, _ in steps.values()]
        assert [call["arguments"]["text"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])
                if call["name"] == "type_text"] == [cv, cv]
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_several_files_a_second_path_and_paths_that_are_not_one_full_path_are_refused(home):
    with given("hub is installed with cua-driver and no block on, and the chat has read Star Pilot's file window"):
        launcher = chat_in_star_pilots_file_window(home)
        cv, notes = a_file(home, "cv.pdf"), a_file(home, "notes.txt")
    with when("the chat selects all, shift-clicks and cmd-clicks, picks a file in the list, and types a relative "
              "path, a home path, two paths, a glob, a path with a line break, an empty text, a path into the search "
              "field, a value set on the path field, a path with no row, the path of a folder and the path of a file "
              "that is not there"):
        folder = os.path.dirname(cv)
        tries = {
            "folder": ("type_text", {"element_token": PATH_FIELD, "text": folder}),
            "folder with a slash": ("type_text", {"element_token": PATH_FIELD, "text": folder + "/"}),
            "missing file": ("type_text", {"element_token": PATH_FIELD, "text": os.path.join(folder, "gone.pdf")}),
            "cmd a": ("hotkey", {"keys": ["cmd", "a"], "element_token": FILE_LIST}),
            "cmd a by press_key": ("press_key", {"key": "a", "modifiers": ["cmd"], "element_token": FILE_LIST}),
            "shift click": ("click", {"element_token": OPEN, "modifier": ["shift"]}),
            "cmd click": ("click", {"element_token": DOCUMENTS, "modifier": ["cmd"]}),
            "pick a file": ("click", {"element_token": DOCUMENTS}),
            "double click a file": ("double_click", {"element_token": DOCUMENTS}),
            "relative": ("type_text", {"element_token": PATH_FIELD, "text": "Documents/cv.pdf"}),
            "home": ("type_text", {"element_token": PATH_FIELD, "text": "~/Documents/cv.pdf"}),
            "glob": ("type_text", {"element_token": PATH_FIELD, "text": "/Users/sam/Documents/*.pdf"}),
            "two lines": ("type_text", {"element_token": PATH_FIELD, "text": cv + "\n" + notes}),
            "return in text": ("type_text", {"element_token": PATH_FIELD, "text": cv + "\r"}),
            "empty": ("type_text", {"element_token": PATH_FIELD, "text": ""}),
            "search field": ("type_text", {"element_token": SEARCH, "text": cv}),
            "set value": ("set_value", {"element_token": PATH_FIELD, "value": cv}),
            "no row": ("type_text", {**STAR_PILOT_PANEL, "text": cv}),
            "return on the list": ("press_key", {"key": "return", "element_token": FILE_LIST}),
            "return with no row": ("press_key", {"key": "return", **STAR_PILOT_PANEL}),
        }
        assert_each_refused_before_the_driver(home, launcher, tries)
    with and_("the chat types one full path, then a second one into the same field"):
        first = launcher.call("type_text", element_token=PATH_FIELD, text=cv)
        second = launcher.call("type_text", element_token=PATH_FIELD, text=notes)
    with then("the first path goes through and the second is refused until the chat opens the field again"):
        assert_went_through(first)
        assert second.get("isError") is True and SCOPE in text(second), text(second)
        assert_went_through(launcher.call("press_key", key="/", element_token=FILE_LIST))
        assert_went_through(launcher.call("type_text", element_token=PATH_FIELD, text=notes))
        typed = [call["arguments"]["text"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])
                 if call["name"] == "type_text"]
        assert typed == [cv, notes]
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_other_buttons_menus_drags_and_keys_in_the_file_window_are_refused(home):
    with given("hub is installed with cua-driver and no block on, and the chat has read Star Pilot's file window"):
        launcher = chat_in_star_pilots_file_window(home)
        assert_went_through(launcher.call("type_text", element_token=PATH_FIELD, text=a_file(home, "cv.pdf")))
    with when("the chat presses Send, New Folder, Move to Trash and Open in New Window, right-clicks Open, drags, "
              "scrolls, clicks by position, presses Open with another action, presses Delete, Tab, Cmd-Shift-N, "
              "Cmd-Shift-G with one more key and Escape with cmd, uses a menu, brings the window to the front, quits "
              "its process, and presses / and Return in the foreground"):
        tries = {
            "send": ("click", {"element_token": SEND}),
            "new folder": ("click", {"element_token": NEW_FOLDER}),
            "move to trash": ("click", {"element_token": MOVE_TO_TRASH}),
            "open in new window": ("click", {"element_token": OPEN_IN_NEW_WINDOW}),
            "right click": ("right_click", {"element_token": OPEN}),
            "right button": ("click", {"element_token": OPEN, "button": "right"}),
            "show menu": ("click", {"element_token": OPEN, "action": "show_menu"}),
            "two clicks": ("click", {"element_token": OPEN, "count": 2}),
            "drag": ("drag", {**STAR_PILOT_PANEL, "from_x": 1, "from_y": 1, "to_x": 50, "to_y": 50}),
            "scroll": ("scroll", {"element_token": FILE_LIST, "direction": "down"}),
            "by position": ("click", {**STAR_PILOT_PANEL, "x": 10, "y": 10}),
            "delete": ("press_key", {"key": "delete", "element_token": FILE_LIST}),
            "tab": ("press_key", {"key": "tab", "element_token": PATH_FIELD}),
            "cmd shift n": ("hotkey", {"keys": ["cmd", "shift", "n"], "element_token": FILE_LIST}),
            "cmd shift n g": ("hotkey", {"keys": ["cmd", "shift", "n", "g"], "element_token": FILE_LIST}),
            "cmd shift g g": ("hotkey", {"keys": ["cmd", "shift", "g", "g"], "element_token": FILE_LIST}),
            "cmd escape": ("press_key", {"key": "escape", "modifiers": ["cmd"], "element_token": FILE_LIST}),
            "slash in the field": ("press_key", {"key": "/", "element_token": PATH_FIELD}),
            "menu": ("invoke_menu", {"pid": STAR_PILOT_PANEL["pid"], "path": ["File", "New Folder"]}),
            "front": ("bring_to_front", dict(STAR_PILOT_PANEL)),
            "quit": ("kill_app", {"pid": STAR_PILOT_PANEL["pid"]}),
            "foreground slash": ("press_key", {"key": "/", "element_token": FILE_LIST, "delivery_mode": "foreground"}),
            "foreground return": ("press_key", {"key": "return", "element_token": PATH_FIELD,
                                                "delivery_mode": "foreground"}),
        }
        assert_each_refused_before_the_driver(home, launcher, tries)
    with then("Open still goes through"):
        assert_went_through(launcher.call("click", element_token=OPEN))
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_save_window_is_refused_altogether_even_with_an_open_button_in_it(home):
    with given("hub is installed with cua-driver and no block on, and Star Pilot shows a Save window with a Replace "
               "sheet that also holds a button titled Open"):
        launcher = chat_in_star_pilots_file_window(home, read="save_panel", panel=SAVE_PANEL, title="Save")
        cv = a_file(home, "cv.pdf")
    with when("the chat types a name, presses Save, Replace, New Folder, Open, Cancel and Escape, and opens the Go to "
              "the folder field"):
        tries = {
            "name": ("type_text", {"element_token": SAVE_AS, "text": cv}),
            "save": ("click", {"element_token": SAVE}),
            "replace": ("click", {"element_token": REPLACE}),
            "new folder": ("click", {"element_token": SAVE_NEW_FOLDER}),
            "open": ("click", {"element_token": SAVE_OPEN}),
            "cancel": ("click", {"element_token": SAVE_CANCEL}),
            "escape": ("press_key", {"key": "escape", "element_token": SAVE_AS}),
            "slash": ("press_key", {"key": "/", "element_token": SAVE_AS}),
            "path": ("type_text", {"element_token": SAVE_GO_TO, "text": cv}),
        }
        assert_each_refused_before_the_driver(home, launcher, tries, panel=SAVE_PANEL)
    with then("only the reads reached the Save window"):
        assert {call["name"] for call in calls_to(home, SAVE_PANEL["pid"])} == {"get_window_state"}
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_open_is_refused_until_the_chat_typed_a_full_path_in_the_file_window(home):
    with given("hub is installed with cua-driver and no block on, and the chat has read Star Pilot's file window"):
        launcher = chat_in_star_pilots_file_window(home)
    with when("the chat presses Open without typing a path"):
        opened = launcher.call("click", element_token=OPEN)
    with then("Open is refused before it reaches the driver"):
        assert opened.get("isError") is True and SCOPE in text(opened), text(opened)
        assert [call["name"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])] == ["get_window_state"]
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_escape_cancel_or_open_uses_up_the_typed_path_so_the_next_open_needs_a_new_one(home):
    with given("hub is installed with cua-driver and no block on, and the chat has read Star Pilot's file window"):
        launcher = chat_in_star_pilots_file_window(home)
        cv = a_file(home, "cv.pdf")
    with when("the chat types a full path, then presses Escape, Cancel or Open, and then presses Open again"):
        results = {}
        for name, (tool, arguments) in {
            "escape": ("press_key", {"key": "escape", "element_token": FILE_LIST}),
            "cancel": ("click", {"element_token": CANCEL}),
            "open": ("click", {"element_token": OPEN}),
        }.items():
            typed = launcher.call("type_text", element_token=PATH_FIELD, text=cv)
            first = launcher.call(tool, **arguments)
            results[name] = (typed, first, launcher.call("click", element_token=OPEN))
    with then("the path and the first step go through, and the second Open is refused before it reaches the driver"):
        for name, (typed, first, opened) in results.items():
            assert_went_through(typed)
            assert_went_through(first)
            assert opened.get("isError") is True and SCOPE in text(opened), (name, text(opened))
        assert [call["name"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])].count("click") == 2
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def typing_answers(home, how):
    """Make each type_text into Star Pilot's file window fail in the given way, or work again with None."""
    rows = table(home)
    rows[str(STAR_PILOT_PANEL["pid"])]["typing"] = how
    home.write_json(home.env["FAKE_CUA_APPS"], rows)


def test_open_stays_refused_when_the_driver_rejects_the_typed_path(home):
    with given("hub is installed with cua-driver and no block on, and the chat has read Star Pilot's file window"):
        launcher = chat_in_star_pilots_file_window(home)
        cv = a_file(home, "cv.pdf")
    with when("the driver answers the typed path with an error, or with effect refused, and the chat presses Open "
              "after each"):
        results = {}
        for how in ("error", "effect_refused"):
            typing_answers(home, how)
            results[how] = (launcher.call("type_text", element_token=PATH_FIELD, text=cv),
                            launcher.call("click", element_token=OPEN))
    with then("each Open is refused before it reaches the driver"):
        for how, (_, opened) in results.items():
            assert opened.get("isError") is True and SCOPE in text(opened), (how, text(opened))
        assert "click" not in [call["name"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])]
    with when("the driver takes the path at the next try"):
        typing_answers(home, None)
        typed = launcher.call("type_text", element_token=PATH_FIELD, text=cv)
        opened = launcher.call("click", element_token=OPEN)
    with then("the path goes into the same field and Open goes through"):
        assert_went_through(typed)
        assert_went_through(opened)
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_after_a_part_read_of_a_file_window_its_steps_are_refused_until_the_chat_reads_it_whole(home):
    with given("hub is installed with cua-driver and no block on, and the chat has read Star Pilot's file window and "
               "typed a full path in it"):
        launcher = chat_in_star_pilots_file_window(home)
        assert_went_through(launcher.call("type_text", element_token=PATH_FIELD, text=a_file(home, "cv.pdf")))
    with when("the chat reads the window whole and then again with a query, a depth limit, an element limit or as a "
              "change since its last read, and presses Open after each part read"):
        part_reads = {"query": {"query": "Open|Replace"}, "max_depth": {"max_depth": 3},
                      "max_elements": {"max_elements": 20}, "since": {"since": "latest"}}
        results = {name: (launcher.call("get_window_state", **STAR_PILOT_PANEL),
                          launcher.call("get_window_state", **STAR_PILOT_PANEL, **read),
                          launcher.call("click", element_token=OPEN)) for name, read in part_reads.items()}
    with then("each read goes through, and each Open is refused with a word to read the whole window first"):
        for name, (whole, part, opened) in results.items():
            assert_went_through(whole)
            assert_went_through(part)
            assert opened.get("isError") is True and SCOPE in text(opened), (name, text(opened))
            assert WHOLE_WINDOW in text(opened), (name, text(opened))
    with when("Star Pilot shows a Save window, and the chat's read of it is cut off before its Save button, so it "
              "shows only Open and Cancel"):
        open_file_window(home, STAR_PILOT, SAVE_PANEL, read="save_panel_cut", title="Save")
        assert_went_through(launcher.call("list_windows", pid=STAR_PILOT["pid"]))
        cut = launcher.call("get_window_state", **SAVE_PANEL)
        cut_open = launcher.call("click", element_token="s00000010:2")
        cut_cancel = launcher.call("click", element_token="s00000010:3")
    with then("the read goes through and both steps are refused, so only the reads and the typed path reached a "
              "window"):
        assert_went_through(cut)
        assert cut["structuredContent"]["truncated"] is True
        for result in (cut_open, cut_cancel):
            assert result.get("isError") is True and WHOLE_WINDOW in text(result), text(result)
        assert {call["name"] for call in calls_to(home, STAR_PILOT_PANEL["pid"]) + calls_to(home, SAVE_PANEL["pid"])
                } == {"get_window_state", "type_text"}
        assert "click" not in [call["name"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])]
    with when("the chat reads the open-file window whole and presses Open"):
        assert_went_through(launcher.call("get_window_state", **STAR_PILOT_PANEL))
        opened = launcher.call("click", element_token=OPEN)
    with then("Open goes through"):
        assert_went_through(opened)
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_file_window_step_that_names_no_pid_or_the_apps_pid_is_refused(home):
    with given("hub is installed with cua-driver and no block on, and the chat listed and read Star Pilot's file "
               "window"):
        launcher = chat_in_star_pilots_file_window(home)
        cv = a_file(home, "cv.pdf")
    with when("the chat names the file window by its window_id alone, by a target with no pid, or with Star Pilot's "
              "own pid"):
        window = STAR_PILOT_PANEL["window_id"]
        tries = {
            "slash by window": ("press_key", {"key": "/", "window_id": window}),
            "typed by window": ("type_text", {"window_id": window, "text": cv}),
            "read by window": ("get_window_state", {"window_id": window}),
            "target without pid": ("press_key", {"key": "/", "target": {"kind": "window", "window_id": window}}),
            "app's pid": ("press_key", {"key": "/", "pid": STAR_PILOT["pid"], "window_id": window}),
            "app's pid on a row": ("click", {"element_token": OPEN, "pid": STAR_PILOT["pid"]}),
        }
        assert_each_refused_before_the_driver(home, launcher, tries)
    with then("nothing but the first read reached the file window, and naming its own pid works"):
        assert [call["name"] for call in calls_to(home, STAR_PILOT_PANEL["pid"])] == ["get_window_state"]
        assert_went_through(launcher.call("press_key", key="/", **STAR_PILOT_PANEL))
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_window_of_the_app_itself_keeps_every_step_it_had_before(home):
    with given("hub is installed with cua-driver and no block on, Star Pilot's file window is open, and the chat "
               "reads Star Pilot's own window"):
        launcher = chat_in_star_pilots_file_window(home)
        assert_went_through(launcher.call("get_window_state", **STAR_PILOT, include_screenshot=True))
    with when("the chat right-clicks, selects all, presses Delete, types, sets a value, drags, scrolls and brings "
              "that window to the front"):
        steps = {
            "right click": ("right_click", {**STAR_PILOT, "x": 10, "y": 10}),
            "cmd a": ("hotkey", {**STAR_PILOT, "keys": ["cmd", "a"]}),
            "delete": ("press_key", {**STAR_PILOT, "key": "delete"}),
            "typed": ("type_text", {**STAR_PILOT, "text": "Documents/*.pdf\n"}),
            "drag": ("drag", {**STAR_PILOT, "from_x": 1, "from_y": 1, "to_x": 50, "to_y": 50}),
            "scroll": ("scroll", {**STAR_PILOT, "direction": "down"}),
            "front": ("bring_to_front", dict(STAR_PILOT)),
        }
        results = {name: launcher.call(tool, **arguments) for name, (tool, arguments) in steps.items()}
    with then("hub refuses none of them, and each reaches Star Pilot's process"):
        for name, result in results.items():
            assert SCOPE not in text(result) and "hub refused" not in text(result), (name, text(result))
        reached = [call["name"] for call in calls_to(home, STAR_PILOT["pid"])]
        assert reached[-len(steps):] == [tool for tool, _ in steps.values()]
        assert launcher.end() == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_file_input_on_a_web_page_goes_through_the_browser_tools_upload_step_and_the_file_window_is_for_mac_apps():
    with given("the computer skill's part on attaching a file"):
        with open(os.path.join(PLUGIN, "parts", "computer_control", "skill", "SKILL.md"), encoding="utf-8") as handle:
            skill = handle.read()
    with then("a file input on a web page goes through the browser tool's own upload step with the file's full path, "
              "not a click and the file window"):
        assert "Claude in Chrome's `file_upload` with the file's full path, one file per call." in skill
        assert "Do not click the input or its upload button from a browser tool." in skill
        assert "The browser tool's file upload takes only paths shared with the session." in skill
        assert "For a web form, that is the browser." not in skill
    with and_("an upload box that is no file input itself is reached through the real file input behind it, found "
              "with the browser tool's find or read_page"):
        assert "not a file input" in skill and "shadow root" in skill
        assert "`find` or `read_page`" in skill and "Pass its ref to `file_upload`." in skill
    with and_("the file window steps are for a Mac app's own file window"):
        assert "The file window steps below are for a Mac app's own file window." in skill
    with and_("a refusal that names the call that works is fixed, not reported"):
        assert "unless hub's refusal says to fix the call" in skill

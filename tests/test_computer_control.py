"""The computer part lets a chat work in the apps on a list, through a bounded cua-driver daemon.

The plugin's .mcp.json starts the part's launcher in every chat, as Claude Code
does. The launcher answers the tool list from the schemas it ships, and starts
its own bounded daemon, on its own socket, only at the first real call. It
refuses the steps hub's step checks forbid, and stops the daemon when
the chat ends.

These scenarios talk to the launcher as Claude Code does, over stdin and
stdout. The outermost seam, the cua-driver program, is the fake in
tests/fakes/cua_driver.py. It answers with real reads of Calculator and
TextEdit from a test on a Mac, kept in tests/fixtures/computer_control. No real
read had a password field, a Send, an Allow or a Buy button, so
textedit_made_up_rows.json is the TextEdit read with those four rows added, and
with an Always allow checkbox, German Senden and Trotzdem öffnen buttons, and
the Apple menu's Neustart and Lock Screen items. Its password field is shaped
as the driver's source shows one: an AXTextField row in the tree, whose element
has the subrole AXSecureTextField. A second field is named only by its
placeholder, Password. textedit_secure_field.json and
textedit_placeholder_field.json are made-up reads with one of those fields each.
textedit_query.json is made up too. It is a later read of the same window
that shows only two rows, as a read with a query or a cut tree does.
textedit_apple_menu_open.json is the TextEdit read with the Apple menu open,
its items indented under it as a read shows an open menu. One
scenario runs hub's doctor, which counts the computer server as one that runs
cua-driver.
"""
import hashlib
import json
import os
import plistlib
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from conftest import FIXTURES, REPO
from steps import and_, given, then, when

PART = "computer_control"
TESTED = "0.79.3"
ALLOWED = {"start_session", "get_session", "end_session", "list_windows", "get_window_state", "verify_state", "zoom",
           "click", "double_click", "right_click", "scroll", "drag", "type_text", "press_key", "hotkey",
           "set_value", "launch_app", "check_permissions", "kill_app", "invoke_menu", "bring_to_front"}
CALCULATOR = {"pid": 49167, "window_id": 48761}
TEXTEDIT = {"pid": 59418, "window_id": 48772}
TEXTEDIT_TARGET = {"kind": "window", **TEXTEDIT}
FINDER_PID = 412
# The rows of the Calculator read (snapshot s00000003) for 2 + 3 =.
TWO, ADD, THREE, EQUALS = "s00000003:23", "s00000003:25", "s00000003:24", "s00000003:29"
NOT_AROUND = "Do not try it another way"
# Every step check is a block the user turns on, so each scenario below turns on the blocks it checks first.
BLOCKS = "computer_control.blocks."
PASSWORD_FIELDS, SHORTCUTS = BLOCKS + "password_fields", BLOCKS + "shortcuts"
STEP_BLOCKS = tuple(BLOCKS + name for name in ("permission_buttons", "payment_buttons", "send_buttons",
                                               "settings_ways", "mac_session", "password_fields", "shortcuts",
                                               "web_links"))


# helpers

class Launcher:
    """The part's server, started and spoken to the way Claude Code does."""

    def __init__(self, home, extra_env=None):
        script = os.path.join(home.plugin, "parts", PART, "launch.py")
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-S", script], cwd=home.work, env={**home.env, **(extra_env or {})},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.lines = queue.Queue()
        self.errors = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: self.errors.extend(self.process.stderr), daemon=True).start()
        self.next_id = 0

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def ask(self, method, params=None):
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})
        while True:
            line = self.lines.get(timeout=30)
            assert line is not None, "the launcher ended: " + "".join(self.errors)
            message = json.loads(line)
            if message.get("id") == self.next_id:
                return message

    def start(self):
        """initialize and initialized, as Claude Code sends them. Returns the initialize result."""
        answer = self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "claude-code", "version": "2.1.0"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return answer["result"]

    def tools(self):
        return self.ask("tools/list")["result"]["tools"]

    def call(self, tool, /, **arguments):
        """The tool name is positional only, so a tool argument called name, as launch_app has, can be passed."""
        return self.ask("tools/call", {"name": tool, "arguments": arguments})["result"]

    def end(self):
        """Claude Code closes stdin when the chat ends. Returns the exit code."""
        self.process.stdin.close()
        return self.process.wait(timeout=30)


def text(result):
    return "\n".join(item.get("text", "") for item in result.get("content", []))


def made_up_app(home, folder, name, bundle_id, pid=None, executable="", link_to=None, parent=None):
    """One made-up app, folder/name.app, whose Info.plist names bundle_id (no bundle id when it is None) and an
    executable in Contents/MacOS: the app's own name when executable is "", none when it is None, and a symlink to
    link_to when that is given. With a pid, the app runs: the fake driver's table gets that pid with the bundle id
    and the real path of the executable, as the OS would attest them, and the pid of the process that started it,
    parent. Returns the executable's path, or None."""
    contents = os.path.join(folder, name + ".app", "Contents")
    os.makedirs(os.path.join(contents, "MacOS"), exist_ok=True)
    info = {"CFBundleName": name}
    if bundle_id is not None:
        info["CFBundleIdentifier"] = bundle_id
    binary = None
    if executable is not None:
        info["CFBundleExecutable"] = executable or name
        binary = os.path.join(contents, "MacOS", info["CFBundleExecutable"])
        if link_to:
            os.symlink(link_to, binary)
        else:
            with open(binary, "w") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(binary, 0o755)
    with open(os.path.join(contents, "Info.plist"), "wb") as handle:
        plistlib.dump(info, handle)
    if pid is not None:
        running_process(home, pid, bundle_id, os.path.realpath(binary) if binary else None, parent)
    return binary


def running_process(home, pid, bundle_id, executable, parent=None):
    """One made-up process in the fake driver's table, which the launcher reads as the list of running apps."""
    table_path = home.env["FAKE_CUA_APPS"]
    table = {}
    if os.path.exists(table_path):
        with open(table_path) as handle:
            table = json.load(handle)
    table[str(pid)] = {"bundle_id": bundle_id, "executable": executable, "parent": parent}
    home.write_json(table_path, table)


def fake_driver(home):
    """The fake cua-driver, and the settings that point the launcher and the fake at their folders. The only app
    folder is a test folder with Calculator and TextEdit, running at the pids of the real reads, so no scenario
    reads this Mac's own app folders. The fake's table of processes is the launcher's list of running apps too, so
    no scenario reads the apps that run on this Mac. The launcher reads processes from the fake's table, and the
    program of the file window is a test path that only a scenario with a file window creates."""
    folder = os.path.join(home.root, "cua-bin")
    os.makedirs(folder, exist_ok=True)
    driver = os.path.join(folder, "cua-driver")
    shutil.copy(os.path.join(REPO, "tests", "fakes", "cua_driver.py"), driver)
    os.chmod(driver, 0o755)
    apps = os.path.join(home.root, "Apps")
    home.env.update(HUB_CUA_DRIVER=driver, HUB_TEST_SYSTEM="Darwin", HUB_TEST_MACOS_VERSION="15.1",
                    FAKE_CUA_DIR=os.path.join(home.root, "fake-cua"),
                    FAKE_CUA_FIXTURES=os.path.join(FIXTURES, "computer_control"),
                    FAKE_CUA_APPS=os.path.join(home.root, "fake-cua-apps.json"), HUB_TEST_APP_FOLDERS=apps,
                    HUB_TEST_PROCESSES=os.path.join(home.root, "fake-cua-apps.json"),
                    HUB_TEST_PANEL_SERVICE=os.path.join(home.root, "PanelService", "openAndSavePanelService"))
    home.env["HUB_TEST_RUNNING_APPS"] = home.env["FAKE_CUA_APPS"]
    made_up_app(home, apps, "Calculator", "com.apple.calculator", pid=CALCULATOR["pid"])
    made_up_app(home, apps, "TextEdit", "com.apple.TextEdit", pid=TEXTEDIT["pid"])
    return driver


def records(home, name):
    path = os.path.join(home.root, "fake-cua", name)
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle]


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # a child of an ended launcher may stay a zombie until init reaps it
        return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True,
                              text=True).stdout.strip()[:1] not in ("Z", "")
    except OSError:
        return True


def socket_of(serve):
    args = serve["args"]
    return args[args.index("--socket") + 1]


def apps_state(home, apps, fingerprint=None):
    """The user's own app list in hub's state, with the fingerprint of its apps that the launcher checks."""
    canonical = json.dumps(apps, sort_keys=True, separators=(",", ":"))
    home.write_json(os.path.join(home.state, "computer-apps.json"),
                    {"apps": apps, "fingerprint": fingerprint or hashlib.sha256(canonical.encode()).hexdigest()})


def never_state(home, apps):
    """The user's own never list in hub's state, beside their app list. It only takes apps away, so it has no
    fingerprint."""
    home.write_json(os.path.join(home.state, "computer-never.json"), {"apps": apps})


def assert_nothing_left(home):
    for serve in records(home, "serve.jsonl"):
        assert not alive(serve["pid"]), "a cua-driver daemon is still running"
        assert not alive(serve["outer"]), "the cua-driver process that started the daemon is still running"
        assert not os.path.exists(socket_of(serve)), "the daemon's socket is still there"
        assert not os.path.exists(os.path.dirname(socket_of(serve))), "the launcher's private folder is still there"


def assert_refused(result, *words):
    assert result.get("isError") is True, result
    for word in (NOT_AROUND, *words):
        assert word in text(result), (word, text(result))


TERMINAL_ROWS = [  # the rows hub 0.20.238 shipped, which a later version could ship again
    {"name": "Terminal", "bundle_id": "com.apple.Terminal",
     "reason": "Claude Code runs in this terminal, so typing here could answer its permission windows."},
    {"name": "VS Code", "names": ["VS Code", "Visual Studio Code"], "bundle_id": "com.microsoft.VSCode",
     "reason": "Claude Code runs in its terminal, so typing here could answer its permission windows."},
]


def ship_terminal_rows(home):
    """The installed plugin's block list with Terminal and VS Code, as a hub version that ships rows has it."""
    path = os.path.join(home.plugin, "parts", PART, "block-list.json")
    with open(path, "w") as handle:
        json.dump({"apps": TERMINAL_ROWS}, handle)


def started_launcher(home, **extra_env):
    launcher = Launcher(home, extra_env)
    launcher.start()
    return launcher


# scenarios

def test_a_chat_works_in_a_listed_app_and_is_refused_outside_it(home):
    with given("hub is installed, with the computer part on as it starts, and cua-driver on a Mac"):
        home.install()
        fake_driver(home)
    with when("a chat starts the part's server the way Claude Code does"):
        launcher = Launcher(home)
        started = launcher.start()
        tools = launcher.tools()
    with then("it lists the tested tools from the schemas it ships, and has not started a daemon yet"):
        assert {tool["name"] for tool in tools} == ALLOWED
        assert all(tool["inputSchema"]["type"] == "object" for tool in tools)
        assert "app folders" in started["instructions"] and "which are none" in started["instructions"]
        assert "Calculator" not in started["instructions"]  # the start text names only the blocked apps
        assert records(home, "serve.jsonl") == []
    with when("the chat reads Calculator and presses 2 + 3 ="):
        before = launcher.call("get_window_state", **CALCULATOR)
        presses = [launcher.call("click", element_token=token, **CALCULATOR) for token in (TWO, ADD, THREE, EQUALS)]
        after = launcher.call("get_window_state", **CALCULATOR)
    with then("each step goes through and the read shows 5"):
        assert not before.get("isError") and not any(press.get("isError") for press in presses)
        assert 'AXStaticText = "\u200e5"' in after["structuredContent"]["tree_markdown"]
    with and_("one bounded daemon runs on the launcher's own socket, with telemetry off and only the listed apps"):
        serves = records(home, "serve.jsonl")
        assert len(serves) == 1
        args = serves[0]["args"]
        for flag in ("--approve-capability-manifest", "--no-overlay", "--no-automation-prompts",
                     "--no-permissions-gate"):
            assert flag in args
        assert args[args.index("--permission-mode") + 1] == "bounded"
        assert serves[0]["env"] == {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "false", "CUA_TELEMETRY_ENABLED": "false",
                                    "DO_NOT_TRACK": "1", "CUA_DRIVER_RS_UPDATE_CHECK": "false"}
        manifest = serves[0]["manifest"]
        assert "bundle_id: com.apple.calculator" in manifest and "bundle_id: com.apple.TextEdit" in manifest
        assert manifest.count("bundle_id:") == 2 and "display: false" in manifest
        assert stat_mode(os.path.dirname(socket_of(serves[0]))) == 0o700
    with when("the chat reaches for Finder's windows, Mail and Notes, which are not on its list"):
        finder = launcher.call("list_windows", pid=FINDER_PID)
        mail = launcher.call("launch_app", bundle_id="com.apple.mail")
        notes = launcher.call("launch_app", bundle_id="com.apple.Notes")
    with then("the bounded daemon refuses each one, and the chat is told not to work around it"):
        assert_refused(finder)
        assert_refused(mail, "com.apple.mail", "outside the capability manifest")
        assert_refused(notes, "com.apple.Notes", "outside the capability manifest")
    with when("the chat ends"):
        code = launcher.end()
    with then("the launcher stops the daemon, and no process, socket or private folder is left"):
        assert code == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_step_by_row_alone_goes_to_the_window_the_row_came_from(home):
    with given("hub is installed with cua-driver and the password block on, and the chat has read Calculator"):
        home.switch_on(PASSWORD_FIELDS)
        home.install()
        fake_driver(home)
        launcher = started_launcher(home)
        read = launcher.call("get_window_state", **CALCULATOR)
        assert not read.get("isError"), text(read)
    with when("the chat clicks a row by its element_token alone, with no pid or window_id"):
        by_row = launcher.call("click", element_token=TWO)
    with then("the driver gets the pid of the read the row came from, and the click goes through"):
        assert not by_row.get("isError"), text(by_row)
        assert records(home, "calls.jsonl")[-1] == {"name": "click",
                                                    "arguments": {"element_token": TWO, "pid": CALCULATOR["pid"]}}
    with when("the chat clicks a row with a pid of its own, even one that is not the pid of the row's window"):
        own_pid = launcher.call("click", element_token=ADD, pid=TEXTEDIT["pid"])
    with then("its arguments reach the driver unchanged"):
        assert not own_pid.get("isError"), text(own_pid)
        assert records(home, "calls.jsonl")[-1] == {"name": "click",
                                                    "arguments": {"element_token": ADD, "pid": TEXTEDIT["pid"]}}
    with when("the chat reads Calculator with a picture, then clicks a point of the screen with no row and no pid"):
        pictured = launcher.call("get_window_state", include_screenshot=True, **CALCULATOR)
        assert not pictured.get("isError"), text(pictured)
        at_point = launcher.call("click", x=120, y=80)
    with then("hub adds no pid, and the driver refuses it as input to the whole desktop"):
        assert_refused(at_point, "desktop-wide input is outside the capability manifest")
        assert records(home, "calls.jsonl")[-1] == {"name": "click", "arguments": {"x": 120, "y": 80}}
    with when("the chat clicks a row of a read this server never saw"):
        calls_before = len(records(home, "calls.jsonl"))
        unread = launcher.call("click", element_token="s0000abcd:5")
    with then("hub refuses it without reaching the driver"):
        assert_refused(unread, "no window read this server saw")
        assert len(records(home, "calls.jsonl")) == calls_before
        assert launcher.end() == 0
    with given("TextEdit shows a text field, row 11, with the subrole AXSecureTextField, and the chat has read it"):
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="secure_field")
        assert not launcher.call("get_window_state", **TEXTEDIT).get("isError")
        calls_before = len(records(home, "calls.jsonl"))
    with when("the chat types into that field by its element_token alone"):
        typed = launcher.call("type_text", element_token="s0000000c:11", text="seed order")
    with then("hub refuses it as a password field, and nothing reached the driver"):
        assert_refused(typed, "password")
        assert len(records(home, "calls.jsonl")) == calls_before
        assert launcher.end() == 0
        assert_nothing_left(home)


def pictures(result):
    return [item for item in result.get("content", []) if item.get("type") == "image"]


def sent_read(home):
    """The arguments of the last window read that reached the driver."""
    return [call for call in records(home, "calls.jsonl") if call["name"] == "get_window_state"][-1]["arguments"]


def test_a_window_read_returns_text_and_a_picture_only_when_the_chat_asks_for_one(home):
    with given("hub is installed with cua-driver, whose reads carry a picture of the window unless asked not to"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home)
    with when("the chat reads Calculator with no picture option"):
        read = launcher.call("get_window_state", **CALCULATOR)
    with then("hub asks the driver for no picture, and the answer holds the window's rows and no picture"):
        assert not read.get("isError"), text(read)
        assert pictures(read) == []
        assert sent_read(home) == {**CALCULATOR, "tree_format": "both", "include_screenshot": False}
        assert "AXButton" in read["structuredContent"]["tree_markdown"]
    with when("the chat clicks a point of the window after that text read"):
        blind = launcher.call("click", x=120, y=80, **CALCULATOR)
    with then("the driver refuses it, since this session has no picture of the window, and hub passes that on"):
        assert blind.get("isError") is True, blind
        assert blind["structuredContent"]["code"] == "screenshot_context_missing", blind
    with when("the chat lists the tools"):
        read_tool = next(tool for tool in launcher.tools() if tool["name"] == "get_window_state")
    with then("the read says it returns the text only, unless the call asks for a picture"):
        option = read_tool["inputSchema"]["properties"]["include_screenshot"]["description"]
        assert option.startswith("A window read brings a picture only when the call asks for one."), option
        assert "Default true" not in option
        assert read_tool["description"].startswith(option + " "), read_tool["description"][:300]
    with when("the chat asks for a picture, by include_screenshot or by another picture option"):
        asked = {"include_screenshot": launcher.call("get_window_state", include_screenshot=True, **CALCULATOR),
                 "screenshot_format": launcher.call("get_window_state", screenshot_format="jpeg", **CALCULATOR),
                 "max_dimension": launcher.call("get_window_state", max_dimension=400, **CALCULATOR)}
    with then("each read reaches the driver as the chat wrote it, and its answer holds the picture"):
        for option, result in asked.items():
            assert not result.get("isError"), (option, text(result))
            assert len(pictures(result)) == 1, option
        assert "include_screenshot" not in sent_read(home)
    with when("the chat clicks the same point after those reads"):
        seen = launcher.call("click", x=120, y=80, **CALCULATOR)
    with then("the click goes through"):
        assert not seen.get("isError"), text(seen)
    with when("the chat reads the window as a picture only, with include_accessibility_tree false"):
        shot = launcher.call("get_window_state", include_accessibility_tree=False, **CALCULATOR)
    with then("hub adds nothing that would make the read ask for neither, and the picture comes back"):
        assert not shot.get("isError"), text(shot)
        assert sent_read(home) == {**CALCULATOR, "include_accessibility_tree": False, "tree_format": "both"}
        assert len(pictures(shot)) == 1
    with when("the chat turns off both the picture and the tree"):
        neither = launcher.call("get_window_state", include_accessibility_tree=False, include_screenshot=False,
                                **CALCULATOR)
    with then("the read reaches the driver as written, and the driver's error comes back"):
        assert sent_read(home) == {**CALCULATOR, "include_accessibility_tree": False, "include_screenshot": False,
                                   "tree_format": "both"}
        assert neither.get("isError") is True and pictures(neither) == [], neither
    with when("the chat clicks a row of its text read, then reads the window again"):
        click = launcher.call("click", element_token=TWO, **CALCULATOR)
        again = launcher.call("get_window_state", **CALCULATOR)
    with then("the click goes through and the new read is text only too"):
        assert not click.get("isError"), text(click)
        assert sent_read(home)["include_screenshot"] is False and pictures(again) == []
        assert launcher.end() == 0
        assert_nothing_left(home)


def stat_mode(path):
    return os.stat(path).st_mode & 0o777


def test_hub_runs_only_its_own_bounded_driver_and_the_shortcut_block_refuses_keys_before_macos_15(home):
    with given("hub is installed with cua-driver, and an unbounded daemon already runs on another socket"):
        home.install()
        driver = fake_driver(home)
        other_folder = tempfile.mkdtemp(prefix="garden-")  # a socket path must stay short
        other_socket = os.path.join(other_folder, "cua.sock")
        unbounded = subprocess.Popen([driver, "serve", "--socket", other_socket], env=home.env)
        wait_for(lambda: os.path.exists(other_socket))
    try:
        with when("a chat calls a tool"):
            launcher = started_launcher(home)
            read = launcher.call("get_window_state", **CALCULATOR)
            launcher.end()
        with then("the launcher ran its own bounded daemon on its own socket, and never used the other one"):
            assert not read.get("isError")
            own = [serve for serve in records(home, "serve.jsonl") if socket_of(serve) != other_socket]
            assert len(own) == 1 and "bounded" in own[0]["args"]
            assert_nothing_left_for(own)
    finally:
        unbounded.terminate()
        unbounded.wait(timeout=10)
        shutil.rmtree(other_folder)
    with when("the started daemon says it is not bounded"):
        launcher = started_launcher(home, FAKE_CUA_STATUS_MODE="unrestricted")
        refused = launcher.call("get_window_state", **CALCULATOR)
    with then("the call is refused with why, and the daemon is stopped at once"):
        assert_refused(refused, "not bounded")
        assert_nothing_left(home)
        launcher.end()
    with when("the started daemon names another app list than the one hub wrote"):
        calls_before = len(records(home, "calls.jsonl"))
        launcher = started_launcher(home, FAKE_CUA_STATUS_SHA="0" * 64)
        refused = launcher.call("get_window_state", **CALCULATOR)
    with then("the call is refused with why before it reaches the daemon, and the daemon is stopped at once"):
        assert_refused(refused, "app list")
        assert len(records(home, "calls.jsonl")) == calls_before
        assert_nothing_left(home)
        launcher.end()
    with when("the daemon's time runs out, and the daemon started again names another app list than the first"):
        launcher = started_launcher(home, FAKE_CUA_STATUS_SHA="0" * 64, FAKE_CUA_SHA_FROM="2",
                                    FAKE_CUA_EXPIRE_AFTER="1")
        first = launcher.call("get_window_state", **CALCULATOR)
        refused = launcher.call("get_window_state", **CALCULATOR)
    with then("the first call goes through, the second is refused with why, and the daemon is stopped"):
        assert not first.get("isError"), text(first)
        assert_refused(refused, "app list")
        assert_nothing_left(home)
        launcher.end()
    with when("the installed cua-driver is a version hub has not tested"):
        launcher = Launcher(home, {"FAKE_CUA_VERSION": "0.80.0"})
        started = launcher.start()
    with then("the chat gets no tools, and the reason names both versions"):
        assert launcher.tools() == []
        assert "0.80.0" in started["instructions"] and TESTED in started["instructions"]
        assert launcher.end() == 0
    with when("the Mac runs macOS 14.7, where the driver's background keys can reach menu shortcuts, the shortcut "
              "block is on, and the chat presses a key"):
        home.step("on", SHORTCUTS)
        launcher = started_launcher(home, HUB_TEST_MACOS_VERSION="14.7")
        key = launcher.call("press_key", key="escape", **CALCULATOR)
    with then("the key step is refused, and the reason names both macOS versions and the block"):
        assert_refused(key, "14.7", "macOS 15", SHORTCUTS)
        assert launcher.end() == 0
        home.step("off", SHORTCUTS)
    with when("the user's old list in hub's state was changed by hand"):
        apps_state(home, [{"name": "Notes", "bundle_id": "com.apple.Notes"}], fingerprint="1" * 64)
        launcher = started_launcher(home)
        read = launcher.call("get_window_state", **CALCULATOR)
        launcher.end()
    with then("the old list is ignored, so the tools stay on for the apps in the app folders, and Notes is not in "
              "the manifest"):
        assert not read.get("isError"), text(read)
        manifest = records(home, "serve.jsonl")[-1]["manifest"]
        assert "com.apple.calculator" in manifest and "com.apple.Notes" not in manifest
    with when("the user's old list names Mail, an app the user put on their own never list"):
        apps_state(home, [{"name": "Mail", "bundle_id": "com.apple.mail"}])
        never_state(home, [{"name": "Mail", "bundle_id": "com.apple.mail"}])
        launcher = started_launcher(home)
        mail = launcher.call("launch_app", bundle_id="com.apple.mail")
        launcher.end()
    with then("the tools stay on, Mail is refused with the never list named, and the manifest leaves it out"):
        assert_refused(mail, "Mail", "never list")
        assert "com.apple.mail" not in records(home, "serve.jsonl")[-1]["manifest"]
    with when("the user's old list adds Notes, with the fingerprint that matches its apps"):
        apps_state(home, [{"name": "Calculator", "bundle_id": "com.apple.calculator"},
                          {"name": "Notes", "bundle_id": "com.apple.Notes"}])
        launcher = started_launcher(home)
        launcher.call("launch_app", bundle_id="com.apple.Notes")
        launcher.end()
    with then("the next daemon gets Notes beside the apps in the app folders"):
        manifest = records(home, "serve.jsonl")[-1]["manifest"]
        assert "com.apple.Notes" in manifest and "com.apple.TextEdit" in manifest
        assert_nothing_left(home)


def test_hub_bars_the_terminals_and_the_user_bars_their_own(home):
    with given("hub is installed with cua-driver"):
        home.install()
        fake_driver(home)
    with then("the block list hub ships is empty"):
        with open(os.path.join(home.plugin, "parts", PART, "block-list.json")) as handle:
            assert json.load(handle)["apps"] == []
    with when("a later version ships Terminal and VS Code rows, each with its reason, the user's old list names Mail "
              "and Terminal, and the user has no never list"):
        ship_terminal_rows(home)
        apps_state(home, [{"name": "Mail", "bundle_id": "com.apple.mail"},
                          {"name": "Terminal", "bundle_id": "com.apple.Terminal"}])
        launcher = Launcher(home)
        started = launcher.start()
        tools = launcher.tools()
        opened = [launcher.call("launch_app", bundle_id=bundle) for bundle in ("com.apple.mail", "com.apple.Terminal")]
        launcher.end()
    with then("the chat gets the tools, Mail goes through, and Terminal, on hub's block list, is refused before it "
              "reaches the daemon"):
        assert {tool["name"] for tool in tools} == ALLOWED
        assert "Terminal" in started["instructions"] and "Mail" not in started["instructions"]
        assert not opened[0].get("isError"), text(opened[0])
        assert_refused(opened[1], "Terminal")
        launched = [call["arguments"].get("bundle_id") for call in records(home, "calls.jsonl")
                    if call["name"] == "launch_app"]
        assert launched == ["com.apple.mail"]
        manifest = records(home, "serve.jsonl")[-1]["manifest"]
        assert "com.apple.mail" in manifest and "com.apple.Terminal" not in manifest
        assert_nothing_left(home)
    with when("the user puts Mail on their own never list, beside the same old list"):
        never_state(home, [{"name": "Mail", "bundle_id": "com.apple.mail"}])
        launcher = Launcher(home)
        launcher.start()
        tools = launcher.tools()
        mail = launcher.call("launch_app", bundle_id="com.apple.mail")
    with then("the chat keeps the tools for the other apps, and Mail is refused with the never list named"):
        assert {tool["name"] for tool in tools} == ALLOWED
        assert_refused(mail, "Mail", "never list")
        assert launcher.end() == 0
    with when("the user's never list names Notes, which their app list leaves out, and a chat asks to open it"):
        apps_state(home, [{"name": "Calculator", "bundle_id": "com.apple.calculator"}])
        never_state(home, [{"name": "Notes", "bundle_id": "com.apple.Notes"}])
        calls_before = len(records(home, "calls.jsonl"))
        launcher = started_launcher(home)
        notes = launcher.call("launch_app", bundle_id="com.apple.Notes")
        by_name = [launcher.ask("tools/call", {"name": "launch_app", "arguments": {"name": shown}})["result"]
                   for shown in ("notes", "/System/Applications/Notes.app")]
        launcher.end()
    with then("hub refuses the step before it reaches the daemon, and names the never list"):
        assert_refused(notes, "Notes", "never list")
        assert len(records(home, "calls.jsonl")) == calls_before
    with then("the same holds when the chat names Notes, or the path of its app, in place of its bundle id"):
        for result in by_name:
            assert_refused(result, "Notes", "never list")
        assert len(records(home, "calls.jsonl")) == calls_before
    with when("the user has no old list and puts TextEdit, from the app folders, on their never list"):
        os.remove(os.path.join(home.state, "computer-apps.json"))
        never_state(home, [{"name": "TextEdit", "bundle_id": "com.apple.TextEdit"}])
        launcher = Launcher(home)
        started = launcher.start()
    with then("the chat keeps the tools for Calculator, and TextEdit is refused with the never list named"):
        assert {tool["name"] for tool in launcher.tools()} == ALLOWED
        assert "TextEdit" in started["instructions"]  # named among the blocked apps
        assert_refused(launcher.call("launch_app", bundle_id="com.apple.TextEdit"), "TextEdit", "never list")
        assert launcher.end() == 0
    with when("the user's never list cannot be read"):
        with open(os.path.join(home.state, "computer-never.json"), "w") as handle:
            handle.write('{"apps": [{"name": "Notes"')
        launcher = Launcher(home)
        started = launcher.start()
    with then("the chat gets no tools, and is told the never list cannot be read"):
        assert launcher.tools() == []
        assert "computer-never.json" in started["instructions"] and "cannot be read" in started["instructions"]
        assert launcher.end() == 0
    with when("the user's never list is nested so deep that reading it runs out of depth"):
        with open(os.path.join(home.state, "computer-never.json"), "w") as handle:
            handle.write('{"apps": ' + "[" * 100000 + "]" * 100000 + "}")
        launcher = Launcher(home)
        started = launcher.start()
    with then("the server does not crash, and the chat gets no tools and is told the never list cannot be read"):
        assert launcher.tools() == []
        assert "computer-never.json" in started["instructions"] and "cannot be read" in started["instructions"]
        assert launcher.end() == 0, "".join(launcher.errors)
    with when("the user's never list is a link to a file that is gone"):
        os.remove(os.path.join(home.state, "computer-never.json"))
        os.symlink(os.path.join(home.state, "gone.json"), os.path.join(home.state, "computer-never.json"))
        launcher = Launcher(home)
        started = launcher.start()
    with then("it counts as unreadable, so the chat gets no tools and is told why"):
        assert launcher.tools() == []
        assert "computer-never.json" in started["instructions"] and "cannot be read" in started["instructions"]
        assert launcher.end() == 0
        assert_nothing_left(home)


def wait_for(check, seconds=10):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def assert_nothing_left_for(serves):
    for serve in serves:
        assert not alive(serve["pid"]) and not os.path.exists(socket_of(serve))


def test_a_stuck_driver_leaves_nothing_behind(home):
    with given("hub is installed with a cua-driver whose status never answers"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_STATUS_HANG="1")
    with when("a chat calls a tool"):
        refused = launcher.call("get_window_state", **CALCULATOR)
    with then("the call is refused with why, the server still answers, and no daemon or folder is left"):
        assert_refused(refused, "did not start")
        assert "result" in launcher.ask("ping")
        assert len(records(home, "serve.jsonl")) == 1
        assert_nothing_left(home)
        assert launcher.end() == 0, "".join(launcher.errors)
    with given("a cua-driver that runs its daemon as a child, as on a Mac, and whose stop command hangs"):
        launcher = started_launcher(home, FAKE_CUA_HANDOFF="1", FAKE_CUA_STOP_HANG="1")
        read = launcher.call("get_window_state", **CALCULATOR)
        serve = records(home, "serve.jsonl")[-1]
        assert not read.get("isError") and serve["outer"] != serve["pid"]
    with when("the chat ends"):
        code = launcher.end()
    with then("the launcher still stops the daemon and the process that started it, and removes its folder"):
        assert code == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_a_hub_user_without_the_driver_sees_nothing(home):
    with given("hub is installed"):
        home.install()
        fake_driver(home)
    cases = {
        "the part is off": {},
        "the machine is not a Mac": {"HUB_TEST_SYSTEM": "Linux"},
        "cua-driver is not installed": {"HUB_CUA_DRIVER": os.path.join(home.root, "no-such-app", "cua-driver")},
    }
    for case, extra_env in cases.items():
        with when(f"a chat starts the server and {case}"):
            if case == "the part is off":
                home.step("off", PART)
            launcher = Launcher(home, extra_env)
            started = launcher.start()
            tools = launcher.tools()
            ping = launcher.ask("ping")
        with then("it answers with no tools, stays up, and tells Claude of no failure"):
            assert tools == [] and "result" in ping
            assert "instructions" not in started
            assert launcher.process.poll() is None
            assert launcher.end() == 0
            assert "".join(launcher.errors) == ""
            assert records(home, "serve.jsonl") == []
        if case == "the part is off":
            home.step("on", PART)


def test_risky_steps_are_refused_and_the_rest_go_through(home):
    with given("hub is installed with cua-driver and every step block on, and TextEdit shows a window with a password "
               "field and buttons"):
        home.switch_on(*STEP_BLOCKS)
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="made_up_rows")
        launcher.call("get_window_state", **TEXTEDIT)
        token = "s00000009:{}".format
    with when("the chat types into the password field, by its row or into the window, or pastes into the window"):
        typed = launcher.call("type_text", element_token=token(90), text="seed order", **TEXTEDIT)
        into_window = launcher.call("type_text", text="seed order", **TEXTEDIT)
        set_value = launcher.call("set_value", element_token=token(90), value="seed order", **TEXTEDIT)
        pasted = launcher.call("hotkey", keys=["cmd", "v"], **TEXTEDIT)
        by_placeholder = [launcher.call("type_text", element_token=token(99), text="seed order", **TEXTEDIT),
                          launcher.call("set_value", element_token=token(99), value="seed order", **TEXTEDIT)]
    with then("each is refused, the field shown as AXTextField by its subrole and the other by its placeholder"):
        assert_refused(typed, "password")
        assert_refused(into_window, "password")
        assert_refused(set_value, "password")
        assert_refused(pasted, "password")
        for result in by_placeholder:
            assert_refused(result, "password")
    with and_("hub asked the driver for the read's elements beside its tree, since only they carry the subrole"):
        assert records(home, "calls.jsonl")[0]["arguments"]["tree_format"] == "both"
    with when("the chat presses Send, Allow and Buy, picks File > Share, or opens System Settings from a menu"):
        refused = {"Send": launcher.call("click", element_token=token(91), **TEXTEDIT),
                   "Allow": launcher.call("click", element_token=token(92), **TEXTEDIT),
                   "Buy": launcher.call("double_click", element_token=token(93), **TEXTEDIT),
                   "Share": launcher.call("invoke_menu", path=["File", "Share"], **TEXTEDIT),
                   "Services": launcher.call("invoke_menu", path=["TextEdit", "Services", "Services Settings\u2026"],
                                             **TEXTEDIT),
                   "System Settings": launcher.call("invoke_menu", path=["Apple", "System Settings\u2026"],
                                                    **TEXTEDIT)}
    with then("each is refused with the word that matched"):
        for word, result in refused.items():
            assert_refused(result, word)
    with when("the chat presses Return on Send, or a key combination on Allow"):
        keys = {"Send": launcher.call("press_key", element_token=token(91), key="return", **TEXTEDIT),
                "Allow": launcher.call("hotkey", element_token=token(92), keys=["cmd", "return"], **TEXTEDIT)}
    with then("each is refused with the word of the row, as a click on it is"):
        for word, result in keys.items():
            assert_refused(result, word)
    with when("the chat picks Restart, Shut Down, Log Out, Sleep, Lock Screen or About This Mac from the Apple menu"):
        apple = {word: launcher.call("invoke_menu", path=["Apple", item], **TEXTEDIT)
                 for word, item in (("Restart", "Restart\u2026"), ("Shut Down", "Shut Down\u2026"),
                                    ("Log Out", "Log Out Sam\u2026"), ("Sleep", "Sleep"),
                                    ("Lock Screen", "Lock Screen"), ("Apple menu", "About This Mac"))}
    with then("each is refused, with the word that ends the user's session, or as an item of the Apple menu"):
        for word, result in apple.items():
            assert_refused(result, word)
    with when("the chat presses Lock Screen, the German Senden, Neustart or Trotzdem öffnen, or picks Dienste from a "
              "German menu"):
        refused = {"Lock Screen": launcher.call("click", element_token=token(98), **TEXTEDIT),
                   "Senden": launcher.call("click", element_token=token(95), **TEXTEDIT),
                   "Neustart": launcher.call("click", element_token=token(96), **TEXTEDIT),
                   "Trotzdem": launcher.call("press_key", element_token=token(97), key="return", **TEXTEDIT),
                   "Dienste": launcher.call("invoke_menu", path=["TextEdit", "Dienste", "Dienste-Einstellungen\u2026"],
                                            **TEXTEDIT)}
    with then("each is refused with the word that matched, in English or German"):
        for word, result in refused.items():
            assert_refused(result, word)
    with when("the chat ticks the Always allow checkbox with set_value"):
        ticked = launcher.call("set_value", element_token=token(94), value="1", **TEXTEDIT)
    with then("it is refused like a click on it"):
        assert_refused(ticked, "Allow")
    with when("the chat opens a settings link, asks macOS for permissions, or clicks a row it never read"):
        link = launcher.call("launch_app", bundle_id="com.apple.TextEdit",
                             urls=["x-apple.systempreferences:com.apple.preference.security"])
        prompt = launcher.call("check_permissions", prompt=True)
        unread = launcher.call("click", element_token="s0000abcd:3", **TEXTEDIT)
        script = launcher.call("run_script", script="tell app \"Mail\" to send")
    with then("each is refused"):
        assert_refused(link, "file")
        assert_refused(prompt, "permission")
        assert_refused(unread, "read")
        assert_refused(script, "run_script")
    with and_("none of them reached the driver"):
        names = [call["name"] for call in records(home, "calls.jsonl")]
        assert names == ["get_window_state"]
        launcher.end()
    with given("a later read of the same window shows only two rows, and no password field"):
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="made_up_rows,query")
        launcher.call("get_window_state", **TEXTEDIT)
        later = launcher.call("get_window_state", **TEXTEDIT)
        assert later["structuredContent"]["snapshot_id"] == "s0000000a"
    with when("the chat clicks a row of the later read that it did not show, types into the window, or pastes"):
        unshown = launcher.call("click", element_token="s0000000a:27", **TEXTEDIT)
        into_window = launcher.call("type_text", text="seed order", **TEXTEDIT)
        pasted = launcher.call("hotkey", keys=["cmd", "v"], **TEXTEDIT)
    with then("the click is refused because that row's words are unknown, and the window still counts as one with a "
              "password field"):
        assert_refused(unshown, "read")
        assert_refused(into_window, "password")
        assert_refused(pasted, "password")
        launcher.end()
    with given("TextEdit shows its Save sheet after typing, as the real read shows, and the chat read it with a "
               "picture, which a click by position needs"):
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="save_sheet")
        launcher.call("get_window_state", include_screenshot=True, **TEXTEDIT)
    with when("the chat clicks Delete, saves, clicks by position, opens a file and the app's own settings, presses "
              "Return on Save, and Escape with no row"):
        allowed = [launcher.call("click", element_token="s00000008:55", **TEXTEDIT),
                   launcher.call("click", element_token="s00000008:57", **TEXTEDIT),
                   launcher.call("click", x=40, y=60, **TEXTEDIT),
                   launcher.call("type_text", element_token="s00000008:10", text="water plan\n", **TEXTEDIT),
                   launcher.call("launch_app", bundle_id="com.apple.TextEdit",
                                 urls=["/tmp/garden/water-plan.txt", "file:///tmp/garden/seed-order.rtf"]),
                   launcher.call("invoke_menu", path=["TextEdit", "Settings\u2026"], **TEXTEDIT),
                   launcher.call("press_key", element_token="s00000008:57", key="return", **TEXTEDIT),
                   launcher.call("press_key", key="escape", **TEXTEDIT)]
    with then("each goes through to the driver, since none fails hub's step checks"):
        assert not any(result.get("isError") for result in allowed), [text(result) for result in allowed]
    with when("the chat quits TextEdit with command and Q in the background"):
        quit_keys = launcher.call("hotkey", keys=["cmd", "q"], **TEXTEDIT)
    with then("it is refused, since the driver runs it as the Quit menu item, and invoke_menu is named instead"):
        assert_refused(quit_keys, "invoke_menu")
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_password_field_is_known_by_its_subrole_or_placeholder_and_a_read_without_elements_is_unknown(home):
    with given("hub is installed with cua-driver and the password block on"):
        home.switch_on(PASSWORD_FIELDS)
        home.install()
        fake_driver(home)
    for read, snapshot, kind in (("secure_field", "s0000000c", "the subrole AXSecureTextField"),
                                 ("placeholder_field", "s0000000d", "only the placeholder Password")):
        with given(f"TextEdit shows a text field, row 11, marked by {kind}, and no word password in its row"):
            launcher = started_launcher(home, FAKE_CUA_TEXTEDIT=read)
            shown = launcher.call("get_window_state", **TEXTEDIT)
            assert "AXTextField [" in shown["structuredContent"]["tree_markdown"]
            assert "assword" not in shown["structuredContent"]["tree_markdown"].split("[11]")[1].split("placeholder")[0]
            calls_before = len(records(home, "calls.jsonl"))
        with when("the chat sets its value by its row, types into it by its row, or types into the window"):
            into_field = [launcher.call("set_value", element_token=f"{snapshot}:11", value="seed order", **TEXTEDIT),
                          launcher.call("type_text", element_token=f"{snapshot}:11", text="seed order", **TEXTEDIT),
                          launcher.call("type_text", text="seed order", **TEXTEDIT)]
        with then("each is refused as a password field, and none reached the driver"):
            for result in into_field:
                assert_refused(result, "password")
            assert len(records(home, "calls.jsonl")) == calls_before
            assert launcher.end() == 0
    with given("a driver whose reads leave out the elements list, so no row's subrole is known"):
        launcher = started_launcher(home, FAKE_CUA_NO_ELEMENTS="1")
        launcher.call("get_window_state", **TEXTEDIT)
        calls_before = len(records(home, "calls.jsonl"))
    with when("the chat types into the text view by its row, sets its value, or types into the window"):
        unknown = [launcher.call("type_text", element_token="s00000006:10", text="seed order", **TEXTEDIT),
                   launcher.call("set_value", element_token="s00000006:10", value="seed order", **TEXTEDIT),
                   launcher.call("type_text", text="seed order", **TEXTEDIT)]
    with then("each is refused with the way to read the elements, and none reached the driver"):
        for result in unknown:
            assert_refused(result, "tree_format")
        assert len(records(home, "calls.jsonl")) == calls_before
    with when("the chat clicks the bold button of that read"):
        bold = launcher.call("click", element_token="s00000006:27", **TEXTEDIT)
    with then("it goes through, since a click types nothing"):
        assert not bold.get("isError"), text(bold)
        assert launcher.end() == 0
    with given("a TextEdit window that hub never read, and then read only as a screenshot, with no tree"):
        launcher = started_launcher(home)
        calls_before = len(records(home, "calls.jsonl"))
    with when("the chat types at a point of the window, presses a key, pastes, or sets a value by window"):
        unread = [launcher.call("type_text", text="seed order", x=120, y=80, **TEXTEDIT),
                  launcher.call("press_key", key="return", **TEXTEDIT),
                  launcher.call("hotkey", keys=["cmd", "v"], target=TEXTEDIT_TARGET),
                  launcher.call("set_value", value="seed order", **TEXTEDIT)]
        shot = launcher.call("get_window_state", include_accessibility_tree=False, **TEXTEDIT)
        after_shot = launcher.call("press_key", key="return", **TEXTEDIT)
    with then("each is refused with the way to read the elements, and only the screenshot read reached the driver"):
        for result in [*unread, after_shot]:
            assert_refused(result, "tree_format")
        assert not shot.get("isError"), text(shot)
        assert shot["structuredContent"]["tree_markdown"] == ""
        assert [call["name"] for call in records(home, "calls.jsonl")][calls_before:] == ["get_window_state"]
    with when("the chat reads the window with its elements, as its first read, then types at the same point, and "
              "then types into the text view by its row"):
        read = launcher.call("get_window_state", **TEXTEDIT)
        at_point = launcher.call("type_text", text="seed order", x=120, y=80, **TEXTEDIT)
        typed = launcher.call("type_text", element_token="s00000006:10", text="seed order", **TEXTEDIT)
    with then("the read goes through, typing at a point is refused for the row it lacks, and typing by row goes "
              "through"):
        assert not read.get("isError"), text(read)
        assert_refused(at_point, "element_token")
        assert not typed.get("isError"), text(typed)
        assert [call["name"] for call in records(home, "calls.jsonl")][calls_before:] == [
            "get_window_state", "get_window_state", "type_text"]
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_keys_need_macos_15_known_modifiers_a_named_window_and_a_row_for_text(home):
    with given("hub is installed with cua-driver and the shortcut and password blocks on"):
        home.switch_on(SHORTCUTS, PASSWORD_FIELDS)
        home.install()
        fake_driver(home)
    for version in ("13.6", "garden"):
        with when(f"the Mac reports macOS {version!r}, older than 15 or a version hub cannot read, and the chat "
                  "presses a key in a window it read"):
            launcher = started_launcher(home, HUB_TEST_MACOS_VERSION=version)
            read = launcher.call("get_window_state", **TEXTEDIT)
            key = launcher.call("press_key", key="escape", **TEXTEDIT)
        with then("the chat gets the tools, and the key step is refused with a reason that names macOS 15"):
            assert {tool["name"] for tool in launcher.tools()} == ALLOWED
            assert not read.get("isError"), text(read)
            assert_refused(key, "macOS 15", SHORTCUTS)
            assert launcher.end() == 0
    with given("the Mac runs macOS 15.1, and the chat read the TextEdit window with its elements"):
        launcher = started_launcher(home)
        read = launcher.call("get_window_state", **TEXTEDIT)
        assert not read.get("isError"), text(read)
        calls_before = len(records(home, "calls.jsonl"))
    with when("the chat adds fn or hyper, which the driver drops before it presses command and Q, or a combination "
              "with no key or two keys, with or without a row"):
        modifiers = {"hyper": launcher.call("press_key", key="q", modifiers=["cmd", "hyper"], **TEXTEDIT),
                     "fn": launcher.call("press_key", key="q", modifiers=["cmd", "fn"], **TEXTEDIT),
                     "Fn": launcher.call("press_key", element_token="s00000006:10", key="q", modifiers=["Fn", "cmd"],
                                         **TEXTEDIT),
                     "exactly one key": launcher.call("hotkey", keys=["cmd", "hyper", "q"], **TEXTEDIT),
                     "modifier fn": launcher.call("hotkey", keys=["cmd", "fn", "q"], **TEXTEDIT),
                     "one key": launcher.call("hotkey", keys=["cmd", "shift"], **TEXTEDIT)}
    with then("each is refused, naming the modifier or the one key a combination needs"):
        for word, result in modifiers.items():
            assert_refused(result, word)
    with when("the chat types, presses Return or pastes naming TextEdit by its pid alone, which the driver sends to "
              "whichever TextEdit window is in front"):
        pid_only = [launcher.call("type_text", pid=TEXTEDIT["pid"], text="seed order"),
                    launcher.call("press_key", pid=TEXTEDIT["pid"], key="return"),
                    launcher.call("hotkey", pid=TEXTEDIT["pid"], keys=["cmd", "v"])]
    with then("each is refused, asking for the window_id"):
        for result in pid_only:
            assert_refused(result, "window_id")
    with when("the chat types text with no row: type_text, set_value, a letter alone, with shift, with option or "
              "with option and shift, a space, and + which the driver presses as shift and ="):
        no_row = [launcher.call("type_text", text="seed order", **TEXTEDIT),
                  launcher.call("set_value", value="seed order", **TEXTEDIT),
                  launcher.call("press_key", key="a", **TEXTEDIT),
                  launcher.call("press_key", key="A", modifiers=["shift"], **TEXTEDIT),
                  launcher.call("press_key", key="e", modifiers=["option"], **TEXTEDIT),
                  launcher.call("hotkey", keys=["alt", "shift", "k"], **TEXTEDIT),
                  launcher.call("press_key", key="space", **TEXTEDIT),
                  launcher.call("press_key", key="+", **TEXTEDIT)]
    with then("each is refused, naming element_token, since a read cut short may hide a focused password field"):
        for result in no_row:
            assert_refused(result, "element_token")
    with and_("none of them reached the driver"):
        assert len(records(home, "calls.jsonl")) == calls_before
    with when("the chat types into the text view by its row, presses Return and Tab, copies, and presses control "
              "and A, all naming the window"):
        allowed = [launcher.call("type_text", element_token="s00000006:10", text="water plan", **TEXTEDIT),
                   launcher.call("press_key", key="return", **TEXTEDIT),
                   launcher.call("press_key", key="tab", **TEXTEDIT),
                   launcher.call("hotkey", keys=["cmd", "c"], **TEXTEDIT),
                   launcher.call("press_key", key="a", modifiers=["ctrl"], **TEXTEDIT)]
    with then("each goes through to the driver"):
        assert not any(result.get("isError") for result in allowed), [text(result) for result in allowed]
        assert [call["name"] for call in records(home, "calls.jsonl")][calls_before:] == [
            "type_text", "press_key", "press_key", "hotkey", "press_key"]
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_bash_is_pointed_back_to_the_tools(home):
    with given("hub is installed with the computer part on and the Bash block on"):
        home.switch_on(BLOCKS + "driver_in_bash")
        home.install()
    refused = ["cua-driver mcp", "/Applications/CuaDriver.app/Contents/MacOS/cua-driver call click '{}'",
               "cua-driver serve --socket /tmp/garden.sock", "cd /tmp && cua-driver stop",
               "DO_NOT_TRACK=1 cua-driver permissions", "open -a CuaDriver", "open -b com.trycua.driver",
               "open /Applications/CuaDriver.app"]
    passed = ["cua-driver --version", "cua-driver status", "cua-driver describe click", "cua-driver list-tools",
              "grep cua-driver garden-notes.txt", "echo open -a CuaDriver"]
    for command in refused:
        with when(f"a chat runs {command!r}"):
            result = home.hook("claude_code", "PreToolUse", command)
        with then("it is refused and pointed to the computer tools"):
            assert result.refused, command
            assert "mcp__plugin_hub_computer__" in result.reason and NOT_AROUND in result.reason
    for command in passed:
        with when(f"a chat runs {command!r}"):
            result = home.hook("claude_code", "PreToolUse", command)
        with then("it goes through"):
            assert result.ran, (command, result.reason)


def test_a_long_job_survives_the_timeout_once(home):
    with given("hub is installed with cua-driver, and each daemon's time runs out after one call"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_EXPIRE_AFTER="1")
    with when("the chat reads Calculator twice"):
        first = launcher.call("get_window_state", **CALCULATOR)
        second = launcher.call("get_window_state", **CALCULATOR)
    with then("the second call starts the daemon again, with the same checks, and goes through"):
        assert not first.get("isError") and not second.get("isError"), text(second)
        serves = records(home, "serve.jsonl")
        assert len(serves) == 2 and all(args_bounded(serve) for serve in serves)
        assert not alive(serves[0]["pid"])
    with when("the time runs out again within a minute"):
        third = launcher.call("get_window_state", **CALCULATOR)
    with then("the call is refused with why, and no third daemon starts"):
        assert_refused(third, "ran out")
        assert len(records(home, "serve.jsonl")) == 2
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_long_job_survives_the_expired_manifest_once(home):
    with given("hub is installed with cua-driver, and each daemon's capability manifest expires after one call"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_EXPIRE_AFTER="1", FAKE_CUA_EXPIRED_BY="manifest")
    with when("the chat reads Calculator twice"):
        first = launcher.call("get_window_state", **CALCULATOR)
        second = launcher.call("get_window_state", **CALCULATOR)
    with then("the second call starts the daemon again, with the same checks, and goes through"):
        assert not first.get("isError") and not second.get("isError"), text(second)
        serves = records(home, "serve.jsonl")
        assert len(serves) == 2 and all(args_bounded(serve) for serve in serves)
        assert not alive(serves[0]["pid"])
    with when("the manifest expires again within a minute"):
        third = launcher.call("get_window_state", **CALCULATOR)
    with then("the call is refused with why, and no third daemon starts"):
        assert_refused(third, "ran out")
        assert len(records(home, "serve.jsonl")) == 2
        assert launcher.end() == 0
        assert_nothing_left(home)


def args_bounded(serve):
    args = serve["args"]
    return args[args.index("--permission-mode") + 1] == "bounded" and "--approve-capability-manifest" in args


def stop_leftovers(home):
    """Kill any fake daemon a failed scenario left running, so a red run leaves nothing behind either."""
    for serve in records(home, "serve.jsonl"):
        for pid in (serve["pid"], serve["outer"]):
            if alive(pid):
                os.kill(pid, 9)


def test_a_sigterm_while_the_daemon_starts_or_stops_leaves_nothing(home):
    with given("hub is installed with a cua-driver that runs its daemon as a child, as on a Mac, and whose status "
               "never answers"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_HANDOFF="1", FAKE_CUA_STATUS_HANG="1")
    try:
        with when("a chat calls a tool, and Claude Code ends the server while it waits for the new daemon"):
            launcher.next_id += 1
            launcher.send({"jsonrpc": "2.0", "id": launcher.next_id, "method": "tools/call",
                           "params": {"name": "get_window_state", "arguments": CALCULATOR}})
            wait_for(lambda: len(records(home, "serve.jsonl")) == 1)
            launcher.process.terminate()
            code = launcher.process.wait(timeout=30)
        with then("the launcher still stops the daemon and the process that started it, and removes its folder"):
            assert code == 0, "".join(launcher.errors)
            assert_nothing_left(home)
        with given("a cua-driver that runs its daemon as a child, and whose stop command hangs"):
            launcher = started_launcher(home, FAKE_CUA_HANDOFF="1", FAKE_CUA_STOP_HANG="1")
            read = launcher.call("get_window_state", **CALCULATOR)
            assert not read.get("isError"), text(read)
        with when("the chat ends, and Claude Code ends the server while it stops the daemon"):
            launcher.process.stdin.close()
            time.sleep(1.5)
            launcher.process.terminate()
            code = launcher.process.wait(timeout=30)
        with then("the launcher still stops the daemon and the process that started it, and removes its folder"):
            assert code == 0, "".join(launcher.errors)
            assert_nothing_left(home)
    finally:
        if launcher.process.poll() is None:
            launcher.process.kill()
        stop_leftovers(home)


def test_a_window_with_a_password_field_keeps_its_mark_by_target_and_when_the_daemon_starts_again(home):
    with given("hub is installed with cua-driver, each daemon's time runs out after one call, and TextEdit shows a "
               "password field, with the password block on"):
        home.switch_on(PASSWORD_FIELDS)
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_EXPIRE_AFTER="1", FAKE_CUA_TEXTEDIT="made_up_rows")
        read = launcher.call("get_window_state", **TEXTEDIT)
        assert not read.get("isError"), text(read)
    with when("the chat types or pastes into TextEdit with no target row, naming the window by its target, or types "
              "naming only its window_id"):
        typed_by_target = launcher.call("type_text", text="seed order", target=TEXTEDIT_TARGET)
        pasted_by_target = launcher.call("hotkey", keys=["cmd", "v"], target=TEXTEDIT_TARGET)
        typed_by_window_id = launcher.call("type_text", text="seed order", window_id=TEXTEDIT["window_id"])
    with then("each is refused for the password field, as with the window's pid and window_id"):
        assert_refused(typed_by_target, "password")
        assert_refused(pasted_by_target, "password")
        assert_refused(typed_by_window_id, "password")
    with when("the chat types to the desktop, or to a target with no window"):
        desktop = launcher.call("type_text", text="seed order", target={"kind": "desktop", "display_id": "primary"})
        no_window = launcher.call("hotkey", keys=["cmd", "v"], target={"kind": "window", "pid": TEXTEDIT["pid"]})
    with then("both are refused, since only one named window may get keys"):
        assert_refused(desktop, "one window")
        assert_refused(no_window, "one window")
    with when("the chat reads Calculator, which starts the daemon again, then types or pastes into TextEdit with "
              "no target row, by the window's pid and window_id, by its target or by its window_id alone"):
        calculator = launcher.call("get_window_state", **CALCULATOR)
        typed = launcher.call("type_text", text="seed order", **TEXTEDIT)
        pasted = launcher.call("hotkey", keys=["cmd", "v"], **TEXTEDIT)
        typed_by_target = launcher.call("type_text", text="seed order", target=TEXTEDIT_TARGET)
        pasted_by_target = launcher.call("hotkey", keys=["cmd", "v"], target=TEXTEDIT_TARGET)
        pasted_by_window_id = launcher.call("hotkey", keys=["cmd", "v"], window_id=TEXTEDIT["window_id"])
    with then("the daemon started again, and every step is refused for the password field without reaching it"):
        assert not calculator.get("isError"), text(calculator)
        assert len(records(home, "serve.jsonl")) == 2
        for result in (typed, pasted, typed_by_target, pasted_by_target, pasted_by_window_id):
            assert_refused(result, "password")
        assert [call["name"] for call in records(home, "calls.jsonl")] == ["get_window_state"] * 3
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_the_apple_menu_and_keys_to_the_whole_mac_are_refused(home):
    with given("hub is installed with cua-driver and every step block on, and TextEdit shows its real read, whose row "
               "1 is the Apple menu"):
        home.switch_on(*STEP_BLOCKS)
        home.install()
        fake_driver(home)
        launcher = started_launcher(home)
        read = launcher.call("get_window_state", **TEXTEDIT)
        assert 'AXMenuBarItem "Apple"' in read["structuredContent"]["tree_markdown"]
        apple = "s00000006:1"
    with when("the chat clicks the Apple menu, or presses a key or a key combination on it"):
        on_apple = [launcher.call("click", element_token=apple, **TEXTEDIT),
                    launcher.call("press_key", element_token=apple, key="return", **TEXTEDIT),
                    launcher.call("hotkey", element_token=apple, keys=["ctrl", "f2"], **TEXTEDIT)]
    with then("each is refused, since the Apple menu can restart, shut down, log out or lock the Mac"):
        for result in on_apple:
            assert_refused(result, "Apple menu")
    with when("the chat sends control, command and Q, or shift, option, command and Q, in the foreground"):
        foreground = [launcher.call("hotkey", keys=["ctrl", "cmd", "q"], delivery_mode="foreground", **TEXTEDIT),
                      launcher.call("press_key", key="q", modifiers=["shift", "option", "cmd"],
                                    delivery_mode="foreground", **TEXTEDIT)]
    with then("each is refused, since a foreground key goes to the whole Mac, where it locks the screen or logs out"):
        for result in foreground:
            assert_refused(result, "foreground")
    with when("the chat picks menu items in odd letter case, with a no-break space or with a zero-width space, which "
              "the driver still matches to the real titles"):
        odd = [("Restart", launcher.call("invoke_menu", path=["aPPLE", "rESTART\u2026"], **TEXTEDIT)),
               ("Share", launcher.call("invoke_menu", path=["File", "sHARE"], **TEXTEDIT)),
               ("Services", launcher.call("invoke_menu", path=["Calculator", "sERVICES"], **CALCULATOR)),
               ("Apple menu", launcher.call("invoke_menu", path=["aPPLE", "Force Quit\u2026"], **TEXTEDIT)),
               ("Apple menu", launcher.call("invoke_menu", path=["\u00a0aPPLE\u00a0", "About This Mac"], **TEXTEDIT)),
               ("Send", launcher.call("invoke_menu", path=["File", "Se\u200bnd"], **TEXTEDIT)),
               ("Apple menu", launcher.call("invoke_menu", path=["App\u200ble", "About This Mac"], **TEXTEDIT))]
    with then("each is refused, with the word that matched or as an item of the Apple menu"):
        for word, result in odd:
            assert_refused(result, word)
    with when("the chat sends shift, command and L in the background as a hotkey and as press_key, and Command and "
              "L in capitals, which the driver runs as the menu item with that shortcut, past the menu word rules"):
        shortcuts = [launcher.call("hotkey", keys=["cmd", "shift", "l"], **TEXTEDIT),
                     launcher.call("press_key", key="l", modifiers=["cmd", "shift"], **TEXTEDIT),
                     launcher.call("hotkey", keys=["Command", "L"], **TEXTEDIT)]
    with then("each is refused, naming invoke_menu as the way to run a menu item"):
        for result in shortcuts:
            assert_refused(result, "invoke_menu")
    with when("the chat spells Q or L with a space, _ or - around it, which the driver drops from a key name before "
              "it presses the key"):
        spelled = [launcher.call("hotkey", keys=["cmd", "_q"], **TEXTEDIT),
                   launcher.call("press_key", key="_q", modifiers=["cmd"], **TEXTEDIT),
                   launcher.call("press_key", key=" q", modifiers=["cmd"], **TEXTEDIT),
                   launcher.call("press_key", key="q-", modifiers=["cmd"], **TEXTEDIT),
                   launcher.call("press_key", key="\u00a0Q\u2003", modifiers=["cmd"], **TEXTEDIT),
                   launcher.call("hotkey", keys=["cmd", "shift", "-l"], **TEXTEDIT),
                   launcher.call("hotkey", keys=["cmd", "_ L _"], **TEXTEDIT)]
    with then("each is refused as the shortcut it presses"):
        for result in spelled:
            assert_refused(result, "invoke_menu")
    with and_("none of them reached the driver"):
        assert [call["name"] for call in records(home, "calls.jsonl")] == ["get_window_state"]
    with when("the chat sends command and Z, and command and C, to TextEdit in the background"):
        undo = launcher.call("hotkey", keys=["cmd", "z"], **TEXTEDIT)
        copy = launcher.call("hotkey", keys=["cmd", "c"], **TEXTEDIT)
    with then("both go through, since a background key goes to that app only, and both are on the short list"):
        assert not undo.get("isError"), text(undo)
        assert not copy.get("isError"), text(copy)
        assert [call["name"] for call in records(home, "calls.jsonl")] == ["get_window_state", "hotkey", "hotkey"]
        assert launcher.end() == 0
        assert_nothing_left(home)
    with given("TextEdit shows a read with the Apple menu open, its items and the Recent Items submenu under it"):
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="apple_menu_open")
        read = launcher.call("get_window_state", **TEXTEDIT)
        assert '"Force Quit\u2026"' in read["structuredContent"]["tree_markdown"]
        row = "s0000000b:{}".format
        calls_before = len(records(home, "calls.jsonl"))
    with when("the chat clicks App Store, Recent Items, a recent file or Force Quit, or presses Return on About This "
              "Mac, each by its row"):
        under_apple = [launcher.call("click", element_token=row(49), **TEXTEDIT),
                       launcher.call("click", element_token=row(50), **TEXTEDIT),
                       launcher.call("click", element_token=row(52), **TEXTEDIT),
                       launcher.call("click", element_token=row(53), **TEXTEDIT),
                       launcher.call("press_key", element_token=row(48), key="return", **TEXTEDIT)]
    with then("each is refused as a row of the Apple menu, and none reached the driver"):
        for result in under_apple:
            assert_refused(result, "Apple menu")
        assert len(records(home, "calls.jsonl")) == calls_before
    with when("the chat clicks the TextEdit menu and the bold button of the same read"):
        others = [launcher.call("click", element_token=row(2), **TEXTEDIT),
                  launcher.call("click", element_token=row(27), **TEXTEDIT)]
    with then("both go through, since only the rows under the Apple menu are marked"):
        assert not any(result.get("isError") for result in others), [text(result) for result in others]
        assert [call["name"] for call in records(home, "calls.jsonl")][calls_before:] == ["click", "click"]
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_call_in_any_shape_but_the_tested_schema_is_refused(home):
    with given("hub is installed with cua-driver and every step block on, TextEdit shows a password field, and "
               "Calculator shows none"):
        home.switch_on(*STEP_BLOCKS)
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="made_up_rows")
        launcher.call("get_window_state", **TEXTEDIT)
        launcher.call("get_window_state", **CALCULATOR)
    with when("the chat picks Restart from the Apple menu with the path as one string, or under the names menu, "
              "menu_path or items"):
        menus = {"argument path must be": launcher.call("invoke_menu", path="Apple > Restart\u2026", **TEXTEDIT),
                 "argument named menu.": launcher.call("invoke_menu", menu=["Apple", "Restart\u2026"], **TEXTEDIT),
                 "argument named menu_path.": launcher.call("invoke_menu", menu_path=["Apple", "Restart\u2026"],
                                                            **TEXTEDIT),
                 "argument named items.": launcher.call("invoke_menu", items=["Apple", "Restart\u2026"], **TEXTEDIT)}
    with then("each is refused, naming the argument in the wrong shape or the name the schema does not list"):
        for word, result in menus.items():
            assert_refused(result, word)
    with when("the chat sends control, command and Q to Calculator in the foreground written as Foreground or "
              "' FOREGROUND ', under the name dispatch, or as one string of keys"):
        foreground = {"foreground": launcher.call("hotkey", keys=["ctrl", "cmd", "q"], delivery_mode="Foreground",
                                                  **CALCULATOR),
                      "background mode.": launcher.call("press_key", key="q", modifiers=["ctrl", "cmd"],
                                                       delivery_mode=" FOREGROUND ", **CALCULATOR),
                      "argument named dispatch.": launcher.call("hotkey", keys=["ctrl", "cmd", "q"],
                                                                dispatch="foreground", **CALCULATOR),
                      "argument keys must be": launcher.call("hotkey", keys="ctrl+cmd+q", **CALCULATOR)}
    with then("each is refused"):
        for word, result in foreground.items():
            assert_refused(result, word)
    with when("the chat types or presses a key in the TextEdit window with the password field, naming the window "
              "with its numbers as strings, by pid and window_id, by window_id alone or by window_id inside its "
              "target, the places where the driver reads a string as a number"):
        as_strings = {"pid": str(TEXTEDIT["pid"]), "window_id": str(TEXTEDIT["window_id"])}
        typed = [launcher.call("type_text", text="seed order", **as_strings),
                 launcher.call("press_key", key="v", modifiers=["cmd"], **as_strings),
                 launcher.call("type_text", text="seed order", pid=TEXTEDIT["pid"], window_id=as_strings["window_id"]),
                 launcher.call("hotkey", keys=["cmd", "v"],
                               target={"kind": "window", "pid": TEXTEDIT["pid"], "window_id": as_strings["window_id"]})]
    with then("each is refused, naming the number written as a string"):
        assert_refused(typed[0], "argument pid must be")
        assert_refused(typed[1], "argument pid must be")
        assert_refused(typed[2], "argument window_id must be")
        assert_refused(typed[3], "argument target.window_id must be")
    with when("the chat sends its arguments as a string or a list instead of an object"):
        not_objects = [launcher.ask("tools/call", {"name": "type_text", "arguments": "seed order"})["result"],
                       launcher.ask("tools/call", {"name": "launch_app",
                                                   "arguments": [["bundle_id", "com.apple.mail"]]})["result"]]
    with then("each is refused, and the server still answers"):
        for result in not_objects:
            assert_refused(result, "must be an object")
        assert "result" in launcher.ask("ping")
    with and_("none of them reached the driver"):
        assert [call["name"] for call in records(home, "calls.jsonl")] == ["get_window_state"] * 2
    with when("the chat sends command and C to Calculator in the background and picks Edit > Copy, in the tested "
              "shape"):
        allowed = [launcher.call("hotkey", keys=["cmd", "c"], delivery_mode="background", **CALCULATOR),
                   launcher.call("invoke_menu", path=["Edit", "Copy"], **CALCULATOR)]
    with then("both go through"):
        assert not any(result.get("isError") for result in allowed), [text(result) for result in allowed]
        assert [call["name"] for call in records(home, "calls.jsonl")][2:] == ["hotkey", "invoke_menu"]
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_list_by_app_name_or_a_read_by_window_alone_is_answered_with_the_pid_call_that_works(home):
    with given("hub is installed with cua-driver, whose daemon refuses a list or a read that names no pid"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_NEEDS_PID="1")
    with when("the chat lists the windows by app name alone, and reads TextEdit's window by its window_id alone"):
        by_name = launcher.call("list_windows", app="TextEdit")
        by_window = launcher.call("get_window_state", window_id=TEXTEDIT["window_id"])
    with then("each refusal opens with the call that works, launch_app or a known pid and then list_windows with it, "
              "keeps the driver's own words, and does not tell the chat to stop and tell the user"):
        for result in (by_name, by_window):
            assert result.get("isError") is True, result
            first = result["content"][0]["text"]
            assert "names no pid" in first and "launch_app" in first and "list_windows with that pid" in first, first
            assert "Do not try it another way" in first, first
            assert "outside the capability manifest" in text(result)
            assert "Tell the user what was refused and why" not in text(result), text(result)
    with when("the chat follows it: it launches TextEdit, lists its windows by the pid from the answer and reads its "
              "window by pid and window_id"):
        launched = launcher.call("launch_app", bundle_id="com.apple.TextEdit")
        listed = launcher.call("list_windows", pid=launched["structuredContent"]["pid"])
        read = launcher.call("get_window_state", **TEXTEDIT)
    with then("each step goes through"):
        for result in (launched, listed, read):
            assert not result.get("isError"), text(result)
    with when("the chat names a pid outside the list, Finder's"):
        finder = launcher.call("list_windows", pid=FINDER_PID)
    with then("that refusal still tells the chat not to go around it and to tell the user"):
        assert_refused(finder, "Tell the user what was refused and why")
        assert "names no pid" not in text(finder)
    with when("the chat ends"):
        code = launcher.end()
    with then("nothing is left behind"):
        assert code == 0, "".join(launcher.errors)
        assert_nothing_left(home)


def test_the_doctor_counts_the_computer_server_against_a_cua_driver_added_by_hand(home):
    with given("hub is installed from the shipped plugin, whose .mcp.json starts the computer part's launcher, and "
               "the user added cua-driver by hand in ~/.claude.json"):
        home.install()
        with open(os.path.join(home.plugin, ".mcp.json")) as handle:
            assert "computer_control/launch.py" in json.dumps(json.load(handle))
        home.write_json(os.path.join(home.root, ".claude.json"),
                        {"mcpServers": {"desk": {"command": "cua-driver", "args": ["mcp"]}}})
    with when("the computer part is on, as it starts, and the doctor runs"):
        found = json.loads(home.step("doctor", "--json").stdout)
    with then("the server added by hand is a failed check"):
        by_hand = [problem["text"] for problem in found["problems"] if problem["kind"] == "cua_driver_by_hand"]
        assert len(by_hand) == 1 and "MCP server desk by hand" in by_hand[0]
    with when("the user turns the computer part off"):
        home.step("off", PART)
        found = json.loads(home.step("doctor", "--json").stdout)
    with then("it is a note, and no check fails for it"):
        assert not any(problem["kind"] == "cua_driver_by_hand" for problem in found["problems"])
        assert [line["level"] for line in found["part_lines"] if "MCP server desk by hand" in line["text"]] == ["note"]

"""A linked phone stays linked after a login: hub starts KDE Connect at a chat's start when it is not running.

Only the outermost seams are made up: the system name, the process list, the boot key, and open and the KDE Connect
daemon, which log each start. The sweep handler, its switch check and the start itself are real.
"""
import json
import os
import stat
import sys
import time

from conftest import PLUGIN
from steps import and_, given, then, when

sys.path.insert(0, os.path.join(PLUGIN, "lib"))
sys.path.insert(0, os.path.join(PLUGIN, "parts", "sweep"))

import handler  # noqa: E402
from hub import phone_link  # noqa: E402


class Flags:
    """Switches as the dispatcher gives them, with only the named ones on."""

    def __init__(self, *on):
        self.on = set(on)

    def runs(self, name):
        return name in self.on


class Answer:
    def __init__(self):
        self.lines = []

    def add_context(self, text):
        self.lines.append(text)


def write_program(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class Machine:
    """A fake computer: its start log, its process table, its boot key and the start hub should make."""

    def __init__(self, log, table, boot, started):
        self.log, self.table, self.boot, self.started = log, table, boot, started

    def quit_kde_connect(self):
        self.table.write_text("1 /sbin/launchd\n")

    def log_in_again(self):
        self.boot.write_text(self.boot.read_text().replace("1000", "2000"))


def stage(tmp_path, monkeypatch, system, paired=True, running=False):
    """A fake home with KDE Connect installed the way `system` installs it, running or not."""
    home = tmp_path / "home"
    table = tmp_path / "processes.txt"
    table.write_text("1 /sbin/launchd\n" + ("77 /usr/lib/libexec/kdeconnectd\n" if running else ""))
    log = tmp_path / "starts.log"
    boot = tmp_path / "boot.txt"
    bin_dir = tmp_path / "bin"
    write_program(str(bin_dir / "ps"), f'cat "{table}"')
    write_program(str(bin_dir / "sysctl"), f'cat "{boot}"')
    if system == "Darwin":
        bundle = tmp_path / "apps" / "KDE Connect.app"
        bundle.mkdir(parents=True)
        opener = f'echo "4242 $2/Contents/MacOS/kdeconnectd" >> "{table}"\necho "$0 $*" >> "{log}"'
        write_program(str(bin_dir / "open"), opener)
        boot.write_text("{ sec = 1000, usec = 0 } Mon Dec 28 09:00:00 2026\n")
        started = f"{bin_dir}/open -g {bundle}"
        config = home / "Library" / "Preferences" / "kdeconnect"
    else:
        write_program(str(bin_dir / "kdeconnectd"), f'echo "4242 $0" >> "{table}"\necho "$0" >> "{log}"')
        boot.write_text("made-up-boot-1000\n")
        started = f"{bin_dir}/kdeconnectd"
        config = home / ".config" / "kdeconnect"
    if paired:
        config.mkdir(parents=True)
        (config / "trusted_devices").write_text("[made-up device]\n")
    for name, value in {"HOME": str(home), "HUB_TEST_SYSTEM": system, "HUB_TEST_PROC": str(tmp_path / "no-proc"),
                        "HUB_TEST_PROCESSES": str(bin_dir / "ps"), "HUB_TEST_APP_FOLDERS": str(tmp_path / "apps"),
                        "HUB_TEST_BOOT_ID": str(boot),
                        "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"}.items():
        monkeypatch.setenv(name, value)
    for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.delenv(name, raising=False)
    return Machine(log, table, boot, started)


def starts(log, count=1, wait=5.0):
    """The programs started so far, waiting a little for `count` starts that run on their own."""
    deadline = time.time() + wait
    while time.time() < deadline and len(log.read_text().splitlines() if log.exists() else []) < count:
        time.sleep(0.05)
    return log.read_text().splitlines() if log.exists() else []


def no_more_starts(log):
    """The starts so far, after giving a start that should not come the time to show up."""
    time.sleep(0.5)
    return log.read_text().splitlines() if log.exists() else []


def session_start(agent=False, *on):
    hook_input = {"session_id": "00000000-0000-0000-0000-000000000001"}
    if agent:
        hook_input["agent_id"] = "agent-sam"
    handler.handle("SessionStart", hook_input, Flags(*on), Answer())


def test_after_a_login_a_paired_phone_is_linked_again_once_per_login_on_macos_and_linux(tmp_path, monkeypatch):
    for system in ("Darwin", "Linux"):
        with given(f"a {system} computer after a login, with a phone paired once and KDE Connect not running"):
            folder = tmp_path / system
            folder.mkdir()
            machine = stage(folder, monkeypatch, system)
        with when("the first chat starts with the phone switch on"):
            session_start(False, phone_link.CHILD)
        with then("hub starts KDE Connect once, in the background, on a Mac through open"):
            assert starts(machine.log) == [machine.started]
        with when("a second chat starts while it runs"):
            session_start(False, phone_link.CHILD)
        with then("hub starts nothing more"):
            assert len(no_more_starts(machine.log)) == 1
        with when("the user quits KDE Connect and a third chat starts in the same login"):
            machine.quit_kde_connect()
            session_start(False, phone_link.CHILD)
        with then("hub leaves it quit"):
            assert len(no_more_starts(machine.log)) == 1
        with when("the user logs in again after a restart and a chat starts"):
            machine.quit_kde_connect()
            machine.log_in_again()
            session_start(False, phone_link.CHILD)
        with then("hub starts KDE Connect once more"):
            assert starts(machine.log, count=2) == [machine.started] * 2


def test_kde_connect_that_ran_at_the_first_chat_and_was_quit_stays_quit(tmp_path, monkeypatch):
    with given("a Linux computer with a paired phone and KDE Connect already running"):
        machine = stage(tmp_path, monkeypatch, "Linux", running=True)
    with when("the first chat of the login starts"):
        session_start(False, phone_link.CHILD)
    with then("hub starts nothing, since it runs"):
        assert no_more_starts(machine.log) == []
    with when("the user quits KDE Connect and the next chat starts"):
        machine.quit_kde_connect()
        session_start(False, phone_link.CHILD)
    with then("hub leaves it quit, since it saw it run in this login"):
        assert no_more_starts(machine.log) == []


def test_hub_leaves_kde_connect_alone_when_switched_off_unpaired_missing_or_in_an_agent(tmp_path, monkeypatch):
    cases = {"switch off": ((), True), "an agent's start": ((phone_link.CHILD,), True),
             "no phone paired": ((phone_link.CHILD,), False)}
    for name, (on, paired) in cases.items():
        with given(f"a Linux computer with KDE Connect not running, and {name}"):
            folder = tmp_path / name.replace(" ", "-").replace("'", "")
            folder.mkdir()
            log = stage(folder, monkeypatch, "Linux", paired=paired).log
        with when("a chat starts"):
            session_start(name == "an agent's start", *on)
        with then("hub starts nothing"):
            assert no_more_starts(log) == []
    with given("a Mac with a paired phone and no KDE Connect app in its app folders"):
        folder = tmp_path / "no-app"
        folder.mkdir()
        log = stage(folder, monkeypatch, "Darwin").log
        monkeypatch.setenv("HUB_TEST_APP_FOLDERS", str(folder / "empty"))
    with then("a chat's start still works and starts nothing"):
        session_start(False, phone_link.CHILD)
        assert no_more_starts(log) == []


def test_the_phone_switch_starts_on_and_needs_the_reply_watch():
    with given("the sweep part's switches"):
        part = json.load(open(os.path.join(PLUGIN, "parts", "sweep", "part.json")))
        child = {entry["id"]: entry for entry in part["children"]}["phone_notifications"]
    with then("the phone switch starts on, needs the reply watch and says what it does"):
        assert child["default"] == "on" and child["needs"] == ["sweep.replies"]
        assert "KDE Connect" in child["does"] and "login" in child["does"]
    with and_("the switch name in the code is the one in the part"):
        assert phone_link.CHILD == "sweep." + child["id"]

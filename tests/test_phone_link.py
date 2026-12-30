"""A linked phone stays linked after a login: hub starts KDE Connect at a chat's start when it is not running.

Only the outermost seams are made up: the system name, the process list and the KDE Connect programs, which log
each start. The sweep handler, its switch check and the start itself are real.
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


def stage(tmp_path, monkeypatch, system, paired=True):
    """A fake home with KDE Connect installed the way `system` installs it. Returns the start log."""
    home = tmp_path / "home"
    table = tmp_path / "processes.txt"
    table.write_text("1 /sbin/launchd\n")
    log = tmp_path / "starts.log"
    starter = f'echo "$0" >> "{log}"\necho "4242 $0" >> "{table}"'
    bin_dir = tmp_path / "bin"
    write_program(str(bin_dir / "ps"), f'cat "{table}"')
    if system == "Darwin":
        write_program(str(tmp_path / "apps" / "KDE Connect.app" / "Contents" / "MacOS" / "KDE Connect"), starter)
        config = home / "Library" / "Preferences" / "kdeconnect"
    else:
        write_program(str(bin_dir / "kdeconnectd"), starter)
        config = home / ".config" / "kdeconnect"
    if paired:
        config.mkdir(parents=True)
        (config / "trusted_devices").write_text("[made-up device]\n")
    for name, value in {"HOME": str(home), "HUB_TEST_SYSTEM": system, "HUB_TEST_PROC": str(tmp_path / "no-proc"),
                        "HUB_TEST_PROCESSES": str(bin_dir / "ps"), "HUB_TEST_APP_FOLDERS": str(tmp_path / "apps"),
                        "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return log


def starts(log, wait=5.0):
    """The programs started so far, waiting a little for a start that runs on its own."""
    deadline = time.time() + wait
    while time.time() < deadline and not log.exists():
        time.sleep(0.05)
    return log.read_text().splitlines() if log.exists() else []


def session_start(agent=False, *on):
    hook_input = {"session_id": "00000000-0000-0000-0000-000000000001"}
    if agent:
        hook_input["agent_id"] = "agent-sam"
    handler.handle("SessionStart", hook_input, Flags(*on), Answer())


def test_after_a_login_a_paired_phone_is_linked_again_on_macos_and_linux_and_only_once(tmp_path, monkeypatch):
    for system, program in (("Darwin", "KDE Connect"), ("Linux", "kdeconnectd")):
        with given(f"a {system} computer after a login, with a phone paired once and KDE Connect not running"):
            folder = tmp_path / system
            folder.mkdir()
            log = stage(folder, monkeypatch, system)
        with when("the first chat starts with the phone switch on"):
            session_start(False, phone_link.CHILD)
        with then("hub starts KDE Connect once, in the background"):
            started = starts(log)
            assert len(started) == 1 and started[0].endswith(program), started
        with when("a second chat starts while it runs"):
            session_start(False, phone_link.CHILD)
        with then("hub starts nothing more"):
            assert len(starts(log, wait=0.5)) == 1


def test_hub_leaves_kde_connect_alone_when_switched_off_unpaired_missing_or_in_an_agent(tmp_path, monkeypatch):
    cases = {"switch off": ((), True), "an agent's start": ((phone_link.CHILD,), True),
             "no phone paired": ((phone_link.CHILD,), False)}
    for name, (on, paired) in cases.items():
        with given(f"a Linux computer with KDE Connect not running, and {name}"):
            folder = tmp_path / name.replace(" ", "-").replace("'", "")
            folder.mkdir()
            log = stage(folder, monkeypatch, "Linux", paired=paired)
        with when("a chat starts"):
            session_start(name == "an agent's start", *on)
        with then("hub starts nothing"):
            assert starts(log, wait=0.5) == []
    with given("a Mac with a paired phone and no KDE Connect app in its app folders"):
        folder = tmp_path / "no-app"
        folder.mkdir()
        log = stage(folder, monkeypatch, "Darwin")
        monkeypatch.setenv("HUB_TEST_APP_FOLDERS", str(folder / "empty"))
    with then("a chat's start still works and starts nothing"):
        session_start(False, phone_link.CHILD)
        assert starts(log, wait=0.5) == []


def test_the_phone_switch_starts_on_and_needs_the_reply_watch():
    with given("the sweep part's switches"):
        part = json.load(open(os.path.join(PLUGIN, "parts", "sweep", "part.json")))
        child = {entry["id"]: entry for entry in part["children"]}["phone_notifications"]
    with then("the phone switch starts on, needs the reply watch and says what it does"):
        assert child["default"] == "on" and child["needs"] == ["sweep.replies"]
        assert "KDE Connect" in child["does"] and "login" in child["does"]
    with and_("the switch name in the code is the one in the part"):
        assert phone_link.CHILD == "sweep." + child["id"]

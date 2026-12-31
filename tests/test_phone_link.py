"""A linked phone stays linked after a restart: hub starts KDE Connect at a chat's start when it is not running.

Only the outermost seams are made up: the system name, the process list, sysctl, the boot key, and open and the KDE
Connect daemon, which log each start and the folder it ran in. The sweep handler, its switch check and the start itself are real.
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


ME = os.getuid()
OTHER_USER = ME + 1
NOTHING = "0|1|/sbin/launchd|/sbin/launchd\n"


def row(user, pid, program, command_line):
    """One process in the fake table: its user, pid, program and whole command line."""
    return f"{user}|{pid}|{program}|{command_line}\n"


class Machine:
    """A fake computer: its start log, the folder each start ran in, its process table, its boot key, its clock and
    the start hub should make."""

    def __init__(self, log, folders, table, boot, clock, started):
        self.log, self.folders, self.table, self.boot, self.clock = log, folders, table, boot, clock
        self.started = started

    def quit_kde_connect(self):
        self.table.write_text(NOTHING)

    def restart(self):
        self.boot.write_text(self.boot.read_text().replace("1000", "2000"))
        self.clock.write_text(self.clock.read_text().replace("1000", "2000"))

    def step_clock(self):
        self.clock.write_text(self.clock.read_text().replace("1000", "1003"))


def stage(tmp_path, monkeypatch, system, paired=True, running=False):
    """A fake home with KDE Connect installed the way `system` installs it, running or not.

    The fake ps answers `-U <user> -o comm=` with that user's programs, and any other call with every pid and command
    line. The fake sysctl answers kern.bootsessionuuid with the boot key and anything else with the clock's boot time.
    """
    home = tmp_path / "home"
    home.mkdir()
    table = tmp_path / "processes.txt"
    table.write_text(NOTHING + (row(ME, 77, "kdeconnectd", "/usr/lib/libexec/kdeconnectd") if running else ""))
    log = tmp_path / "starts.log"
    folders = tmp_path / "folders.log"
    boot = tmp_path / "boot.txt"
    clock = tmp_path / "clock.txt"
    clock.write_text("{ sec = 1000, usec = 0 } Mon Dec 28 09:00:00 2026\n")
    bin_dir = tmp_path / "bin"
    write_program(str(bin_dir / "ps"), f'''if [ "$1" = "-U" ]; then awk -F"|" -v user="$2" '$1 == user {{print $3}}' "{table}"
else awk -F"|" '{{print $2 " " $4}}' "{table}"; fi''')
    write_program(str(bin_dir / "sysctl"), f'if [ "$2" = kern.bootsessionuuid ]; then cat "{boot}"; else cat "{clock}"; fi')
    if system == "Darwin":
        bundle = tmp_path / "apps" / "KDE Connect.app"
        bundle.mkdir(parents=True)
        daemon = "$2/Contents/MacOS/kdeconnectd"
        opener = f'echo "{ME}|4242|{daemon}|{daemon}" >> "{table}"\necho "$0 $*" >> "{log}"\npwd >> "{folders}"'
        write_program(str(bin_dir / "open"), opener)
        boot.write_text("MADE-UP-BOOT-1000\n")
        started = f"{bin_dir}/open -g {bundle}"
        config = home / "Library" / "Preferences" / "kdeconnect"
    else:
        write_program(str(bin_dir / "kdeconnectd"),
                      f'echo "{ME}|4242|kdeconnectd|$0" >> "{table}"\necho "$0" >> "{log}"\npwd >> "{folders}"')
        boot.write_text("made-up-boot-1000\n")
        started = f"{bin_dir}/kdeconnectd"
        config = home / ".config" / "kdeconnect"
    if paired:
        config.mkdir(parents=True)
        (config / "trusted_devices").write_text("[made-up device]\n")
    for name, value in {"HOME": str(home), "HUB_TEST_SYSTEM": system, "HUB_TEST_PROC": str(tmp_path / "no-proc"),
                        "HUB_TEST_PROCESSES": str(bin_dir / "ps"), "HUB_TEST_APP_FOLDERS": str(tmp_path / "apps"),
                        "HUB_TEST_BOOT_ID": str(boot), "HUB_TEST_SYSCTL": str(bin_dir / "sysctl"),
                        "HUB_TEST_OPEN": str(bin_dir / "open"),
                        "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"}.items():
        monkeypatch.setenv(name, value)
    for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.delenv(name, raising=False)
    return Machine(log, folders, table, boot, clock, started)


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


def test_after_a_restart_a_paired_phone_is_linked_again_once_per_restart_on_macos_and_linux(tmp_path, monkeypatch):
    for system in ("Darwin", "Linux"):
        with given(f"a {system} computer after a restart, with a phone paired once and KDE Connect not running"):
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
        with when("the user quits KDE Connect and a third chat starts before a restart"):
            machine.quit_kde_connect()
            session_start(False, phone_link.CHILD)
        with then("hub leaves it quit"):
            assert len(no_more_starts(machine.log)) == 1
        with when("the computer restarts and a chat starts"):
            machine.quit_kde_connect()
            machine.restart()
            session_start(False, phone_link.CHILD)
        with then("hub starts KDE Connect once more"):
            assert starts(machine.log, count=2) == [machine.started] * 2


def test_kde_connect_that_ran_at_the_first_chat_and_was_quit_stays_quit(tmp_path, monkeypatch):
    with given("a Linux computer with a paired phone and KDE Connect already running"):
        machine = stage(tmp_path, monkeypatch, "Linux", running=True)
    with when("the first chat after a restart starts"):
        session_start(False, phone_link.CHILD)
    with then("hub starts nothing, since it runs"):
        assert no_more_starts(machine.log) == []
    with when("the user quits KDE Connect and the next chat starts"):
        machine.quit_kde_connect()
        session_start(False, phone_link.CHILD)
    with then("hub leaves it quit, since it saw it run since the restart"):
        assert no_more_starts(machine.log) == []


def test_a_clock_change_is_not_a_restart_and_starts_run_absolute_programs_from_the_home_folder(tmp_path, monkeypatch):
    for system in ("Darwin", "Linux"):
        with given(f"a {system} computer with a paired phone, and a relative folder first on PATH with its own open "
                   "and kdeconnectd"):
            folder = tmp_path / system
            folder.mkdir()
            machine = stage(folder, monkeypatch, system)
            planted = folder / "planted.log"
            for name in ("open", "kdeconnectd", "sysctl"):
                write_program(str(folder / "rel-bin" / name), f'echo "$0" >> "{planted}"')
            monkeypatch.setenv("PATH", "rel-bin" + os.pathsep + os.environ["PATH"])
            monkeypatch.chdir(folder)
        with when("the first chat starts"):
            session_start(False, phone_link.CHILD)
        with then("hub starts KDE Connect by its absolute path, from the home folder, and never the relative one"):
            assert starts(machine.log) == [machine.started]
            assert machine.folders.read_text().splitlines() == [str(folder / "home")]
            assert no_more_starts(planted) == []
        with when("the user quits KDE Connect, the clock is set forward and a chat starts"):
            machine.quit_kde_connect()
            machine.step_clock()
            session_start(False, phone_link.CHILD)
        with then("hub leaves it quit, since the computer did not restart"):
            assert len(no_more_starts(machine.log)) == 1


def test_only_the_users_own_kde_connect_counts_as_running(tmp_path, monkeypatch):
    others = {"another user's KDE Connect": row(OTHER_USER, 90, "kdeconnectd", "/usr/lib/libexec/kdeconnectd"),
              "a program that only names it": row(ME, 91, "tail", "tail -f /usr/lib/libexec/kdeconnectd")}
    for name, process in others.items():
        with given(f"a Linux computer with a paired phone, KDE Connect not running, and {name}"):
            folder = tmp_path / name.split()[1].replace("'", "")
            folder.mkdir()
            machine = stage(folder, monkeypatch, "Linux")
            with machine.table.open("a") as table:
                table.write(process)
        with when("a chat starts"):
            session_start(False, phone_link.CHILD)
        with then("hub starts the user's own KDE Connect"):
            assert starts(machine.log) == [machine.started]
    with given("a Mac where the KDE Connect app runs but its daemon has not started yet"):
        folder = tmp_path / "app"
        folder.mkdir()
        machine = stage(folder, monkeypatch, "Darwin")
        app = folder / "apps" / "KDE Connect.app" / "Contents" / "MacOS" / "kdeconnect-indicator"
        with machine.table.open("a") as table:
            table.write(row(ME, 93, app, app))
    with when("a chat starts"):
        session_start(False, phone_link.CHILD)
    with then("hub starts nothing, since the app brings up its own daemon"):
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
        assert "KDE Connect" in child["does"] and "restarts" in child["does"]
    with and_("the switch name in the code is the one in the part"):
        assert phone_link.CHILD == "sweep." + child["id"]

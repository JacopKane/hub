"""The restart extras: saved pop-ups, the NOT BACK alert, the progress file and the leftovers list.

A restart saves the lines on a chat's screen that look like a pop-up or a
side note before it stops the chat. When the calling chat ends NOT BACK, the
alert shows a notification with a sound on macOS and types a line that names
the report in its tab, since nobody reads the report while that chat is
down. An optional progress file gets a record at each stage, for a status
band, and is never written over when it holds anything else. An optional
leftovers command runs once at the end, only behind its exact allow rule and
never through a shell, and the report lists its output.

The chats, terminals and osascript are the same fakes as in test_restart.py.
The run itself, hub's settings and the files it writes are real.
"""
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from chats import SESSIONS
from steps import and_, given, then, when
from test_restart import REAL_TMUX, World, run_log, wait_for

STAGES = ("progress: running, starting", "progress: running, stopping WEB", "progress: running, restarting HUB last",
          "progress: failed, done, needs a look: HUB")


def processes_mentioning(text):
    """The pids of processes whose command line contains text, except this one. Reads /proc on Linux, else ps."""
    if os.path.isdir("/proc/self"):
        found = []
        for name in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{name}/cmdline", "rb") as handle:
                    if text.encode() in handle.read():
                        found.append(int(name))
            except OSError:
                continue
    else:
        listed = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True, text=True).stdout
        found = [int(line.split()[0]) for line in listed.splitlines() if text in line]
    return [pid for pid in found if pid != os.getpid()]


def tmux_socket(world, server):
    """The path of a private tmux server's socket. tmux leaves this file behind when the server ends."""
    return os.path.join(world.home.env.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server)


@pytest.fixture
def world(home, tmp_path):
    """World, ended even when the scenario fails halfway through a run.

    The run and a background chat leave their terminal, so ending the tmux
    servers does not end them. Each runs a program from the scenario's own
    folder, and that is how they are found and ended first.
    """
    made = World(home, tmp_path)
    try:
        yield made
    finally:
        for _sweep in range(50):
            pids = processes_mentioning(str(tmp_path) + os.sep)
            if not pids:
                break
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            time.sleep(0.1)
        made.close()
        for server in made.servers.values():
            subprocess.run([REAL_TMUX, "-L", server, "kill-server"], capture_output=True)
            try:
                os.unlink(tmux_socket(made, server))
            except OSError:
                pass


def allow(world, *rules):
    """Put these rules in permissions.allow of Claude Code's settings.json in the test HOME, keeping the rest."""
    path = os.path.join(world.home.root, ".claude", "settings.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    settings = json.load(open(path)) if os.path.exists(path) else {}
    settings = {**settings, "permissions": {**settings.get("permissions", {}), "allow": list(rules)}}
    with open(path, "w") as handle:
        json.dump(settings, handle)


def script(folder, name, body):
    """An executable sh script in folder. Returns its path."""
    path = os.path.join(folder, name)
    with open(path, "w") as handle:
        handle.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)
    return path


def notifications(world):
    return [call for call in world.osascript_calls() if "display notification" in call]


def run_folder(begun):
    return os.path.dirname(begun[1])


def test_a_calling_chat_that_ends_not_back_raises_the_alert_and_the_run_keeps_every_extra(world, tmp_path):
    with given("HUB runs the restart in an iTerm tab and its resume will fail, and WEB runs in tmux with a pop-up"):
        world.home.env["HUB_RESTART_RESUME_WAIT"] = "3"
        world.start("HUB", "iterm")
        world.status("HUB", "", ".resume-fails")
        world.status("WEB", "Heads up: a side agent finished", ".note")
        world.start("WEB", "tmux")
        world.answer("WEB", "ready")
    with and_("a progress file and a leftovers command with its exact allow rule are set, and the alert is left "
              "at its default"):
        progress = str(tmp_path / "band" / "restart.json")
        lister = script(str(tmp_path), "list-leftovers", 'echo "4120 sleep 300 (left by WEB)"\n'
                                                         'echo "4188 node dev.js (left by API)"\n')
        world.home.step("set", "restart.progress_file", progress)
        world.home.step("set", "restart.leftovers_command", lister)
        allow(world, f"Bash({lister})")
    with when("the restart runs and HUB does not come back"):
        begun = world.begin("--no-upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.3")
        started, report, results = world.finish(begun)
    with then("HUB is NOT BACK, WEB is back, and the report was written before the alert"):
        assert results["HUB"].startswith("restarted last (the calling chat): NOT BACK"), results["HUB"]
        assert results["WEB"] == "back"
        log = run_log(begun)
        assert "NOT BACK line typed in its tab" in log, log
        assert log.index("HUB: not back") < log.index("NOT BACK line typed in its tab")
    with and_("on macOS one notification with the Basso sound says so, and elsewhere none is shown"):
        shown = notifications(world)
        if sys.platform == "darwin":
            assert len(shown) == 1 and "HUB is NOT BACK. See the restart report." in shown[0] and "Basso" in shown[0]
        else:
            assert shown == []
    with and_("HUB's tab shows the line that names the report, typed after its shell came back"):
        wait_for(lambda: "HUB is NOT BACK. See" in world.screen("HUB"), "the line in HUB's tab")
    with and_("the progress file went through each stage and ends failed, naming HUB"):
        assert [line.split(" ", 1)[1] for line in log.splitlines() if " progress: " in line] == list(STAGES)
        record = json.load(open(progress))
        assert record["title"] == "Claude restart" and record["status"] == "failed"
        assert record["note"] == "done, needs a look: HUB"
        assert record["phases"] == [{"label": "chats", "done": 2, "total": 2}]
        assert record["updatedAt"].endswith("Z")
    with and_("the report lists both leftover lines under their heading"):
        assert ("Processes that ended chats left running. Judge each one, and stop only what no task still needs:\n"
                "4120 sleep 300 (left by WEB)\n4188 node dev.js (left by API)") in report
    with and_("WEB's pop-up line is saved in popups.txt, and the report names that file"):
        popups = os.path.join(run_folder(begun), "popups.txt")
        assert open(popups).read() == "## WEB\nHeads up: a side agent finished\n"
        assert f"Pop-ups and side notes seen before the stops are saved in {popups}" in report


def test_the_leftovers_command_runs_only_behind_its_exact_allow_rule_and_never_through_a_shell(world, tmp_path):
    ran = str(tmp_path / "lister-ran")
    sneaked = str(tmp_path / "sneaked-in")
    with given("WEB runs in tmux, and a lister that marks each time it runs"):
        world.start("WEB", "tmux")
        lister = script(str(tmp_path), "lister", f'touch {ran}\necho "4120 sleep 300"\n')
        failing = script(str(tmp_path), "failing-lister", "echo broken >&2\nexit 2\n")
    with when("the leftovers command is set but settings.json has no allow rule for it"):
        world.home.step("set", "restart.leftovers_command", f"{lister} --dry-run")
        _started, report, _results = world.run_to_end("--wait", "0.1")
    with then("the report says it was skipped and names the rule it needs, and the lister never ran"):
        assert (f"Leftover list skipped, no allow rule for {lister} --dry-run. It runs once permissions.allow in "
                f"settings.json holds exactly `Bash({lister} --dry-run)`.") in report
        assert not os.path.exists(ran)
    with when("the allow rule differs from the command by one word"):
        allow(world, f"Bash({lister} --all)")
        _started, report, _results = world.run_to_end("--wait", "0.1")
    with then("it is still skipped, and the lister never ran"):
        assert f"Leftover list skipped, no allow rule for {lister} --dry-run." in report
        assert not os.path.exists(ran)
    with when("a command with its exact rule exits 2, while WEB is ready to restart"):
        world.home.step("set", "restart.leftovers_command", failing)
        allow(world, f"Bash({failing})")
        world.answer("WEB", "ready")
        _started, report, results = world.run_to_end("--wait", "0.1")
    with then("the report says it failed, and the restart went on: WEB is back"):
        assert f"Leftover list failed with exit 2 for {failing}. The restart went on without it." in report
        assert "broken" not in report
        assert results["WEB"] == "back"
    with when("the command with its exact rule holds `; touch`, which a shell would run as a second command"):
        command = f"{lister} ; touch {sneaked}"
        world.home.step("set", "restart.leftovers_command", command)
        allow(world, f"Bash({command})")
        _started, report, _results = world.run_to_end("--wait", "0.1")
    with then("the lister ran once with those words as its arguments, and no second command ran"):
        assert os.path.exists(ran)
        assert not os.path.exists(sneaked)
        assert "Processes that ended chats left running." in report and "4120 sleep 300" in report


def test_with_no_extras_set_a_run_writes_only_its_usual_files_and_never_writes_over_a_foreign_file(world, tmp_path):
    with given("HUB runs the restart in tmux and its resume will fail, WEB is ready, and the alert is turned off"):
        world.home.env["HUB_RESTART_RESUME_WAIT"] = "3"
        world.start("HUB", "tmux")
        world.status("HUB", "", ".resume-fails")
        world.start("WEB", "tmux")
        world.answer("WEB", "ready")
        world.home.step("off", "restart.alert")
    with when("the restart runs and HUB does not come back"):
        begun = world.begin("--no-upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.3")
        _started, report, results = world.finish(begun)
    with then("HUB is NOT BACK, with no notification and no line in its tab"):
        assert "NOT BACK" in results["HUB"]
        assert notifications(world) == []
        assert "is NOT BACK. See" not in world.screen("HUB")
    with and_("the run folder holds only the usual files, and no progress or leftovers line is in the report"):
        assert sorted(os.listdir(run_folder(begun))) == ["HUB-screen.txt", "WEB-screen.txt", "report.md",
                                                         "restart.log", "result.json", "stopped.json"]
        assert "Progress file" not in report and "Leftover list" not in report and "progress:" not in run_log(begun)
    with when("the progress file is set to a relative path"):
        world.home.step("set", "restart.progress_file", "band/restart.json")
        world.answer("WEB", "ready")
        begun = world.begin("--no-upgrade", "--wait", "0.1")
        _started, report, results = world.finish(begun)
    with then("nothing is written for it, the log says why, and WEB is back all the same"):
        assert "progress file band/restart.json is not an absolute path, so no progress is written" in run_log(begun)
        assert not os.path.exists(os.path.join(world.home.work, "band"))
        assert results["WEB"] == "back"
    with when("the progress file is set to a file that holds the user's own notes"):
        notes = str(tmp_path / "notes.txt")
        with open(notes, "w") as handle:
            handle.write("my own notes\n")
        world.home.step("set", "restart.progress_file", notes)
        world.answer("WEB", "ready")
        _started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("the file is left byte for byte, and the report says so"):
        assert open(notes).read() == "my own notes\n"
        assert (f"Progress file left as it was, because {notes} holds something other than a restart progress "
                "record.") in report
        assert results["WEB"] == "back"
    with when("WEB shows a side note and is shut down"):
        world.status("WEB", "You should know: the tests passed", ".note")
        wait_for(lambda: "You should know" in world.screen("WEB"), "WEB to draw the note")
        world.answer("WEB", "ready", "--for", "shutdown")
        begun = world.begin("--wait", "0.1", verb="shutdown")
        _started, report, results = world.finish(begun)
    with then("the shutdown saves the note too, and the report names popups.txt"):
        assert results["WEB"].startswith("stopped, not resumed")
        popups = os.path.join(run_folder(begun), "popups.txt")
        assert open(popups).read() == "## WEB\nYou should know: the tests passed\n"
        assert f"saved in {popups}" in report

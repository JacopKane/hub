"""Gap steps: jobs that run while the calling chat is down, before a restart brings it back.

A step is armed only with its exact allow rule in settings.json, and it runs
only for the chat and session it names, within its time limit. The report and
the resume prompt carry a line per step. A step that leaves a process group
the sweep cannot clear keeps the chat down as NOT BACK. A step file changed
by hand into a shape the runner can not read never runs, and it breaks
neither the prompts nor the restart.

The restart, the runner, the sweep and every step process are real. The
chats, terminals, osascript and the alert are the fakes from test_restart.py.
Each step is a script in the scenario's own folder, so the world fixture's
sweep ends it even when a scenario fails halfway.
"""
import argparse
import ast
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time

from chats import SESSIONS
from conftest import PLUGIN
from dialogs import prompt
from steps import and_, given, then, when
from test_restart import run_log, set_busy, wait_for
from test_restart_extras import allow, notifications, run_folder, script, world  # noqa: F401 (world is a fixture)

STEP_ENV = {"PATH": "/usr/bin:/bin"}


# the runner and its state

def runner_path(world):
    return os.path.join(world.home.plugin, "parts", "restart", "gap_steps.py")


def gap_folder(world, *names):
    return os.path.join(world.home.state, "restart", "gap", *names)


def gap_tool(world, *words, check=True):
    return world.home.run([sys.executable, "-I", runner_path(world), *words], check=check)


def sha256_of(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def write_step(world, step_id, commands, limit, chat="HUB", once=True):
    """Write steps/<id>.json the way a chat writes it, and return its exact allow rule from the runner."""
    runner = runner_path(world)
    step = {"id": step_id, "needs": {"name": chat, "session": SESSIONS[chat]}, "commands": commands,
            "env": STEP_ENV, "limit_seconds": limit, "files": {runner: sha256_of(runner)}, "once": once}
    os.makedirs(gap_folder(world, "steps"), exist_ok=True)
    with open(gap_folder(world, "steps", step_id + ".json"), "w") as handle:
        json.dump(step, handle)
    return gap_tool(world, "rule", step_id).stdout.strip()


def digest_in(rule):
    """The step hash, the last word of its rule."""
    return rule.rsplit(" ", 1)[1].rstrip(")")


def arm(world, rules):
    """Allow every rule in settings.json, then arm each step in the given order. rules maps step id to rule."""
    allow(world, *rules.values())
    for step_id, rule in rules.items():
        assert gap_tool(world, "arm", step_id, digest_in(rule)).stdout.startswith(f"Armed gap step {step_id} for")


def armed_ids(world):
    return [row["id"] for row in json.loads(gap_tool(world, "list", "--json").stdout)]


def python_step(folder, name, body, *words):
    """A Python script in folder and the step command that runs it with these words."""
    path = os.path.join(folder, name)
    with open(path, "w") as handle:
        handle.write(body)
    return [sys.executable, "-I", path, *words]


MARKER = """import json, os, sys, time
with open(sys.argv[1], "w") as handle:
    json.dump({"at": time.time(), "env": sorted(os.environ), "id": os.environ.get("GAP_STEP_ID"),
               "stopped": os.environ.get("GAP_STEP_STOPPED_NAME")}, handle)
"""

# A step that starts a grandchild which ignores SIGTERM, then outlives its limit
SLOW = """import subprocess, sys, time
subprocess.Popen([sys.executable, "-I", sys.argv[1], sys.argv[2]])
time.sleep(60)
"""
STUBBORN = """import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(sys.argv[1], "w") as handle:
    handle.write(str(os.getpid()))
time.sleep(60)
"""

# A step that turns the run's groups file into a folder, so neither the runner nor the sweep can read it
SPOIL = """import os, sys
found = [os.path.join(folder, "gap-groups") for folder, _subs, names in os.walk(sys.argv[1]) if "gap-groups" in names]
newest = max(found, key=os.path.getmtime)
os.remove(newest)
os.mkdir(newest)
"""


# the chats

def event_times(world, name, kind):
    return [line["time"] for line in world.events() if line["event"] == kind and line.get("name") == name]


def resume_prompts(world, name):
    return [line["prompt"] for line in world.events() if line["event"] == "resume" and line.get("name") == name]


def alive(pid):
    """Whether pid still runs. A zombie has exited, though no parent has reaped it yet, as in a container whose PID 1 reaps nothing."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open(f"/proc/{pid}/stat") as handle:
            stat = handle.read()
        return stat[stat.rindex(")") + 2:].split()[0] != "Z"
    except OSError:
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
        return not state.strip().startswith("Z")


def reminder_lines(world, chat):
    context = prompt(world.home, "Go on.", session=SESSIONS[chat]).context
    return [line for line in context.splitlines() if line.startswith("Gap step")]


def test_an_armed_step_runs_while_the_calling_chat_is_down_and_one_without_its_rule_is_refused(world, tmp_path):
    marker = str(tmp_path / "backup-ran.json")
    web_marker = str(tmp_path / "web-step-ran.json")
    with given("HUB runs the restart in tmux, and WEB runs in tmux and is ready"):
        world.start("HUB", "tmux")
        world.start("WEB", "tmux")
        world.answer("WEB", "ready")
    with and_("three steps are armed with their rules: backup and tidy for HUB, and one for WEB"):
        rules = {"backup": write_step(world, "backup", [python_step(str(tmp_path), "marker.py", MARKER, marker)], 10),
                 "tidy": write_step(world, "tidy", [python_step(str(tmp_path), "tidy.py", MARKER,
                                                                str(tmp_path / "tidy-ran.json"))], 5),
                 "web-step": write_step(world, "web-step", [python_step(str(tmp_path), "web.py", MARKER, web_marker)],
                                        5, chat="WEB")}
        arm(world, rules)
    with and_("a later settings change drops tidy's rule"):
        allow(world, rules["backup"], rules["web-step"])
    with then("the plan says which steps run after HUB stops and for how long"):
        planned = world.restart("plan", "--caller", SESSIONS["HUB"]).stdout
        assert "After HUB stops, gap steps backup, tidy run for up to 75 s before it comes back." in planned, planned
        assert "web-step" not in planned
    with when("the restart runs"):
        begun = world.begin("--no-upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.3")
        _started, report, results = world.finish(begun)
    with then("HUB and WEB are back"):
        assert results["HUB"] == "restarted last (the calling chat): back", results["HUB"]
        assert results["WEB"] == "back"
    with and_("backup ran after HUB exited and before it was resumed, with only its own env"):
        ran = json.load(open(marker))
        assert event_times(world, "HUB", "stop")[-1] < ran["at"] < event_times(world, "HUB", "resume")[-1]
        assert ran["id"] == "backup" and ran["stopped"] == "HUB"
        assert "HUB_TMUX_SERVER" not in ran["env"] and "HOME" not in ran["env"]
    with and_("tidy was refused and named with the rule it needs, and it never ran"):
        refused = (f"Gap step tidy failed, refused because the exact allow rule is not in settings.json "
                   f"({rules['tidy']}).")
        assert ("\nGap step backup ok.\n" + refused + "\n") in report, report
        assert not os.path.exists(str(tmp_path / "tidy-ran.json"))
    with and_("the step armed for WEB, which is not the calling chat, did not run and stays armed"):
        assert not os.path.exists(web_marker)
        assert armed_ids(world) == ["web-step"]
    with and_("HUB's resume prompt carries both lines, and its tab showed the gap line while it was down"):
        assert (f"the restart run is done. Gap step backup ok. {refused[:-1]}. Read the report"
                in resume_prompts(world, "HUB")[-1]), resume_prompts(world, "HUB")[-1]
        log = run_log(begun)
        assert "HUB: gap line typed in its tab" in log and "gap sweep: none left" in log, log
    with and_("backup is filed in done/, tidy in failed/, and HUB gets no reminder for either"):
        assert os.path.exists(gap_folder(world, "done", "backup.json"))
        assert json.load(open(gap_folder(world, "failed", "tidy.json")))["refused"].startswith("the exact allow rule")
        assert reminder_lines(world, "HUB") == []


def test_a_step_past_its_limit_is_killed_with_its_grandchild_and_a_failing_step_still_lets_the_chat_back(
        world, tmp_path):
    pid_file = str(tmp_path / "stubborn.pid")
    with given("HUB runs the restart in tmux, with a 2 s step whose grandchild ignores SIGTERM, then a step that "
               "exits 3"):
        world.home.env["HUB_GAP_GRACE"] = "1"
        world.start("HUB", "tmux")
        slow = python_step(str(tmp_path), "slow.py", SLOW, str(tmp_path / "stubborn.py"), pid_file)
        python_step(str(tmp_path), "stubborn.py", STUBBORN)
        broken = script(str(tmp_path), "broken.sh", 'echo "half done"\nexit 3\n')
        arm(world, {"slow": write_step(world, "slow", [slow], 2), "broken": write_step(world, "broken", [[broken]], 5)})
    with when("the restart runs"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.3")
        _started, report, results = world.finish(begun)
    with then("the slow step was cut at its limit, and its grandchild is gone although it ignored SIGTERM"):
        assert "Gap step slow failed, ran past its limit of 2 s." in report, report
        stubborn = int(open(pid_file).read())
        wait_for(lambda: not alive(stubborn), "the grandchild to be gone", seconds=5)
    with and_("the failing step is named with its exit code, and its log holds its output"):
        assert "Gap step broken failed, broken.sh exited 3." in report
        steps = {step["id"]: step for step in json.load(open(os.path.join(run_folder(begun), "gap-result.json")))["steps"]}
        broken_log = open(steps["broken"]["log"]).read()
        assert "half done" in broken_log and "gap step: broken.sh exited 3" in broken_log
    with and_("the sweep found nothing left, and HUB is back with both lines in its resume prompt"):
        assert "gap sweep: none left" in run_log(begun)
        assert results["HUB"] == "restarted last (the calling chat): back", results["HUB"]
        assert ("Gap step slow failed, ran past its limit of 2 s. Gap step broken failed, broken.sh exited 3. Read"
                in resume_prompts(world, "HUB")[-1])
    with and_("both steps are filed in failed/, so neither runs again without a new arm"):
        assert sorted(os.listdir(gap_folder(world, "failed"))) == ["broken.json", "slow.json"]
        assert armed_ids(world) == []


def test_a_step_that_leaves_groups_the_sweep_cannot_read_keeps_the_calling_chat_down_as_not_back(world, tmp_path):
    with given("HUB runs the restart in tmux, with a step that turns the run's groups file into a folder"):
        world.start("HUB", "tmux")
        spoil = python_step(str(tmp_path), "spoil.py", SPOIL, os.path.join(world.home.state, "restart"))
        arm(world, {"spoil": write_step(world, "spoil", [spoil], 5)})
    with when("the restart runs"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.3")
        _started, report, results = world.finish(begun)
    with then("HUB stays down: it got the stop and no resume"):
        assert event_times(world, "HUB", "stop") and resume_prompts(world, "HUB") == []
        assert not world.row("HUB")
    with and_("the report says NOT BACK, names why the groups are unknown, and gives HUB's resume command"):
        assert results["HUB"].startswith("NOT BACK, a gap step left processes running in process groups unknown, "
                                         "the groups file can not be read"), results["HUB"]
        assert "Check them, then resume it by hand: " in results["HUB"]
        assert f"--resume {SESSIONS['HUB']}" in results["HUB"]
        assert "Gap step spoil failed, cut off, the gap ended before it finished." in report
    with and_("on macOS one notification says so, and HUB's tab shows the line that names the report"):
        assert len(notifications(world)) == (1 if sys.platform == "darwin" else 0)
        wait_for(lambda: "HUB is NOT BACK. See" in world.screen("HUB"), "the NOT BACK line in HUB's tab")
        assert "HUB: NOT BACK line typed in its tab" in run_log(begun)


def spoil_step(world, step_id, **fields):
    """Change fields of an armed step's file by hand, after its rule was approved and it was armed."""
    path = gap_folder(world, "steps", step_id + ".json")
    step = json.load(open(path))
    with open(path, "w") as handle:
        json.dump({**step, **fields}, handle)


def test_a_malformed_armed_step_never_runs_and_breaks_neither_the_prompts_nor_the_restart(world, tmp_path):
    marker = str(tmp_path / "backup-ran.json")
    bad_markers = [str(tmp_path / "needs-ran.json"), str(tmp_path / "limit-ran.json")]
    with given("HUB runs in tmux, with backup and two more steps armed for it"):
        world.start("HUB", "tmux")
        arm(world, {"backup": write_step(world, "backup", [python_step(str(tmp_path), "marker.py", MARKER, marker)],
                                         10),
                    "bad-needs": write_step(world, "bad-needs", [python_step(str(tmp_path), "needs.py", MARKER,
                                                                             bad_markers[0])], 5),
                    "bad-limit": write_step(world, "bad-limit", [python_step(str(tmp_path), "limit.py", MARKER,
                                                                             bad_markers[1])], 5)})
    with and_("the two later step files are changed by hand: one names its chat as a bare word, one has its "
              "limit as text"):
        spoil_step(world, "bad-needs", needs="WEB")
        spoil_step(world, "bad-limit", limit_seconds="5")
    with then("HUB's next prompt still gets the other parts' output, and the reminder for backup only"):
        context = prompt(world.home, "Go on.", session=SESSIONS["HUB"]).context
        assert "This chat is the coordinator, HUB." in context, context
        reminders = [line for line in context.splitlines() if line.startswith("Gap step")]
        assert reminders == ["Gap step backup waits for this chat to stop. Run hub-restart for it at a safe point."], \
            context
    with and_("the plan still works, names backup with its own wait, and logs the two it skips"):
        planned = world.restart("plan", "--caller", SESSIONS["HUB"]).stdout
        assert "After HUB stops, gap steps backup run for up to 70 s before it comes back." in planned, planned
        assert "gap step bad-needs is skipped, its needs field is not a map" in planned, planned
        assert "gap step bad-limit is skipped, its time limit is not a positive whole number" in planned, planned
    with when("the restart runs"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.3")
        _started, report, results = world.finish(begun)
    with then("backup ran, HUB is back, and neither malformed step ran or got a report line"):
        assert os.path.exists(marker)
        assert results["HUB"] == "restarted last (the calling chat): back", results["HUB"]
        assert "Gap step backup ok." in report and "bad-" not in report, report
        assert not any(os.path.exists(path) for path in bad_markers)
    with and_("they stay as they were, out of every list, so a fixed file and a new arm are the only way back"):
        assert sorted(os.listdir(gap_folder(world, "armed"))) == ["bad-limit.json", "bad-needs.json"]
        assert armed_ids(world) == []
        assert gap_tool(world, "budget", "--stopped", "HUB").stdout.strip() == "0"


def test_gap_steps_are_skipped_when_the_run_or_the_switch_says_so_and_still_run_for_a_caller_exited_by_hand(
        world, tmp_path):
    marker = str(tmp_path / "backup-ran.json")
    skipped = "Gap steps backup for HUB are skipped, because gap steps are off for this run."
    with given("HUB runs in tmux, with backup armed for it"):
        world.start("HUB", "tmux")
        arm(world, {"backup": write_step(world, "backup", [python_step(str(tmp_path), "marker.py", MARKER, marker)],
                                         5)})
    with when("the restart runs with --no-gap-steps"):
        begun = world.begin("--no-upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.3", "--no-gap-steps")
        _started, report, results = world.finish(begun)
    with then("the plan, the report and the resume prompt say the steps were skipped, and backup did not run"):
        assert "  " + skipped in run_log(begun)
        assert skipped in report
        assert f"the restart run is done. {skipped[:-1]}. Read" in resume_prompts(world, "HUB")[-1]
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert not os.path.exists(marker) and armed_ids(world) == ["backup"]
    with when("the restart.gap_steps switch is off and the restart runs again"):
        wait_for(lambda: world.record("HUB"), "HUB's new record")
        world.home.step("off", "restart.gap_steps")
        begun = world.begin("--no-upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.3")
        _started, report, results = world.finish(begun)
    with then("the steps are skipped the same way"):
        assert skipped in report and "  " + skipped in run_log(begun)
        assert len(resume_prompts(world, "HUB")) == 2 and skipped[:-1] in resume_prompts(world, "HUB")[-1]
        assert not os.path.exists(marker) and armed_ids(world) == ["backup"]
    with given("the switch is on again, and WEB is busy and ready"):
        wait_for(lambda: world.record("HUB"), "HUB's new record")
        world.home.step("on", "restart.gap_steps")
        world.start("WEB", "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
    with when("the user exits HUB by hand while the run waits on WEB"):
        begun = world.begin("--no-upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.status("WEB", "idle")
        _started, report, results = world.finish(begun)
    with then("HUB still gets its gap: backup ran, and HUB is back with the ok line"):
        assert "HUB: exited by hand, so it is resumed in its tab" in run_log(begun)
        assert os.path.exists(marker)
        assert "Gap step backup ok." in report
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert "the restart run is done. Gap step backup ok. Read" in resume_prompts(world, "HUB")[-1]


def test_arming_needs_the_exact_rule_and_a_waiting_chat_is_reminded_once_then_quiet_until_revoked(world, tmp_path):
    reminder = "Gap step backup waits for this chat to stop. Run hub-restart for it at a safe point."
    settings = os.path.join(world.home.root, ".claude", "settings.json")
    with given("a step for HUB is written and settings.json has no rule for it"):
        allow(world, "Bash(ls)")
        rule = write_step(world, "backup", [python_step(str(tmp_path), "marker.py", MARKER, "/dev/null")], 5)
        assert rule == f"Bash(python3 -I {runner_path(world)} arm backup {digest_in(rule)})"
    with when("it is armed"):
        refused = gap_tool(world, "arm", "backup", digest_in(rule), check=False)
    with then("arming is refused and names the exact rule"):
        assert refused.returncode == 1
        assert f"Not armed, the exact allow rule is not in settings.json ({rule})" in refused.stderr
        assert armed_ids(world) == []
    with when("the rule is in settings.json and it is armed"):
        arm(world, {"backup": rule})
    with then("HUB's next prompt gets one reminder, its second prompt none, and WEB's prompt none"):
        assert reminder_lines(world, "HUB") == [reminder]
        assert reminder_lines(world, "HUB") == []
        assert reminder_lines(world, "WEB") == []
    with when("31 minutes pass since that reminder"):
        reminded = gap_folder(world, "reminded", "backup.json")
        record = json.load(open(reminded))
        with open(reminded, "w") as handle:
            json.dump({**record, "at": record["at"] - 31 * 60}, handle)
    with then("HUB is reminded once more, then quiet again"):
        assert reminder_lines(world, "HUB") == [reminder]
        assert reminder_lines(world, "HUB") == []
    with when("the step is armed again"):
        arm(world, {"backup": rule})
    with then("the new arm reminds once"):
        assert reminder_lines(world, "HUB") == [reminder]
    with when("the switch is off and 31 minutes pass"):
        world.home.step("off", "restart.gap_steps")
        record = json.load(open(reminded))
        with open(reminded, "w") as handle:
            json.dump({**record, "at": record["at"] - 31 * 60}, handle)
    with then("no reminder is given"):
        assert reminder_lines(world, "HUB") == []
    with when("the step file changes after its rule was approved, and it is armed"):
        world.home.step("on", "restart.gap_steps")
        path = gap_folder(world, "steps", "backup.json")
        step = json.load(open(path))
        with open(path, "w") as handle:
            json.dump({**step, "limit_seconds": 500}, handle)
        changed = gap_tool(world, "arm", "backup", digest_in(rule), check=False)
    with then("arming is refused, as the file no longer matches the approved hash"):
        assert "Not armed, its step file does not match the approved hash" in changed.stderr
        with open(path, "w") as handle:
            json.dump(step, handle)
    with when("the step is revoked"):
        before = open(settings, "rb").read()
        revoked = gap_tool(world, "revoke", "backup").stdout
    with then("settings.json is left byte for byte, the output names the rule to remove, and nothing is armed"):
        assert open(settings, "rb").read() == before
        assert rule in revoked and "settings.json was not changed" in revoked
        assert armed_ids(world) == []
        assert reminder_lines(world, "HUB") == []
    with and_("it can never be armed again"):
        again = gap_tool(world, "arm", "backup", digest_in(rule), check=False)
        assert "Not armed, step backup is in revoked/ and never runs again" in again.stderr


# pure checks

def load(path, module_name):
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_runner_uses_only_the_standard_library_and_finds_the_folders_hub_uses(monkeypatch):
    runner_file = os.path.join(PLUGIN, "parts", "restart", "gap_steps.py")
    with given("the runner's source"):
        tree = ast.parse(open(runner_file).read())
    with then("every module it imports is in the standard library"):
        imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                    for alias in node.names}
        imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom) and node.module}
        assert imported and imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
        assert not any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree))
    with and_("its state and Claude Code folders equal hub's own, with and without CLAUDE_CONFIG_DIR"):
        monkeypatch.syspath_prepend(os.path.join(PLUGIN, "lib"))
        from hub import files, links
        runner = load(runner_file, "gap_steps_under_test")
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
        assert runner.state_folder() == files.state_path(os.path.join("restart", "gap"))
        assert runner.claude_folder() == links.claude_dir()
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", os.path.join(os.environ["HOME"], "other-claude"))
        assert runner.claude_folder() == links.claude_dir() == os.path.join(os.environ["HOME"], "other-claude")


def test_restart_keeps_one_allow_check_and_bounds_the_gap_and_its_lines():
    restart_file = os.path.join(PLUGIN, "parts", "restart", "restart.py")
    with given("restart.py"):
        source = open(restart_file).read()
        restart = load(restart_file, "restart_under_test")
    with then("it has no allow check of its own: the leftovers command uses the runner's"):
        assert "def allow_rule_in" not in source and "def claude_settings" not in source
        assert restart.GAP.command_allowed.__module__ == "hub_part_restart_gap_steps"
    with and_("the gap waits for the limits plus a minute, never more than 15 minutes"):
        assert restart.gap_wait(10) == 70 and restart.gap_wait(3600) == 900
    with and_("a step the result file lacks is reported as cut off, after the ones it holds"):
        assert restart.gap_result_lines(["a", "b"], {"steps": [{"id": "a", "status": "ok"}]}) == [
            "Gap step a ok.", "Gap step b failed, cut off, the gap ended before it finished."]
        assert restart.gap_result_lines(["a"], None) == [
            "Gap step a failed, cut off, the gap ended before it finished."]
    with and_("the resume note joins the lines with one full stop between them"):
        assert restart.gap_note("", ["Gap step a ok.", "Gap step b failed, x."]) == \
            ". Gap step a ok. Gap step b failed, x"
        assert restart.gap_note(", with an upgrade", []) == ", with an upgrade"
    with and_("only a clean sweep counts as nothing left"):
        assert restart.left_groups(0, "none left\n") == []
        assert restart.left_groups(3, "left: 4120, 4188\n") == ["4120, 4188"]
        assert restart.left_groups(124, "") == ["unknown, the sweep exited 124"]


def test_a_group_left_with_only_a_zombie_counts_as_gone_where_proc_shows_it():
    runner = load(os.path.join(PLUGIN, "parts", "restart", "gap_steps.py"), "gap_steps_zombie_check")
    with given("a process in its own group that has exited, and that no parent has reaped yet"):
        process = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        try:
            wait_for(lambda: not alive(process.pid), "the process to exit")
            with then("where /proc lists process states, as on Linux, the runner counts its group as gone"):
                if os.path.isdir("/proc"):
                    assert not runner.group_alive(process.pid)
        finally:
            process.wait()
    with and_("once it is reaped, the group is gone everywhere"):
        assert not runner.group_alive(process.pid)
    with and_("a group that still runs counts as alive"):
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        try:
            assert runner.group_alive(sleeper.pid)
        finally:
            sleeper.kill()
            sleeper.wait()


def test_a_group_that_proc_does_not_list_counts_as_alive_and_a_name_that_is_not_utf8_is_read():
    runner = load(os.path.join(PLUGIN, "parts", "restart", "gap_steps.py"), "gap_steps_proc_check")
    with given("a group that still runs, and a /proc listing that shows none of its processes"):
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        runner.group_states = lambda _group: []
        try:
            with then("the group counts as alive, since the kernel still knows it"):
                assert runner.group_alive(sleeper.pid)
        finally:
            sleeper.kill()
            sleeper.wait()
    with and_("a stat line whose process name is not UTF-8 still gives its state, parent and group"):
        assert runner.stat_fields(b"4120 (gr\xff\xfe) S 1 4120 4120 0 -1") == ["S", "1", "4120"]
        assert runner.stat_fields(b"4120 no name") is None


def test_the_restart_and_the_prompt_survive_any_error_from_the_gap_steps(tmp_path, monkeypatch):
    restart = load(os.path.join(PLUGIN, "parts", "restart", "restart.py"), "restart_gap_errors")
    handler = load(os.path.join(PLUGIN, "parts", "restart", "handler.py"), "restart_handler_gap_errors")
    run = restart.Run(argparse.Namespace(no_gap_steps=False), str(tmp_path), {"restart.gap_steps": "on"})
    row = {"name": "HUB", "session": SESSIONS["HUB"], "kind": "background"}

    def broken(*_args, **_kwargs):
        raise TypeError("a broken step")

    with given("the runner can not list its armed steps"):
        monkeypatch.setattr(restart.GAP, "armed", broken)
    with then("the plan gets no steps, and the gap runs none and lets the chat back"):
        assert restart.armed_for("HUB") == []
        assert run.gap(row) == ([], [])
    with given("the steps list, but working out the wait fails before any step starts"):
        monkeypatch.setattr(restart, "armed_for", lambda _name: [{"id": "backup", "limit_seconds": 5}])
        monkeypatch.setattr(restart, "gap_wait", broken)
    with then("the gap does not raise: it keeps the chat down with the error in place of the groups"):
        assert run.gap(row) == ([], ["unknown, the gap failed (TypeError: a broken step)"])
    with and_("a time limit that is not a number adds nothing to the wait"):
        assert restart.gap_budget([{"limit_seconds": "5"}, {"limit_seconds": True}, {"limit_seconds": 10}]) == 10
    with given("the runner raises on a prompt"):
        monkeypatch.setattr(handler, "load", lambda *_args: argparse.Namespace(reminders=broken))
    with then("the prompt gets no reminder and no error"):
        assert handler.gap_reminders(SESSIONS["HUB"]) == []

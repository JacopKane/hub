"""A restart goes by each chat's newest answer, and work a chat released never holds it.

- A ready or hold a chat gives while the run waits on it counts at once. A hold ends the wait, and a ready that
  releases the chat's jobs lets the run stop it.
- When the ready names the jobs the chat ran, only a job started after it takes the release back. A prompt alone
  does not, since a chat gets replies of other chats all the time.
- Timers and watches are not on the task list, but Claude Code's footer counts them. They never hold a chat that
  said its jobs may stop. A publish of an artifact watches it too. A ready keeps what the footer counted then, and
  when the footer counts more, work started after the ready, and it holds the chat.
- A chat that is not ready at its first try waits at the end. The chats that stopped come back first, after the
  upgrade, so no chat stays down while another one is slow. Once a chat is down, the next one gets no first try.
- The run lets its lock go before it waits for the calling chat, so a second run can start meanwhile. That run
  leaves the calling chat, which the first run still waits to stop. A resume, a close or a closed chat's timer
  still sees the first run going on, so none of them starts a second copy of the calling chat. A hold the
  calling chat gives while the first run waits stays for that run, even when the second run uses up the rest.
- With the task list off, or when it can not be read, a prompt after a ready still takes the release back. The
  scenario for the list being off is in test_restart.py.
- A run that waits for its calling chat never holds up a run the coordinator's check starts for other chats, and a
  reload leaves that calling chat too.
- A pending mark of a run that has ended, even one not yet reaped or whose pid went to another program, keeps no
  chat out of the next run.
- The run uses up a ready it took in while it waited, and a ready the chat gives after that stays.

These drive the real restart against the terminal fakes from test_restart.py.
"""
import glob
import json
import os
import subprocess
import sys
import time

import pytest

from chats import SESSIONS
from dialogs import _send
from steps import and_, given, then, when
from test_restart import (World, end_turn_and_wake, open_task, prompt_input, run_log, set_busy, steps_of, touched,
                          wait_for)
from test_restart_resume import tool_call


# GARDEN, SHED and PORCH need session ids here, but other tests start them by name. So each test adds the ids to
# the shared table, and pytest takes them out after.
OWN_SESSIONS = {"GARDEN": "00000000-0000-4000-8000-0000000000e1", "SHED": "00000000-0000-4000-8000-0000000000e2",
                "PORCH": "00000000-0000-4000-8000-0000000000e3"}


@pytest.fixture
def world(home, tmp_path, monkeypatch):
    for name, session in OWN_SESSIONS.items():
        monkeypatch.setitem(SESSIONS, name, session)
    made = World(home, tmp_path)
    yield made
    made.close()


def stored_answer(world, name):
    path = os.path.join(world.home.state, "restart", "answers", SESSIONS[name] + ".json")
    if not os.path.exists(path):
        return None
    with open(path) as handle:
        return json.load(handle)


# What a resume, a close and a closed chat's timer ask before they start a chat (chats_cli.restart_runs and
# schedule_cli.restart_busy): the pid of the restart that runs now, or None.
RUN_GOES_ON = "import sys; sys.path.insert(0, sys.argv[1]); import restart; print(restart.running_now())"


def run_goes_on(world):
    printed = world.home.run([sys.executable, "-I", "-c", RUN_GOES_ON,
                              os.path.join(world.home.plugin, "parts", "restart")]).stdout.strip()
    return None if printed == "None" else int(printed)


def timers_and_an_artifact(world, name, timers=3, artifacts=1):
    """The chat sets repeating timers, which its last reply end noted, and publishes artifacts, each of which it then
    watches for comments. Neither is on the task list."""
    crons = [{"id": f"0b12{number:04d}", "schedule": f"*/{number + 5} * * * *", "recurring": True,
              "prompt": f"Water bed {number}"} for number in range(timers)]
    _send(world.home, "Stop", "Stop.json", SESSIONS[name], session_crons=crons)
    with open(world.record(name)["transcript_path"], "a") as handle:
        for number in range(artifacts):
            slug = f"00000000-0000-4000-8000-5eed{number:08d}"
            handle.write(tool_call("mcp__moon-rover__publish_version", {"title": f"Bed {number}", "content": "<p>"},
                                   result=json.dumps({"slug": slug})))


def prompt(world, name, text):
    """A prompt reaches the chat, such as a reply of another chat, and the prompt hook runs in it."""
    world.home.send("claude_code", "UserPromptSubmit", prompt_input(world.home, name, prompt=text))


def test_a_round_goes_by_each_chats_newest_answer_and_timers_never_hold_a_chat_that_released_its_jobs(world):
    with given("the task list is on, GARDEN runs three timers and watches an artifact it published, which the task "
               "list does not show, SHED runs a shell and PORCH a monitor, both on the task list"):
        world.home.step("on", "task_list")
        world.status("GARDEN", "4 background tasks", ".footer")
        world.status("SHED", "1 shell", ".footer")
        world.status("PORCH", "1 monitor", ".footer")
        for name in ("GARDEN", "SHED", "PORCH", "DOCS"):
            world.start(name, "tmux")
        timers_and_an_artifact(world, "GARDEN")
        open_task(world, "SHED", "shell-shed")
        open_task(world, "PORCH", "monitor-porch")
    with and_("GARDEN answers that its jobs may stop, and then a reply from SHED prompts it"):
        world.answer("GARDEN", "ready", "--jobs-may-stop")
        assert stored_answer(world, "GARDEN")["jobs"] == []
        prompt(world, "GARDEN", "Reply from SHED: the build is done.")
    with and_("DOCS answers that its jobs may stop while it runs one timer, and then starts a job hub does not track"):
        timers_and_an_artifact(world, "DOCS", timers=1, artifacts=0)
        world.status("DOCS", "1 background task", ".footer")
        world.answer("DOCS", "ready", "--jobs-may-stop")
        world.status("DOCS", "2 background tasks", ".footer")
        docs_pid = world.record("DOCS")["pid"]
    with and_("SHED and PORCH answer ready but do not let their jobs stop"):
        world.answer("SHED", "ready")
        world.answer("PORCH", "ready")
        porch_pid = world.record("PORCH")["pid"]
    with when("the restart runs, and while it waits SHED says its shell may stop and PORCH answers hold"):
        # DOCS comes first and waits out its half minute, as its new job may end, so SHED and PORCH come after it
        begun = world.begin("--no-upgrade", "--wait", "0.5")
        late = {"SHED": ("ready", "--jobs-may-stop"), "PORCH": ("hold", "the export still runs")}
        while late:
            waiting = wait_for(lambda: [name for name in late if f"{name}: waiting" in run_log(begun)],
                               "SHED or PORCH to be waited on", seconds=120)
            for name in waiting:
                world.answer(name, *late.pop(name))
            if "PORCH" in waiting:
                # The hold ends the wait at its next look, well before the half minute of the wait runs out
                wait_for(lambda: "PORCH: held" in run_log(begun), "PORCH's hold to end its wait", seconds=20)
        started, report, results = world.finish(begun)
    with then("GARDEN is restarted, since only its timers and watch run and it released them"):
        assert results["GARDEN"] == "back", results
    with and_("SHED is restarted by its newer ready"):
        assert results["SHED"] == "back", results
    with and_("DOCS is held, since its footer counts more than at its ready, and still runs"):
        assert results["DOCS"].startswith("HELD") and "background work is running" in results["DOCS"], results
        assert touched(world, "DOCS") == [] and world.record("DOCS")["pid"] == docs_pid
    with and_("PORCH is held by its hold, and still runs"):
        assert results["PORCH"] == "HELD, not restarted: it answered hold: the export still runs", results
        assert touched(world, "PORCH") == [] and world.record("PORCH")["pid"] == porch_pid
    with and_("the run used up SHED's newer ready, and PORCH's hold stays for the next round"):
        assert stored_answer(world, "SHED") is None
        assert stored_answer(world, "PORCH")["answer"] == "hold"


def test_the_calling_chat_with_timers_and_a_watch_restarts_after_the_user_prompts_it_past_its_ready(world):
    with given("the task list is on, and HUB is idle in tmux with three timers and a watched artifact in its footer"):
        world.home.step("on", "task_list")
        world.status("HUB", "4 background tasks", ".footer")
        world.start("HUB", "tmux")
        timers_and_an_artifact(world, "HUB")
        world.status("HUB", "idle")
        wait_for(lambda: (world.row("HUB") or {}).get("status") == "idle", "HUB to be idle")
    with and_("HUB answers that its jobs may stop, and the user then prompts it"):
        world.answer("HUB", "ready", "--jobs-may-stop")
        prompt(world, "HUB", "Restart everything now.")
    with when("HUB restarts itself"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--no-upgrade", "--wait", "0.1")
    with then("it is restarted, since its ready named every job it ran and it started none after"):
        assert results["HUB"] == "restarted last (the calling chat): back", results


def test_chats_that_stopped_come_back_after_the_upgrade_while_a_slow_chat_waits_at_the_end(world):
    world.home.env["HUB_RESTART_FIRST_TRY"] = "2"
    with given("GARDEN is in the middle of a long turn and SHED is idle, and both answered ready"):
        for name in ("GARDEN", "SHED"):
            world.start(name, "tmux")
        set_busy(world, "GARDEN")
        for name in ("GARDEN", "SHED"):
            world.answer(name, "ready")
    with when("a restart with an upgrade runs, with a wait of a minute"):
        begun = world.begin("--upgrade", "--wait", "1")
    with then("SHED is stopped, Claude Code is upgraded and SHED comes back, while GARDEN's turn still runs"):
        wait_for(lambda: touched(world, "SHED") == ["stop", "resume"], "SHED to come back", seconds=60)
        assert touched(world, "GARDEN") == []
        assert "GARDEN: not ready yet, so it is tried again after the others" in run_log(begun)
    with when("GARDEN's turn ends"):
        world.status("GARDEN", "idle")
        started, report, results = world.finish(begun)
    with then("GARDEN is stopped and comes back on the new version, and both are back"):
        assert steps_of(world.events(begun[0]), {"GARDEN", "SHED"}) == [
            ("stop", "SHED"), ("upgrade", None), ("resume", "SHED"), ("stop", "GARDEN"), ("resume", "GARDEN")]
        assert results == {"GARDEN": "back", "SHED": "back"}, results


def test_a_second_run_can_start_while_the_first_waits_for_its_calling_chat_and_leaves_that_chat(world):
    with given("HUB is in the middle of a turn and SHED is idle, and both answered ready"):
        for name in ("HUB", "SHED"):
            world.start(name, "tmux")
        set_busy(world, "HUB")
        for name in ("HUB", "SHED"):
            world.answer(name, "ready")
    with when("HUB restarts only itself, and the run waits for its turn to end"):
        first = world.begin("--caller", SESSIONS["HUB"], "--only", "HUB", "--no-upgrade", "--wait", "1")
        wait_for(lambda: "HUB: not now" in run_log(first), "the run to wait for HUB", seconds=60)
    with then("a resume, a close or a closed chat's timer still sees a restart going on, though its lock is free"):
        first_run = run_goes_on(world)
        assert first_run is not None
    with when("a second restart runs meanwhile"):
        second = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("the second run was not refused, it restarted SHED and left HUB to the first run"):
        assert second[2]["SHED"] == "back", second[2]
        assert second[2]["HUB"] == "another restart waits to stop it at the end of its turn", second[2]
    with and_("after the second run ended, the first one still shows as going on"):
        assert run_goes_on(world) == first_run
    with when("HUB's turn ends"):
        world.status("HUB", "idle")
        started, report, results = world.finish(first)
    with then("the first run restarts HUB, and no restart shows as going on any more"):
        assert results["HUB"] == "restarted last (the calling chat): back", results
        assert run_goes_on(world) is None


# The coordinator's check starting the restart a chat is due, as check_cli.check does for its due work
CHECK_STARTS = ("import json, sys; sys.path[:0] = sys.argv[1:3]; import check_cli; "
                "check_cli.start_runs(json.loads(sys.argv[3]), sys.argv[4])")
# The chats a reload by the given calling chat would look at
RELOAD_LOOKS_AT = ("import argparse, json, os, sys; sys.path.insert(0, sys.argv[1]); import restart; "
                   "rows = restart.reload_rows(argparse.Namespace(caller=sys.argv[2], only=None), "
                   "restart.flag_values(os.getcwd()), restart.fresh_listing()); "
                   "print(json.dumps(sorted(row['name'] for row in rows)))")


def due_runs(world):
    return sorted(glob.glob(os.path.join(world.home.state, "restart", "*-due", "result.json")))


def test_a_run_that_waits_for_its_calling_chat_holds_up_no_check_run_and_a_reload_leaves_that_chat(world):
    with given("GARDEN is in the middle of a turn and SHED is idle, and both answered ready"):
        for name in ("GARDEN", "SHED"):
            world.start(name, "tmux")
        set_busy(world, "GARDEN")
        for name in ("GARDEN", "SHED"):
            world.answer(name, "ready")
    with when("GARDEN restarts only itself, and the run waits for its turn to end"):
        first = world.begin("--caller", SESSIONS["GARDEN"], "--only", "GARDEN", "--no-upgrade", "--wait", "1")
        wait_for(lambda: "GARDEN: not now" in run_log(first), "the run to wait for GARDEN", seconds=60)
    with and_("the coordinator's check starts the restart SHED is due"):
        due = [{"verb": "run", "name": "SHED", "session": SESSIONS["SHED"]}]
        world.home.run([sys.executable, "-I", "-c", CHECK_STARTS, os.path.join(world.home.plugin, "lib"),
                        os.path.join(world.home.plugin, "parts", "coordinator"), json.dumps(due), SESSIONS["HUB"]])
    with then("that run starts now and restarts SHED, while the first run still waits for GARDEN"):
        wait_for(lambda: due_runs(world), "the check's run to end", seconds=60)
        assert touched(world, "SHED") == ["stop", "resume"]
        assert touched(world, "GARDEN") == [] and "GARDEN: not now" in run_log(first)
    with when("SHED plans a reload of every chat meanwhile"):
        printed = world.home.run([sys.executable, "-I", "-c", RELOAD_LOOKS_AT,
                                  os.path.join(world.home.plugin, "parts", "restart"), SESSIONS["SHED"]]).stdout
    with then("the reload leaves GARDEN, which the first run waits to stop"):
        assert "GARDEN" not in json.loads(printed), printed
    with when("GARDEN's turn ends"):
        world.status("GARDEN", "idle")
        started, report, results = world.finish(first)
    with then("the first run restarts GARDEN"):
        assert results["GARDEN"] == "restarted last (the calling chat): back", results


def test_a_hold_the_calling_chat_gives_while_its_run_waits_outlasts_a_second_run_of_every_chat(world):
    with given("HUB is in the middle of a turn and SHED is idle, and both answered ready"):
        for name in ("HUB", "SHED"):
            world.start(name, "tmux")
        set_busy(world, "HUB")
        for name in ("HUB", "SHED"):
            world.answer(name, "ready")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts only itself, and its turn ends but a hook wakes it at once"):
        first = world.begin("--caller", SESSIONS["HUB"], "--only", "HUB", "--no-upgrade", "--wait", "1")
        wait_for(lambda: "HUB: not now" in run_log(first), "the run to wait for HUB", seconds=60)
        end_turn_and_wake(world, "HUB")
        time.sleep(5)  # past the settle hold, so the run looks again only at HUB's next turn end
    with and_("while the run waits for that turn end, HUB answers hold"):
        world.answer("HUB", "hold", "the release notes are half written")
    with and_("a second restart of every chat runs to its end meanwhile"):
        second = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("the second run left HUB, and HUB's hold is still there for the first run"):
        assert second[2]["SHED"] == "back" and touched(world, "HUB") == [], second[2]
        assert stored_answer(world, "HUB")["answer"] == "hold"
    with when("HUB's turn ends"):
        world.status("HUB", "idle")
        started, report, results = world.finish(first)
    with then("the first run holds HUB by its hold"):
        assert results["HUB"] == "HELD, not restarted: it answered hold: the release notes are half written", results
        assert world.record("HUB")["pid"] == hub_pid and "stop" not in touched(world, "HUB")


def test_once_a_chat_is_down_for_the_upgrade_a_slow_chat_gets_no_first_try_before_it_comes_back(world):
    world.home.env["HUB_RESTART_FIRST_TRY"] = "50"
    with given("GARDEN is idle and SHED is in the middle of a long turn, and both answered ready"):
        for name in ("GARDEN", "SHED"):
            world.start(name, "tmux")
        set_busy(world, "SHED")
        for name in ("GARDEN", "SHED"):
            world.answer(name, "ready")
    with when("a restart with an upgrade runs, with a wait of a minute and a first try of 50 seconds"):
        begun = world.begin("--upgrade", "--wait", "1")
    with then("GARDEN is stopped, upgraded and back well before SHED's first try could have ended"):
        wait_for(lambda: touched(world, "GARDEN") == ["stop", "resume"], "GARDEN to come back", seconds=30)
        assert touched(world, "SHED") == []
        assert "SHED: not ready yet, so it is tried again after the others" in run_log(begun)
    with when("SHED's turn ends"):
        world.status("SHED", "idle")
        started, report, results = world.finish(begun)
    with then("SHED is stopped and comes back on the new version, and both are back"):
        assert steps_of(world.events(begun[0]), {"GARDEN", "SHED"}) == [
            ("stop", "GARDEN"), ("upgrade", None), ("resume", "GARDEN"), ("stop", "SHED"), ("resume", "SHED")]
        assert results == {"GARDEN": "back", "SHED": "back"}, results


def test_a_prompt_after_a_ready_takes_its_release_back_when_the_task_list_can_not_be_read(world):
    with given("the task list is on, and WEB and DOCS each have a shell running and answered that it may stop"):
        world.home.step("on", "task_list")
        for name in ("WEB", "DOCS"):
            world.status(name, "1 shell", ".footer")
            world.start(name, "tmux")
            open_task(world, name, f"shell-{name.lower()}")
            world.answer(name, "ready", "--jobs-may-stop")
    with and_("WEB then gets a new prompt, which may have started another shell"):
        prompt(world, "WEB", "Start the export now.")
        web_pid = world.record("WEB")["pid"]
    with and_("a file on the task list is broken, so hub can not tell which jobs run now"):
        with open(os.path.join(world.home.state, "task_list", "tasks", "broken.json"), "w") as handle:
            handle.write("{not json")
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("WEB is held because of its shell, as the prompt may have started it, and it still runs"):
        assert results["WEB"].startswith("HELD") and "background work is running" in results["WEB"], results
        assert world.record("WEB")["pid"] == web_pid and touched(world, "WEB") == []
    with and_("DOCS, which got no new prompt, is restarted"):
        assert results["DOCS"] == "back", results


def zombie(pid):
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.startswith("Z")


def write_mark(world, name, **mark):
    path = os.path.join(world.home.state, "restart", "pending", SESSIONS[name] + ".json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        json.dump({"session": SESSIONS[name], "started": 1, **mark}, handle)


def planned(world):
    return {row["name"]: row for row in json.loads(world.restart("plan", "--json").stdout)}


def test_a_pending_mark_left_by_a_run_that_ended_keeps_no_chat_out_even_unreaped_or_with_its_pid_reused(world):
    with given("SHED and DOCS are idle and answered ready"):
        for name in ("SHED", "DOCS"):
            world.start(name, "tmux")
            world.answer(name, "ready")
    with and_("DOCS's pending mark names a run whose pid another program got since, with another start time"):
        other = subprocess.Popen(["sleep", "60"])
        write_mark(world, "DOCS", pid=other.pid, start="Thu Jan  1 00:00:00 1970")
    with and_("SHED's pending mark names a run that has ended, but whose process was not reaped yet"):
        ended = subprocess.Popen(["true"])
        try:
            wait_for(lambda: zombie(ended.pid), "the run's process to end unreaped")
            write_mark(world, "SHED", pid=ended.pid)
            with when("the restart makes its plan"):
                rows = planned(world)
        finally:
            ended.wait()
            other.kill()
            other.wait()
    with then("SHED and DOCS are planned for a restart and not left to the run that ended"):
        for name in ("SHED", "DOCS"):
            assert rows[name]["why"] != "another restart waits to stop it at the end of its turn", rows[name]
            assert rows[name]["action"] != "leave", rows[name]


def test_a_ready_given_after_the_run_took_in_an_earlier_one_stays_for_the_next_round(world):
    with given("the task list is on, HUB is in the middle of a turn, and SHED runs a shell"):
        world.home.step("on", "task_list")
        world.status("SHED", "1 shell", ".footer")
        for name in ("HUB", "SHED"):
            world.start(name, "tmux")
        set_busy(world, "HUB")
        open_task(world, "SHED", "shell-shed")
    with and_("both answered ready, and SHED did not let its shell stop"):
        for name in ("HUB", "SHED"):
            world.answer(name, "ready")
    with when("HUB restarts every chat, and while the run waits on SHED it says its shell may stop"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--no-upgrade", "--wait", "1")
        wait_for(lambda: "SHED: waiting" in run_log(begun), "SHED to be waited on", seconds=60)
        world.answer("SHED", "ready", "--jobs-may-stop")
        taken_in = stored_answer(world, "SHED")["time"]
    with and_("SHED comes back, and while the run waits for HUB it answers ready for the next round"):
        wait_for(lambda: touched(world, "SHED") == ["stop", "resume"], "SHED to come back", seconds=60)
        wait_for(lambda: "HUB: not now" in run_log(begun), "the run to wait for HUB", seconds=60)
        world.answer("SHED", "ready")
        later = stored_answer(world, "SHED")["time"]
    with when("HUB's turn ends"):
        world.status("HUB", "idle")
        started, report, results = world.finish(begun)
    with then("both are restarted"):
        assert results["SHED"] == "back", results
        assert results["HUB"] == "restarted last (the calling chat): back", results
    with and_("the run used up the ready it took in, and SHED's later ready stays"):
        assert later > taken_in
        assert stored_answer(world, "SHED")["time"] == later


def test_a_ready_keeps_the_footer_count_so_only_a_job_started_after_it_holds_the_chat(world):
    with given("the task list is on, and SHED and PORCH each run two shells the task list does not show"):
        world.home.step("on", "task_list")
        for name in ("SHED", "PORCH"):
            world.status(name, "2 shells", ".footer")
            world.start(name, "tmux")
    with and_("both answer that their jobs may stop, and each ready keeps the two shells its footer counted"):
        for name in ("SHED", "PORCH"):
            world.answer(name, "ready", "--jobs-may-stop")
            assert stored_answer(world, name)["footer_jobs"] == 2, name
    with and_("PORCH then starts a third shell"):
        world.status("PORCH", "3 shells", ".footer")
        porch_pid = world.record("PORCH")["pid"]
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("SHED is restarted, since it released the shells it ran at its ready"):
        assert results["SHED"] == "back", results
    with and_("PORCH is held by the shell it started after its ready, and still runs"):
        assert results["PORCH"].startswith("HELD") and "background work is running" in results["PORCH"], results
        assert touched(world, "PORCH") == [] and world.record("PORCH")["pid"] == porch_pid

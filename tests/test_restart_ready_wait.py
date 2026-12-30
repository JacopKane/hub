"""A restart goes by each chat's newest answer, and work a chat released never holds it.

- A ready or hold a chat gives while the run waits on it counts at once. A hold ends the wait, and a ready that
  releases the chat's jobs lets the run stop it.
- When the ready names the jobs the chat ran, only a job started after it takes the release back. A prompt alone
  does not, since a chat gets replies of other chats all the time.
- Timers and watches are not on the task list, but Claude Code's footer counts them. They never hold a chat that
  said its jobs may stop.
- A chat that is not ready at its first try waits at the end. The chats that stopped come back first, after the
  upgrade, so no chat stays down while another one is slow.
- The run lets its lock go before it waits for the calling chat, so a second run can start meanwhile. That run
  leaves the calling chat, which the first run still waits to stop.
- With the task list off a ready names no jobs, so a prompt after it still takes the release back. The scenario
  for that is in test_restart.py.

These drive the real restart against the terminal fakes from test_restart.py.
"""
import json
import os

import pytest

from chats import SESSIONS
from steps import and_, given, then, when
from test_restart import World, open_task, prompt_input, run_log, set_busy, steps_of, touched, wait_for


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


def prompt(world, name, text):
    """A prompt reaches the chat, such as a reply of another chat, and the prompt hook runs in it."""
    world.home.send("claude_code", "UserPromptSubmit", prompt_input(world.home, name, prompt=text))


def test_a_round_goes_by_each_chats_newest_answer_and_timers_never_hold_a_chat_that_released_its_jobs(world):
    with given("the task list is on, GARDEN runs three timers and a watch, which the task list does not show, "
               "SHED runs a shell and PORCH a monitor, both on the task list"):
        world.home.step("on", "task_list")
        world.status("GARDEN", "4 background tasks", ".footer")
        world.status("SHED", "1 shell", ".footer")
        world.status("PORCH", "1 monitor", ".footer")
        for name in ("GARDEN", "SHED", "PORCH"):
            world.start(name, "tmux")
        open_task(world, "SHED", "shell-shed")
        open_task(world, "PORCH", "monitor-porch")
    with and_("GARDEN answers that its jobs may stop, and then a reply from SHED prompts it"):
        world.answer("GARDEN", "ready", "--jobs-may-stop")
        assert stored_answer(world, "GARDEN")["jobs"] == []
        prompt(world, "GARDEN", "Reply from SHED: the build is done.")
    with and_("SHED and PORCH answer ready but do not let their jobs stop"):
        world.answer("SHED", "ready")
        world.answer("PORCH", "ready")
        porch_pid = world.record("PORCH")["pid"]
    with when("the restart runs, and while it waits SHED says its shell may stop and PORCH answers hold"):
        begun = world.begin("--no-upgrade", "--wait", "1")
        late = {"SHED": ("ready", "--jobs-may-stop"), "PORCH": ("hold", "the export still runs")}
        while late:
            waiting = wait_for(lambda: [name for name in late if f"{name}: waiting" in run_log(begun)],
                               "SHED or PORCH to be waited on", seconds=60)
            for name in waiting:
                world.answer(name, *late.pop(name))
            if "PORCH" in waiting:
                # The hold ends the wait at its next look, well before the minute of the wait runs out
                wait_for(lambda: "PORCH: held" in run_log(begun), "PORCH's hold to end its wait", seconds=20)
        started, report, results = world.finish(begun)
    with then("GARDEN is restarted, since only its timers and watch run and it released them"):
        assert results["GARDEN"] == "back", results
    with and_("SHED is restarted by its newer ready"):
        assert results["SHED"] == "back", results
    with and_("PORCH is held by its hold, and still runs"):
        assert results["PORCH"] == "HELD, not restarted: it answered hold: the export still runs", results
        assert touched(world, "PORCH") == [] and world.record("PORCH")["pid"] == porch_pid
    with and_("the run used up SHED's newer ready, and PORCH's hold stays for the next round"):
        assert stored_answer(world, "SHED") is None
        assert stored_answer(world, "PORCH")["answer"] == "hold"


def test_the_calling_chat_with_timers_and_a_watch_restarts_after_the_user_prompts_it_past_its_ready(world):
    with given("the task list is on, and HUB is idle in tmux with three timers and a watch in its footer"):
        world.home.step("on", "task_list")
        world.status("HUB", "4 background tasks", ".footer")
        world.start("HUB", "tmux")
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
    with and_("a second restart runs meanwhile"):
        second = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("the second run was not refused, it restarted SHED and left HUB to the first run"):
        assert second[2]["SHED"] == "back", second[2]
        assert second[2]["HUB"] == "another restart waits to stop it at the end of its turn", second[2]
    with when("HUB's turn ends"):
        world.status("HUB", "idle")
        started, report, results = world.finish(first)
    with then("the first run restarts HUB"):
        assert results["HUB"] == "restarted last (the calling chat): back", results

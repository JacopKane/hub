"""The calling chat's self-restart no longer defers forever when it can not go quiet.

Today a calling chat that keeps being woken within its settle window is marked
HELD and never restarted, so a restart it started defers each attempt and
repeats until the user quiets it by hand. These scenarios cover the fix, a
three-rung escalation:

- rung 1, up to force_after, keeps the full settle hold (the old behaviour);
- rung 2, after force_after, stops at the first clean turn boundary without the
  hold, which loses no work since the boundary is a finished turn;
- rung 3, after hard_interrupt_after, when the only thing left is the caller's
  own streaming turn, presses Esc to end that turn, discards it, and notifies.

Every other reason to wait, a dialog, text in the box, an unsent draft or
unreleased background work, still holds the caller at every rung. A caller that
exited by hand but whose own tab is gone is resumed in the background.

These drive the real restart against the terminal fakes from test_restart.py.
"""
import json
import os
import sys
import time

import pytest

from chats import SESSIONS
from steps import and_, given, then, when
from test_restart import World, end_turn, end_turn_and_wake, run_log, set_busy, touched, wait_for  # noqa: F401
from test_restart_resume import a_row, make_run


# GARDEN and SHED need session ids here, but other tests start them by name. So each test adds the ids to the
# shared table, and pytest takes them out after.
OWN_SESSIONS = {"GARDEN": "00000000-0000-4000-8000-0000000000b2", "SHED": "00000000-0000-4000-8000-0000000000b3"}


@pytest.fixture
def world(home, tmp_path, monkeypatch):
    for name, session in OWN_SESSIONS.items():
        monkeypatch.setitem(SESSIONS, name, session)
    made = World(home, tmp_path)
    yield made
    made.close()


def assert_notified(world, words):
    """On macOS a notification with these words was shown. Elsewhere terminal.notify shows none."""
    shown = [call for call in world.osascript_calls() if "display notification" in call and words in call]
    if sys.platform == "darwin":
        assert shown, world.osascript_calls()
    else:
        assert shown == []


def interrupts(world, started, name="HUB"):
    return [line for line in world.events(started) if line["event"] == "interrupted" and line["name"] == name]


def kept_notices(world, name):
    path = os.path.join(world.home.state, "chat_notices", SESSIONS[name] + ".jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle if line.strip()]


def held_line(world, name, why, report):
    path = os.path.join(world.home.plugin, "parts", "restart", "text", "held_notice.md")
    with open(path, encoding="utf-8") as handle:
        return " ".join(handle.read().split()).format(name=name, verb="restarted", why=why, report=report)


def sent_only_the_held_line(world, name):
    """Whether the one line typed into the chat and sent is held_line.md, which a held caller with an empty box gets."""
    path = os.path.join(world.home.plugin, "parts", "restart", "text", "held_line.md")
    with open(path, encoding="utf-8") as handle:
        line = " ".join(handle.read().split())
    return [event["text"] for event in world.events() if event["event"] == "sent" and event.get("name") == name] \
        == [line]


def held_line_read(world, name):
    """Wait until the chat has read the Return after the held line. The run presses Return and goes on to write
    its result without waiting for the chat, so on a slow machine result.json can come first."""
    wait_for(lambda: "sent" in touched(world, name), f"{name} to read the held line's Return")


def held_why(result):
    assert result.startswith("HELD, not restarted: "), result
    return result.split(": ", 1)[1]


# rung 1: with force off, a caller rewoken inside the settle hold is held, and the user is told

def test_without_force_a_caller_rewoken_in_its_settle_window_is_held(world):
    world.home.env["HUB_RESTART_SETTLE"] = "6"
    with given("HUB runs busy in tmux, with the force and hard-interrupt rungs turned off"):
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        hub_pid = world.record("HUB")["pid"]
    with and_("the listing shows HUB idle a second before its Stop hook marks the turn end"):
        world.status("HUB", "1", ".hook-lag")
    with when("HUB restarts itself, its turn ends, and another hook wakes it within the settle window"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.1",
                            "--force-after", "999", "--hard-interrupt-after", "999")
        wait_for(lambda: "HUB: not now, busy" in run_log(begun), "the run to look at busy HUB")
        end_turn_and_wake(world, "HUB")
        started, report, results = world.finish(begun)
    with then("the boundary was missed inside the hold, so HUB stays up and is held, and nothing reached it"):
        assert results["HUB"].startswith("HELD")
        assert touched(world, "HUB") == []
        assert world.record("HUB")["pid"] == hub_pid
    with and_("a notification says HUB is held, so the hold is never silent"):
        assert_notified(world, "HUB is HELD, not restarted.")


# rung 2: after force_after the first clean turn boundary is taken, without the settle hold

def test_the_force_rung_restarts_a_caller_rewoken_inside_the_settle_hold(world):
    with given("HUB runs busy in tmux, the force point is set almost at once, and the settle hold is 10 s"):
        world.home.set_by("user", "restart.force_after_minutes", 0.001, check=False)
        world.home.env["HUB_RESTART_SETTLE"] = "10"
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself, its turn ends, and another hook wakes it at once"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.2")
        wait_for(lambda: "HUB: not now, busy" in run_log(begun), "the run to look at busy HUB")
        end_turn(world, "HUB")
        set_busy(world, "HUB")
    with and_("its next turn ends and it stays idle for 4 s, well short of the hold, before it wakes again"):
        end_turn(world, "HUB")
        time.sleep(4)
        set_busy(world, "HUB")
        started, report, results = world.finish(begun)
    with then("the clean boundary was taken without the hold, so HUB exited and came back, with no Esc"):
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert touched(world, "HUB") == ["stop", "resume"]
        assert not interrupts(world, started)
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid


def test_forcing_takes_a_clean_boundary_at_once_while_the_normal_rung_waits_the_settle_hold(monkeypatch, tmp_path):
    with given("a caller at a clean, idle boundary, with a measurable settle hold"):
        restart, run = make_run(monkeypatch, tmp_path, row_now=lambda row: {"pid": 111, "status": "idle"})
        monkeypatch.setattr(restart, "SETTLE", 0.5)
        monkeypatch.setattr(restart, "POLL", 0.02)
        row = a_row(shell=True, jobs_may_stop=False)
    with when("the boundary is settled with the force rung on"):
        before = time.time()
        forced = run.settle(row, forcing=True)
        forced_took = time.time() - before
    with and_("and again with the force rung off"):
        before = time.time()
        held = run.settle(row, forcing=False)
        held_took = time.time() - before
    with then("both find it safe to stop, but forcing returns at once while the normal rung waits the hold"):
        assert forced is None and held is None
        assert forced_took < 0.2
        assert held_took >= 0.5  # it waited the full SETTLE


def test_the_force_rung_still_takes_a_real_draft_back_at_the_exit_commit_gate(world):
    with given("HUB runs busy in tmux with the force rung on"):
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        hub_pid = world.record("HUB")["pid"]
    with when("the user types a draft into HUB's box, and its turn ends with the draft still there"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.1",
                            "--force-after", "0", "--hard-interrupt-after", "999")
        wait_for(lambda: "HUB: not now, busy" in run_log(begun), "the run to look at busy HUB")
        world.type("HUB", "draft words", enter=False)
        end_turn(world, "HUB")
        started, report, results = world.finish(begun)
    with then("the commit gate took /exit back, the draft stayed, and HUB was held and never stopped"):
        assert world.box("HUB") == ["❯ draft words"]
        assert results["HUB"].startswith("HELD") and "typed" in results["HUB"]
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == hub_pid


# the guards hold under force and the hard interrupt: a dialog, text in the box, unreleased background work

def test_a_dialog_holds_the_caller_under_force_and_the_hard_interrupt(world):
    with given("HUB has a question dialog open in tmux, with force and the hard interrupt both on"):
        world.start("HUB", "tmux")
        world.status("HUB", "waiting")
        wait_for(lambda: (world.row("HUB") or {}).get("status") == "waiting", "HUB to wait")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1",
                                                     "--force-after", "0", "--hard-interrupt-after", "0.02")
    with then("it is held, never interrupted, and nothing reached it"):
        assert results["HUB"] == "HELD, not restarted: a question dialog is open"
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == hub_pid


def test_unreleased_background_work_holds_the_caller_under_force_and_the_hard_interrupt(world):
    with given("HUB is idle in tmux with a shell it started still running, force and hard interrupt both on"):
        world.start("HUB", "tmux")
        world.status("HUB", "npm test", ".jobs")
        world.status("HUB", "idle")
        wait_for(lambda: (world.row("HUB") or {}).get("status") == "idle", "HUB to be idle")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1",
                                                     "--force-after", "0", "--hard-interrupt-after", "0.02")
    with then("it is held with its background work named, never interrupted, and only the held line reached it"):
        assert results["HUB"].startswith("HELD") and "npm test still running" in results["HUB"]
        assert not [line for line in world.events(started) if line["event"] == "interrupted"]
        held_line_read(world, "HUB")
        assert touched(world, "HUB") == ["sent"] and world.record("HUB")["pid"] == hub_pid
        assert sent_only_the_held_line(world, "HUB")


# rung 3: a caller that only ever streams is stopped by a hard interrupt, then restarted

def test_the_hard_interrupt_presses_esc_then_exits_then_notifies_without_a_tab_line(world):
    with given("HUB streams its own turn without pause in tmux, with the hard interrupt on"):
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself and keeps streaming past the hard-interrupt point"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.3",
                            "--force-after", "0", "--hard-interrupt-after", "0.02")
        started, report, results = world.finish(begun)
    with then("Esc ended its turn, then it exited and came back"):
        interrupted = [line for line in world.events(started) if line["event"] == "interrupted"
                       and line["name"] == "HUB"]
        assert interrupted
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert touched(world, "HUB") == ["stop", "resume"]
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid
    with and_("a notification said so, and no no-op line was typed into the live box"):
        assert_notified(world, "its turn was interrupted to restart it")
        assert "sent" not in touched(world, "HUB")
        assert ": '" not in world.screen("HUB")


def test_the_hard_interrupt_is_reached_when_it_falls_at_the_very_end_of_the_wait(world):
    with given("HUB streams without pause in tmux, and the hard-interrupt point equals the wait, as 10 and 10 "
               "minutes do by default"):
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself with a 3 s wait and a 3 s hard-interrupt point"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.05",
                                                     "--force-after", "0", "--hard-interrupt-after", "0.05")
    with then("the wait ran past its end long enough for Esc, so HUB was interrupted and came back"):
        assert interrupts(world, started)
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid


def test_a_caller_still_busy_a_moment_after_esc_is_waited_on_then_restarted_and_notified_once(world):
    with given("HUB streams without pause in tmux, and stays busy for 3 s after Esc, longer than one look"):
        world.start("HUB", "tmux")
        world.status("HUB", "3", ".esc-lag")
        set_busy(world, "HUB")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself and streams past the hard-interrupt point"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.3",
                            "--force-after", "0", "--hard-interrupt-after", "0.02")
        started, report, results = world.finish(begun)
    with then("the first look after Esc still saw it busy, and the wait went on instead of holding it"):
        assert "HUB: not safe after Esc, busy; the wait goes on" in run_log(begun)
        assert len(interrupts(world, started)) == 1
    with and_("once it went idle it exited and came back"):
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert touched(world, "HUB") == ["stop", "resume"]
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid
    with and_("one notification said its turn was interrupted"):
        assert_notified(world, "its turn was interrupted to restart it")
        if sys.platform == "darwin":
            assert len([call for call in world.osascript_calls() if "display notification" in call]) == 1


# a round the coordinator starts by itself (--not-ordered): it never ends the user's turn

def test_a_round_the_coordinator_was_not_ordered_to_run_waits_for_the_users_turn_to_end_before_it_restarts_it(
        world):
    with given("LOBBY, GARDEN and SHED run in tmux, and GARDEN is busy and has answered ready"):
        for name in ("LOBBY", "GARDEN", "SHED"):
            world.start(name, "tmux")
        set_busy(world, "GARDEN")
        world.answer("GARDEN", "ready")
        lobby_pid = world.record("LOBBY")["pid"]
    with when("LOBBY starts its own round, and the user types to LOBBY while the round waits on GARDEN"):
        begun = world.begin("--caller", SESSIONS["LOBBY"], "--not-ordered", "--wait", "0.3",
                            "--force-after", "0", "--hard-interrupt-after", "0.02")
        wait_for(lambda: "GARDEN: waiting, busy" in run_log(begun), "the run to wait on GARDEN")
        set_busy(world, "LOBBY")
        world.status("GARDEN", "idle")
    with and_("the user's turn in LOBBY streams well past the hard-interrupt point, then ends"):
        wait_for(lambda: "LOBBY: not now, busy" in run_log(begun), "the run to look at busy LOBBY")
        time.sleep(3)  # 0.02 minutes is 1.2 s
        end_turn(world, "LOBBY")
        started, report, results = world.finish(begun)
    with then("GARDEN and SHED are back on the new run"):
        assert results["GARDEN"] == results["SHED"] == "back", results
    with and_("no Esc ended the user's turn, and LOBBY stopped at its end and came back"):
        assert not interrupts(world, started, "LOBBY")
        assert results["LOBBY"] == "restarted last (the calling chat): back"
        assert touched(world, "LOBBY") == ["stop", "resume"]
        assert wait_for(lambda: world.record("LOBBY"), "LOBBY's new record")["pid"] != lobby_pid
    with and_("LOBBY holds no held notice"):
        assert kept_notices(world, "LOBBY") == []


def test_a_coordinator_that_streams_through_its_own_unordered_round_is_held_and_told_why_in_one_line(world):
    with given("LOBBY streams its turn without pause in tmux"):
        world.start("LOBBY", "tmux")
        set_busy(world, "LOBBY")
        lobby_pid = world.record("LOBBY")["pid"]
    with when("LOBBY starts its own round and streams through the whole wait"):
        begun = world.begin("--caller", SESSIONS["LOBBY"], "--not-ordered", "--wait", "0.1",
                            "--force-after", "0", "--hard-interrupt-after", "0.02")
        started, report, results = world.finish(begun)
    with then("no Esc was pressed, LOBBY is held with its reason in the report, and nothing reached it"):
        assert not interrupts(world, started, "LOBBY")
        why = held_why(results["LOBBY"])
        assert why in report
        assert touched(world, "LOBBY") == [] and world.record("LOBBY")["pid"] == lobby_pid
    with and_("LOBBY holds one notice that says why and where the report is, also sent when its reply ends"):
        [notice] = kept_notices(world, "LOBBY")
        assert (notice["text"], notice.get("mark")) == (held_line(world, "LOBBY", why, begun[1]), "at_stop")


def test_a_coordinator_held_because_an_earlier_step_of_its_unordered_round_failed_is_told_why_in_one_line(world):
    with given("LOBBY and GARDEN are idle in tmux, and GARDEN's resume will fail"):
        world.start("LOBBY", "tmux")
        world.start("GARDEN", "tmux")
        world.status("GARDEN", "", ".resume-fails")
        lobby_pid = world.record("LOBBY")["pid"]
    with when("LOBBY starts its own round"):
        begun = world.begin("--caller", SESSIONS["LOBBY"], "--not-ordered", "--wait", "0.1",
                            "--force-after", "0", "--hard-interrupt-after", "0.02")
        started, report, results = world.finish(begun)
    with then("GARDEN is NOT BACK, and LOBBY stays up to deal with it"):
        assert results["GARDEN"].startswith("NOT BACK"), results
        why = held_why(results["LOBBY"])
        assert why.startswith("an earlier step failed (GARDEN)"), why
        assert world.record("LOBBY")["pid"] == lobby_pid
    with and_("LOBBY holds one notice with that reason and the report, also sent when its reply ends"):
        [notice] = kept_notices(world, "LOBBY")
        assert (notice["text"], notice.get("mark")) == (held_line(world, "LOBBY", why, begun[1]), "at_stop")


def test_a_coordinator_its_unordered_round_leaves_out_is_told_why_unless_it_left_itself_out_or_skipped_a_switch(
        world):
    with given("LOBBY and GARDEN are idle in tmux, and then the file that saves LOBBY is taken away"):
        world.start("LOBBY", "tmux")
        world.start("GARDEN", "tmux")
        os.remove(world.record("LOBBY")["transcript_path"])
        lobby_pid = world.record("LOBBY")["pid"]
    with when("LOBBY starts its own round"):
        begun = world.begin("--caller", SESSIONS["LOBBY"], "--not-ordered", "--wait", "0.1")
    with then("the notice reaches LOBBY only once the report it points at is written"):
        wait_for(lambda: kept_notices(world, "LOBBY"), "LOBBY's held notice", seconds=60)
        assert os.path.exists(begun[1]), "the notice names a report that is not written yet"
        started, report, results = world.finish(begun)
    with and_("GARDEN is back, and the round leaves LOBBY running with its reason"):
        assert results["GARDEN"] == "back", results
        assert "saved file is not there" in results["LOBBY"], results
        assert world.record("LOBBY")["pid"] == lobby_pid and touched(world, "LOBBY") == []
    with and_("LOBBY holds one notice with that reason and the report, also sent when its reply ends"):
        [notice] = kept_notices(world, "LOBBY")
        assert (notice["text"], notice.get("mark")) == (
            held_line(world, "LOBBY", results["LOBBY"], begun[1]), "at_stop")
    with when("LOBBY starts a round that leaves itself out, one that skips it by name, and then a model switch "
              "that no --only names it in"):
        _started, _report, left_out = world.run_to_end("--caller", SESSIONS["LOBBY"], "--not-ordered",
                                                       "--leave-caller", "--wait", "0.1")
        _started, _report, skipped = world.run_to_end("--caller", SESSIONS["LOBBY"], "--not-ordered",
                                                      "--skip", "LOBBY", "--wait", "0.1")
        _started, _report, switched = world.run_to_end("--caller", SESSIONS["LOBBY"], "--not-ordered",
                                                       "--model", "fable", "--wait", "0.1")
    with then("all three rounds leave LOBBY by its own choice, and none adds a notice"):
        assert left_out["LOBBY"] == "the calling chat, not selected", left_out
        assert skipped["LOBBY"] == "not selected", skipped
        assert "left out of a model switch" in switched["LOBBY"], switched
        assert left_out["GARDEN"] == skipped["GARDEN"] == switched["GARDEN"] == "back", (left_out, skipped, switched)
        assert [notice["text"] for notice in kept_notices(world, "LOBBY")] == [notice["text"]]
        assert world.record("LOBBY")["pid"] == lobby_pid


def test_an_ordered_round_still_presses_esc_on_a_streaming_coordinator_and_leaves_no_held_notice(world):
    with given("LOBBY streams its turn without pause in tmux"):
        world.start("LOBBY", "tmux")
        set_busy(world, "LOBBY")
        lobby_pid = world.record("LOBBY")["pid"]
    with when("the user orders the round, so it runs without --not-ordered, and LOBBY streams past the "
              "hard-interrupt point"):
        started, report, results = world.run_to_end("--caller", SESSIONS["LOBBY"], "--wait", "0.3",
                                                    "--force-after", "0", "--hard-interrupt-after", "0.02")
    with then("Esc ended its turn as today, then it exited and came back"):
        assert interrupts(world, started, "LOBBY")
        assert results["LOBBY"] == "restarted last (the calling chat): back"
        assert wait_for(lambda: world.record("LOBBY"), "LOBBY's new record")["pid"] != lobby_pid
    with and_("LOBBY holds no held notice"):
        assert kept_notices(world, "LOBBY") == []


def show_a_dialog_in_the_footer(world):
    world.status("HUB", "↑/↓ to navigate", ".footer")


def type_into_the_box(world):
    world.type("HUB", "draft words", enter=False)
    wait_for(lambda: world.box("HUB") == ["❯ draft words"], "the draft in HUB's box")


def run_a_shell(world):
    world.status("HUB", "npm test", ".jobs")


@pytest.mark.parametrize("blocker", [show_a_dialog_in_the_footer, type_into_the_box, run_a_shell],
                         ids=["a dialog on screen", "text in the box", "unreleased background work"])
def test_a_streaming_caller_with_anything_else_to_lose_is_never_hard_interrupted(world, blocker):
    with given("HUB streams its turn in tmux, with something else on its screen that a stop would lose"):
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        blocker(world)
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself and streams well past the hard-interrupt point"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1",
                                                     "--force-after", "0", "--hard-interrupt-after", "0.02")
    with then("no Esc was pressed, HUB is held, and nothing reached it"):
        assert not interrupts(world, started)
        assert results["HUB"].startswith("HELD, not restarted")
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == hub_pid
    with and_("a notification says HUB is held"):
        assert_notified(world, "HUB is HELD, not restarted.")


# where "esc to interrupt" sits on the screen

def test_a_caller_streaming_with_the_busy_line_above_its_box_is_hard_interrupted(world):
    with given("HUB streams without pause in tmux, drawn the way older Claude Code draws it, with "
               "esc to interrupt in a spinner line above the box and not under it"):
        world.start("HUB", "tmux")
        world.status("HUB", "above", ".busy-line")
        set_busy(world, "HUB")
        wait_for(lambda: "✻ Working… (esc to interrupt)" in world.screen("HUB"), "the busy line above HUB's box")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself and streams past the hard-interrupt point"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.3",
                                                    "--force-after", "0", "--hard-interrupt-after", "0.02")
    with then("Esc ended its turn, then it exited and came back"):
        assert interrupts(world, started)
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid


def test_esc_to_interrupt_in_older_output_far_up_the_screen_never_counts_as_the_stream(world):
    with given("HUB is busy in the listing but shows no busy line, and its older output far up the screen "
               "says esc to interrupt"):
        world.start("HUB", "tmux")
        world.status("HUB", "\n".join(["the restart presses esc to interrupt a caller that streams",
                                       *[f"older output line {number}" for number in range(12)]]), ".history")
        world.status("HUB", "none", ".busy-line")
        set_busy(world, "HUB")
        wait_for(lambda: (world.row("HUB") or {}).get("status") == "busy", "HUB to be busy")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself and stays busy well past the hard-interrupt point"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1",
                                                    "--force-after", "0", "--hard-interrupt-after", "0.02")
    with then("no Esc was pressed, HUB is held, and only the held line reached its box, which shows no busy line"):
        assert not interrupts(world, started)
        assert results["HUB"].startswith("HELD, not restarted")
        held_line_read(world, "HUB")
        assert touched(world, "HUB") == ["sent"] and world.record("HUB")["pid"] == hub_pid
        assert sent_only_the_held_line(world, "HUB")


def test_an_idle_caller_whose_last_reply_says_esc_to_interrupt_just_above_its_box_gets_no_esc(world):
    with given("HUB is idle in the listing, and its last reply, just above its box, quotes esc to interrupt"):
        world.start("HUB", "tmux")
        world.status("HUB", "\n".join(["HUB: the PR is ready for review.",
                                       "At the last step the restart presses esc to interrupt a caller that streams.",
                                       "Nothing else changed."]), ".history")
        wait_for(lambda: "presses esc to interrupt" in world.screen("HUB"), "the reply above HUB's box")
        wait_for(lambda: (world.row("HUB") or {}).get("status") == "idle", "HUB to be idle in the listing")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself, and the screen check keeps reading it as busy past the hard-interrupt point"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.1",
                            "--force-after", "0", "--hard-interrupt-after", "0.02")
        started, report, results = world.finish(begun)
    with then("no Esc went into its idle box, and no notification says its turn was discarded"):
        assert "Esc ends its turn" not in run_log(begun)
        assert not interrupts(world, started)
        assert not [call for call in world.osascript_calls() if "its turn was interrupted" in call]
    with and_("HUB is held and nothing reached it"):
        assert results["HUB"].startswith("HELD, not restarted")
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == hub_pid


# a caller that exited by hand with its tab gone comes back in the background

def test_a_caller_whose_tab_is_gone_is_resumed_in_the_background(world):
    with given("WEB is busy and HUB runs the restart of itself, each in tmux"):
        world.start("WEB", "tmux")
        world.start("HUB", "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
        hub_pid = world.record("HUB")["pid"]
    with when("the user exits HUB by hand and its tab is then closed before the resume"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.close_tab("HUB")
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    with then("HUB comes back in the background instead of being left not back"):
        assert "its tab is gone, so it is resumed in the background" in run_log(begun)
        assert results["HUB"].endswith("in the background because its tab was gone")
        assert "back" in results["HUB"] and "NOT BACK" not in results["HUB"]
        back = wait_for(lambda: world.row("HUB"), "HUB's background row")
        assert back["pid"] != hub_pid and back["kind"] == "background"


def test_a_program_in_a_new_tab_that_got_the_closed_tabs_tty_does_not_keep_the_caller_down(world):
    with given("WEB is busy and HUB runs the restart of itself, each in tmux"):
        world.start("WEB", "tmux")
        world.start("HUB", "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
        tty = world.panes["HUB"][2]
    with when("the user exits HUB by hand and closes its tab"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "1")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.close_tab("HUB")
    with and_("a new tab gets the tty HUB's tab had, and a program runs in front in it"):
        for number in range(10):
            world.open_pane(f"new {number}", "tmux")
            if world.panes[f"new {number}"][2] == tty:
                break
        else:
            pytest.skip("the system gave the closed tab's tty to no new tab")
        world.type(f"new {number}", "sleep 300")
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    with then("HUB comes back in the background, and nothing was typed in the new tab"):
        assert results["HUB"].endswith("in the background because its tab was gone"), results
        assert wait_for(lambda: world.row("HUB"), "HUB's background row")["kind"] == "background"
        assert "claude" not in world.screen(f"new {number}")


def test_a_caller_whose_tab_is_gone_but_already_runs_again_is_not_started_twice(world):
    with given("WEB is busy and HUB runs the restart of itself, each in tmux"):
        world.start("WEB", "tmux")
        world.start("HUB", "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
    with when("the user exits HUB by hand, closes its tab, and resumes it in the background before the run does"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.close_tab("HUB")
        # Claude Code's SessionEnd hook removes hub's record of a chat that exits; the fake does not run it
        os.unlink(os.path.join(world.home.state, "sessions", SESSIONS["HUB"] + ".json"))
        world.start("HUB", "background")
        running = world.row("HUB")["pid"]
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    with then("the run leaves HUB where it runs, and starts no second copy of it"):
        assert "already ran again" in results["HUB"] and "NOT BACK" not in results["HUB"]
        assert not [line for line in world.events(started) if line["event"] == "resume"
                    and line.get("session") == SESSIONS["HUB"]]
        assert world.row("HUB")["pid"] == running


def test_a_caller_whose_tab_is_gone_is_not_resumed_when_the_chat_listing_fails(world):
    with given("WEB is busy and HUB runs the restart of itself, each in tmux"):
        world.start("WEB", "tmux")
        world.start("HUB", "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
    with when("the user exits HUB by hand and closes its tab, and then the chat listing starts to fail"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.close_tab("HUB")
        with open(os.path.join(world.chats, "listing-fails"), "w"):
            pass
        started, report, results = world.finish(begun)
    with then("no background copy of HUB was started, since nothing showed whether it already runs"):
        assert not [line for line in world.events(started) if line["event"] == "resume"
                    and line.get("session") == SESSIONS["HUB"]]
    with and_("HUB is NOT BACK with the reason and its resume command, and a notification says so"):
        assert results["HUB"].startswith("restarted last (the calling chat): NOT BACK")
        assert "the chat listing (claude agents --json) failed" in results["HUB"]
        assert "Resume it by hand: " in results["HUB"]
        assert_notified(world, "HUB is NOT BACK.")
        assert "NOT BACK line typed in its tab" not in run_log(begun)

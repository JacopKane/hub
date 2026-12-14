"""The alarm widget's screen block: what every chat's band draws from hub's one alarm store.

The plan is hub-alarm-widget-plan.md (sections 2 to 5, appendices A and B). Each scenario raises real alarms into a
real store file through alarms.py, reads `screen --json --band` as the mod does, and presses the buttons the block
hands out, with HUB_TEST_NOW as the clock.
"""
import calendar
import json
import os
import sys
import time

from conftest import PLUGIN
from steps import and_, given, then, when
from test_schedule import MONDAY_EVENING, ZONE, added, chats, started, tool_call  # noqa: F401  (chats is a fixture)

FOUR_HOURS_LATER = "2026-12-07T23:16:00Z"
LIB = os.path.join(PLUGIN, "lib")


def epoch_of(stamp):
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


def raise_alarm(home, **fields):
    """A producer's raise, through alarms.raise_alarm in its own process. Returns whether the alarm changed."""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from hub import alarms; "
            "print(json.dumps(alarms.raise_alarm(**json.loads(sys.argv[2]))))")
    done = home.run([sys.executable, "-I", "-c", code, os.path.join(home.plugin, "lib"), json.dumps(fields)])
    return json.loads(done.stdout)


def block(home):
    return json.loads(home.step_from_mod("screen", "--json", "--band").stdout)["alarms"]


def store_path(home):
    return os.path.join(home.state, "alarms", "alarms.json")


def cells(text):
    sys.path.insert(0, LIB) if LIB not in sys.path else None
    from hub import board
    return board.cells(text)


def clock_after(hours):
    """The test clock's time this many hours after MONDAY_EVENING."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch_of(MONDAY_EVENING) + hours * 3600))


def set_up(home):
    home.install()
    home.env.update(TZ=ZONE, HUB_TEST_NOW=MONDAY_EVENING)
    home.step("on", "coordinator")
    home.step("on", "coordinator.schedule")


def five_alarms(home):
    """Two warnings, two errors and one blocked alarm, raised a minute apart, oldest first."""
    raised = []
    for minute, (name, level, actions) in enumerate([
            ("first-warning", "warning", []), ("first-error", "error", []), ("blocked-report", "blocked", ["run_now", "skip"]),
            ("second-warning", "warning", []), ("second-error", "error", [])]):
        home.env["HUB_TEST_NOW"] = f"2026-12-07T19:1{minute}:00Z"
        chat = {"name": "WEB", "session": "00000000-0000-4000-8000-0000000000a1"} if name == "first-error" else None
        raise_alarm(home, alarm_id=f"schedule:{name}", source="schedule", kind=name, level=level,
                    text=f"The {name.replace('-', ' ')} alarm", chat=chat, actions=actions,
                    subject="fire-1" if actions else None)
        raised.append(f"schedule:{name}")
    home.env["HUB_TEST_NOW"] = MONDAY_EVENING
    return raised


def test_mixed_alarms_show_worst_first_in_three_rows_and_every_button_runs_only_its_own_step(home):
    with given("hub with the coordinator's schedule on, five alarms of three levels and two failed setup checks"):
        set_up(home)
        five_alarms(home)
        home.write_json(os.path.join(home.state, "doctor-last.json"),
                        {"time": epoch_of("2026-12-07T13:15:00Z"), "failed": 2})
    with when("a chat reads the screen as its band does"):
        shown = block(home)
    with then("it gets three rows, the blocked one first, then the errors newest first, and the rest as +N more"):
        assert [row["id"] for row in shown["rows"]] == ["schedule:blocked-report", "schedule:second-error",
                                                       "schedule:first-error"]
        assert [row["level"] for row in shown["rows"]] == ["blocked", "error", "error"]
        assert shown["rows"][0]["text"] == "⊘ The blocked report alarm"
        assert shown["rows"][0]["cells"] == cells(shown["rows"][0]["text"])
        assert shown["more"] == "+3 more · /hub alarms"
    with and_("the counts take in the failed checks as one error row, worst first, with their cells"):
        assert shown["counts"] == {"blocked": 1, "error": 3, "warning": 2}
        assert shown["counts_text"] == "⊘1 ✗3 ⚠2"
        assert shown["counts_cells"] == cells("⊘1 ✗3 ⚠2")
    with and_("the dialog and status line holds the counts and the worst alarm in at most 40 cells"):
        assert shown["line"].startswith("⊘1 ✗3 ⚠2 · The blocked")
        assert cells(shown["line"]) <= 40
    with and_("every button holds only alarm act with its id and action; a blocked alarm has Later, no dismiss"):
        blocked, newest_error, error_with_chat = shown["rows"]
        assert [(button["label"], button["args"]) for button in blocked["buttons"]] == [
            ("Run now", ["alarm", "act", "schedule:blocked-report", "run_now"]),
            ("Skip", ["alarm", "act", "schedule:blocked-report", "skip"]),
            ("Later", ["alarm", "act", "schedule:blocked-report", "later"])]
        assert [button["action"] for button in newest_error["buttons"]] == ["dismiss"]
        assert [button["action"] for button in error_with_chat["buttons"]] == ["open", "dismiss"]
        assert [button["prints"] for button in error_with_chat["buttons"]] == [True, False]
    with and_("/hub alarms lists all six, the failed checks too"):
        listed = home.step_from_mod("alarms").stdout.splitlines()
        assert len(listed) == 6
        assert listed[0].startswith("⊘ The blocked report alarm")
        assert any("2 setup checks failed" in line for line in listed)

    with when("the owner presses dismiss on an error in one chat"):
        home.step_from_mod(*newest_error["buttons"][0]["args"])
    with then("the next read in any chat leaves it out and moves the next alarm up"):
        assert "schedule:second-error" not in [row["id"] for row in block(home)["rows"]]
        assert block(home)["counts"]["error"] == 2

    with when("a forged press names an action the row does not hand out"):
        forged = home.step_from_mod("alarm", "act", "schedule:blocked-report", "dismiss", check=False)
        open_without_chat = home.step_from_mod("alarm", "act", "schedule:first-warning", "open", check=False)
    with then("both are refused in one line and the store does not change"):
        before = open(store_path(home)).read()
        assert forged.returncode == 1 and "Refused" in forged.stderr
        assert open_without_chat.returncode == 1 and "Refused" in open_without_chat.stderr
        assert open(store_path(home)).read() == before

    with when("the owner presses Later on the blocked alarm"):
        home.step_from_mod(*blocked["buttons"][2]["args"])
    with then("it is hidden in every chat for four hours and then shows again"):
        put_off = block(home)
        assert "schedule:blocked-report" not in [row["id"] for row in put_off["rows"]]
        assert put_off["ends"] == epoch_of(clock_after(4)), "an idle chat reads again when Later ends"
        home.env["HUB_TEST_NOW"] = FOUR_HOURS_LATER
        assert block(home)["rows"][0]["id"] == "schedule:blocked-report"

    with when("the coordinator's schedule part is switched off"):
        home.step("off", "coordinator.schedule")
    with then("its alarms leave the band, and only the failed checks row is left"):
        shown = block(home)
        assert [row["id"] for row in shown["rows"]] == ["checks:failed"]
        assert shown["rows"][0]["text"] == "✗ 2 setup checks failed. /hub doctor shows them."
        assert shown["rows"][0]["buttons"] == []
    with and_("the block names the end of that row, a day after the checks ran, so an idle chat reads again then"):
        assert shown["ends"] == epoch_of("2026-12-08T13:15:00Z")
    with when("that day is over and the doctor did not run again"):
        home.env["HUB_TEST_NOW"] = "2026-12-08T13:15:00Z"
    with then("the old result no longer counts, on the band or in /hub alarms"):
        shown = block(home)
        assert shown["rows"] == [] and shown["counts"]["error"] == 0 and shown["ends"] is None
        assert home.step_from_mod("alarms").stdout.strip() == "No alarms are open."


def test_the_block_names_its_files_and_hands_the_coordinator_each_new_alarm_once(home):
    with given("hub with the coordinator's schedule on and no alarms"):
        set_up(home)
    with then("the block is empty but names the alarm file and the heartbeat for the mod's 5 second check"):
        shown = block(home)
        assert shown["rows"] == [] and shown["line"] is None and shown["more"] is None and shown["new"] == []
        assert shown["file"] == store_path(home)
        assert shown["heartbeat"] == os.path.join(home.state, "alarms", "heartbeat")
        assert not os.path.exists(store_path(home))
    with when("a warning, an error and a blocked alarm are raised"):
        five_alarms(home)
        mtime = os.stat(store_path(home)).st_mtime_ns
    with then("the blocked and error alarms are new for the away push, newest worst first, and warnings never are"):
        new = block(home)["new"]
        assert [alarm["id"] for alarm in new] == ["schedule:blocked-report", "schedule:second-error",
                                                 "schedule:first-error"]
        assert new[0]["text"] == "The blocked report alarm"
    with and_("the screen read wrote nothing, so no chat rereads"):
        assert os.stat(store_path(home)).st_mtime_ns == mtime
    with when("the coordinator's mod marks one as pushed"):
        home.step_from_mod("alarm", "notified", "schedule:blocked-report")
    with then("it is no longer new, and a second mark changes nothing"):
        assert "schedule:blocked-report" not in [alarm["id"] for alarm in block(home)["new"]]
        mtime = os.stat(store_path(home)).st_mtime_ns
        time.sleep(0.01)
        home.step_from_mod("alarm", "notified", "schedule:blocked-report")
        assert os.stat(store_path(home)).st_mtime_ns == mtime

    with when("a blocked alarm whose producer offers one action is raised, so the three-button cap hides nothing"):
        raise_alarm(home, alarm_id="schedule:blocked-once", source="schedule", kind="blocked-once", level="blocked",
                    text="The blocked once alarm", actions=["run_now"], subject="fire-2")
    with then("its row offers that action and Later, never Dismiss"):
        [row] = [row for row in block(home)["rows"] if row["id"] == "schedule:blocked-once"]
        assert [button["action"] for button in row["buttons"]] == ["run_now", "later"]


def test_a_missing_coordinator_raises_one_alarm_only_while_jobs_wait_and_clears_when_it_is_back(home, chats):
    with given("the coordinator HUB and the chat WEB run, and the owner added a daily job for WEB"):
        hub, others = started(home, chats, "WEB")
        home.step("on", "coordinator.schedule")
        job = added(home, hub, "Daily read", "WEB", "4 10 * * *", "Run the daily read.")
    with then("WEB's block says to check the coordinator when its heartbeat is stale, and HUB's says it is the one"):
        assert block(home)["check_coordinator"] is True
    with when("a chat runs the coordinator check while HUB still runs"):
        quiet = home.step_from_mod("alarm", "coordinator-check")
    with then("nothing is raised"):
        assert quiet.stdout == "" and block(home)["rows"] == []
    with when("the chat listing fails while HUB runs"):
        chats.set_listing([chats.row("HUB", pid=hub.pid)], exit_code=1)
        unknown = home.step_from_mod("alarm", "coordinator-check")
    with then("nothing is raised, because hub can not tell whether HUB runs"):
        assert unknown.stdout == "" and block(home)["rows"] == []
    with when("HUB is gone from the chat listing and WEB runs the check twice"):
        chats.set_listing([chats.row("WEB", pid=others["WEB"].pid)])
        first = home.step_from_mod("alarm", "coordinator-check")
        mtime = os.stat(store_path(home)).st_mtime_ns
        second = home.step_from_mod("alarm", "coordinator-check")
    with then("the first raises one error alarm and prints it once for that chat's notice; the second is quiet"):
        assert first.stdout.strip() == "The coordinator chat is not running, so 1 scheduled job waits."
        assert second.stdout == ""
        assert os.stat(store_path(home)).st_mtime_ns == mtime
        [row] = block(home)["rows"]
        assert (row["id"], row["level"]) == ("coordinator:down", "error")
    with when("the chat listing fails while the alarm shows"):
        chats.set_listing([chats.row("WEB", pid=others["WEB"].pid)], exit_code=1)
        home.step_from_mod("alarm", "coordinator-check")
    with then("the alarm stays"):
        assert [row["id"] for row in block(home)["rows"]] == ["coordinator:down"]
    with when("the user dismisses it, HUB stays away for two days, and a chat runs the check every 10 minutes"):
        chats.set_listing([chats.row("WEB", pid=others["WEB"].pid)])
        home.step_from_mod("alarm", "dismiss", "coordinator:down")
        seen, printed, written = [], "", set()
        for hours in (10, 20, 30, 40, 48):
            home.env["HUB_TEST_NOW"] = clock_after(hours)
            for _ in range(2):
                printed += home.step_from_mod("alarm", "coordinator-check").stdout
                written.add(os.stat(store_path(home)).st_mtime_ns)
            seen += [row["id"] for row in block(home)["rows"]]
    with then("it stays dismissed and says nothing, and most checks write nothing, so no chat reads again for them"):
        assert seen == [] and printed == ""
        assert len(written) <= 4
    with when("the alarm was not dismissed, and HUB stays away for two more days"):
        home.step_from_mod("alarm", "clear", "coordinator:down")
        home.step_from_mod("alarm", "coordinator-check")
        for hours in (60, 70, 80, 90, 96):
            home.env["HUB_TEST_NOW"] = clock_after(hours)
            home.step_from_mod("alarm", "coordinator-check")
            seen += [row["id"] for row in block(home)["rows"]]
    with then("it shows the whole time, past the 24 hours an alarm lasts on its own"):
        assert seen == ["coordinator:down"] * 5
    with when("the last job is paused while the alarm shows"):
        tool_call(home, "schedule", "pause", job)
    with then("a chat still checks, and its next check takes the alarm away, after which no chat checks"):
        assert block(home)["check_coordinator"] is True
        home.step_from_mod("alarm", "coordinator-check")
        shown = block(home)
        assert shown["rows"] == [] and shown["check_coordinator"] is False
    with when("the job runs again, so the alarm is back"):
        tool_call(home, "schedule", "pause", job, "--off")
        home.step_from_mod("alarm", "coordinator-check")
        assert [row["id"] for row in block(home)["rows"]] == ["coordinator:down"]
    with and_("HUB is back and its chat runs the check"):
        chats.set_listing([chats.row("HUB", pid=hub.pid), chats.row("WEB", pid=others["WEB"].pid)])
        home.step_from_mod("alarm", "coordinator-check")
    with then("the alarm is gone in every chat"):
        assert block(home)["rows"] == []
    with when("the coordinator part is off"):
        home.step("off", "coordinator.schedule")
    with then("no chat is asked to check"):
        assert block(home)["check_coordinator"] is False


def test_an_unreadable_alarm_file_shows_one_error_alarm_with_no_buttons(home):
    with given("a store file that is not valid JSON"):
        set_up(home)
        os.makedirs(os.path.dirname(store_path(home)))
        with open(store_path(home), "w") as broken_file:
            broken_file.write("{not json")
    with then("its one error alarm offers no button, since a press could never repair the file"):
        [row] = block(home)["rows"]
        assert row["level"] == "error"
        assert row["buttons"] == []
    with and_("reading it left no copy of the file behind"):
        assert [name for name in os.listdir(os.path.dirname(store_path(home))) if ".broken-" in name] == []


def test_the_coordinator_check_leaves_the_alarms_folder_for_the_heartbeat(home):
    with given("a fresh state folder with no alarm ever stored"):
        set_up(home)
        assert not os.path.exists(os.path.dirname(store_path(home)))
    with when("a chat runs the coordinator check"):
        home.step_from_mod("alarm", "coordinator-check")
    with then("the alarms folder exists, so the coordinator's mod can write its heartbeat there"):
        assert os.path.isdir(os.path.dirname(store_path(home)))


def test_open_on_an_alarm_that_names_a_chat_runs_board_show_for_that_session(home):
    session = "00000000-0000-4000-8000-0000000000a1"
    with given("an error alarm that names a chat"):
        set_up(home)
        raise_alarm(home, alarm_id="schedule:career", source="schedule", kind="failed", level="error",
                    text="The career read failed", chat={"name": "WEB", "session": session}, actions=[], subject=None)
    with when("its Open action runs, with the step recorded instead of started"):
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from hub import alarms; "
                "steps = []; alarms.act('schedule:career', 'open', run=lambda args: steps.append(args) or 0); "
                "print(json.dumps(steps))")
        done = home.run([sys.executable, "-I", "-c", code, os.path.join(home.plugin, "lib")])
    with then("the one step it runs is board show for that session"):
        assert json.loads(done.stdout) == [["board", "show", session]]

"""The periodic check in the coordinator chat: a script with no model that wakes the coordinator only for something new.

hub's mod runs `check --session <id> --json` in the coordinator chat every five minutes while the chat is idle. Each
scenario runs that step at fixed times (HUB_NOW) and feeds any prompt it prints to the coordinator's real hooks, as
the mod's submit does. LOBBY is the coordinator, and GARDEN is a chat that asks and works.
"""
import importlib
import json
import os

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN
from steps import and_, given, then, when
from test_board_kinds import in_chat
from test_when_to_ask import DIALOG, HOUR, LISTED, ask, away_status, clock_at, holds_up, message, rows_in, shown, \
    start_chats, typed

STALE = "have not changed for"  # the task sweep line names stalled rows with these words
PERIODIC = "From hub's periodic check, not typed by the user."


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def check(home, session=SESSIONS["LOBBY"]):
    """The step as the mod runs it in that chat, as JSON."""
    return json.loads(home.step_from_mod("check", "--session", session, "--json").stdout)


def checks(home, start, end, every=5):
    """The minutes from start to end at which the check printed a prompt."""
    found = []
    for minute in range(start, end + 1, every):
        clock_at(home, minute)
        if check(home)["prompt"]:
            found.append(minute)
    return found


def woken(home, chats, minute):
    """Run the check at this minute, and when it prints a prompt, submit it in LOBBY. Returns LOBBY's lines, or None."""
    clock_at(home, minute)
    prompt = check(home)["prompt"]
    if prompt is None:
        return None
    assert prompt.startswith(PERIODIC)
    return typed(chats, prompt)


def periodic_state(home):
    path = os.path.join(home.state, "coordinator_periodic.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def stays_here(home):
    """The user counts as here for ten hours after each word, so a scenario need not type every hour."""
    home.step("set", "away_guard.idle_minutes", "600")


def stalled(home, garden, hours_ago):
    """GARDEN starts the water plan that long ago, and it has not moved since."""
    clock_at(home, -hours_ago * HOUR)
    in_chat(home, garden, "board", "task", "now", "water plan")
    clock_at(home, 0)


def state_file(home, name):
    return os.path.join(home.state, name)


def needs_you_state_changed(home, change):
    path = state_file(home, "coordinator_needs_you.json")
    with open(path, encoding="utf-8") as handle:
        last = json.load(handle)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(change(last), handle)


def asked_by_a_dialog(home):
    """The question lines' state once a coordinator dialog asked every row the lines showed: their keys are asked too.
    A held list an older hub left stays as it was."""
    needs_you_state_changed(home, lambda last: dict(last, asked=list(last["named"])))


def held_by_an_older_hub(home):
    """The question lines' state as an older hub left it: the rows its lines named for a dialog are held, and no
    dialog asked them, since that hub kept no asked list."""
    needs_you_state_changed(home, lambda last: dict({key: value for key, value in last.items() if key != "asked"},
                                                    held=list(last["named"])))


def broken_lock(home):
    """The periodic check's lock file becomes a folder, so a prompt can not take the sweep a wake left due."""
    lock = state_file(home, "coordinator_periodic.lock")
    if os.path.exists(lock):
        os.unlink(lock)
    os.makedirs(lock)


def prompt_in_process(home, chats, monkeypatch, words, meanwhile):
    """LOBBY's prompt hook, run in this process as the dispatcher runs it. meanwhile runs once just before the hook
    takes the periodic check's lock, as a check in another process could. Returns LOBBY's lines."""
    for name, value in home.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.syspath_prepend(os.path.join(PLUGIN, "lib"))
    files = importlib.import_module("hub.files")
    dispatch = importlib.import_module("hub.dispatch")
    real_locked, pending = files.locked, [meanwhile]

    def locked(name="settings.lock", wait=None):
        if name == "coordinator_periodic.lock" and pending:
            pending.pop()()
        return real_locked(name, wait)

    monkeypatch.setattr(files, "locked", locked)
    found = dispatch.run("UserPromptSubmit", chats.input("LOBBY", "UserPromptSubmit", prompt=words)) or {}
    monkeypatch.setattr(files, "locked", real_locked)
    return found.get("context", "")


def test_a_quiet_board_costs_nothing(home, chats):
    with given("GARDEN's water plan moved an hour ago, and no row waits on the user"):
        home.record_claude()
        garden = start_chats(home, chats)
        typed(chats, "good morning")
        in_chat(home, garden, "board", "task", "now", "water plan")
        before = home.claude_calls()  # the typed prompt's hooks read the chat listing
    with when("the check runs every five minutes for the next hour"):
        found = checks(home, 65, 120)
    with then("it prints no prompt, and it ran no claude command at all, so no model was asked"):
        assert found == [] and home.claude_calls() == before
    with and_("in any chat but the coordinator it says so, so the mod stops its timer"):
        assert check(home, garden.session) == {"coordinator": False, "prompt": None} and home.errors() == ""


def test_an_open_question_comes_back_after_the_period_and_then_less_often(home, chats):
    with given("the user is at the desk, and GARDEN asks about the seed order, which holds up nothing"):
        garden = start_chats(home, chats)
        stays_here(home)
        typed(chats, "good morning")
        ask(home, garden, "seed order")
    with and_("LOBBY's lines put it on the list once"):
        assert rows_in(message(chats), LISTED) == ["seed order"]
    with when("the check runs while the question is younger than four hours"):
        early = checks(home, 5, 235, every=30)
    with then("it prints nothing"):
        assert early == []
    with when("the user types at 4:50, and the check runs at 5:00"):
        clock_at(home, 4 * HOUR + 50)
        typed(chats, "how are the beds?")
        lines = woken(home, chats, 5 * HOUR)
    with then("it wakes LOBBY once, and LOBBY's lines name the seed order for a dialog and no stalled task"):
        assert rows_in(lines, DIALOG) == ["seed order"] and STALE not in lines
    with and_("the check five minutes later prints nothing"):
        clock_at(home, 5 * HOUR + 5)
        assert check(home)["prompt"] is None
    with and_("the user's next prompt gets no dialog line, since the user never left"):
        assert rows_in(typed(chats, "thanks"), DIALOG) == []
    with when("four more hours pass"):
        quiet = checks(home, 5 * HOUR + 10, 9 * HOUR - 5, every=45)
        again = woken(home, chats, 9 * HOUR)
    with then("the question comes back once more"):
        assert quiet == [] and rows_in(again, DIALOG) == ["seed order"]
    with and_("the next time waits eight hours, not four"):
        assert checks(home, 13 * HOUR, 15 * HOUR, every=60) == [] and home.errors() == ""


def test_away_means_quiet_except_a_new_question_that_holds_up_work(home, chats):
    with given("the water plan has not moved for 28 hours, the seed order waits, and the user typed good night"):
        garden = start_chats(home, chats)
        stalled(home, garden, 28)
        typed(chats, "good night")
        ask(home, garden, "seed order")
        message(chats)
    with when("the check runs for three hours while the user is away"):
        night = checks(home, 2 * HOUR, 5 * HOUR, every=15)
    with then("it prints nothing"):
        assert night == [] and away_status(home) != "not away"
    with when("GARDEN asks about the frost cover, and its garden sensor job waits for that answer"):
        clock_at(home, 5 * HOUR + 1)
        ask(home, garden, "frost cover")
        holds_up(home, garden, "frost cover", "garden sensor job")
    with then("the check one minute later still waits for GARDEN's own message"):
        clock_at(home, 5 * HOUR + 2)
        assert check(home)["prompt"] is None
    with when("three minutes after the question, the check runs again"):
        lines = woken(home, chats, 5 * HOUR + 4)
    with then("it wakes LOBBY, whose lines name only the frost cover for a dialog, and the user is still away"):
        assert rows_in(lines, DIALOG) == ["frost cover"] and away_status(home) != "not away"
    with and_("an away wake leaves no mark, so the user's own next prompt is not a forced sweep"):
        assert "due" not in periodic_state(home)
    with and_("the next check prints nothing"):
        clock_at(home, 5 * HOUR + 9)
        assert check(home)["prompt"] is None
    with when("the user types"):
        clock_at(home, 5 * HOUR + 10)
        back = typed(chats, "good morning")
    with then("the return brings both questions, the one that holds up work first"):
        assert rows_in(back, DIALOG) == ["frost cover", "seed order"] and away_status(home) == "not away"
    with when("LOBBY opens a dialog that asks about the frost cover and the seed order"):
        shown(chats, "Shall I order the frost cover, and is the seed order still wanted?")
    with when("the first check after the return runs the sweep, which never ran"):
        swept = woken(home, chats, 5 * HOUR + 15)
    with then("LOBBY's lines name the stalled water plan, and no question the return dialog just asked"):
        assert swept is not None and rows_in(swept, DIALOG) == [] and STALE in swept
    with and_("no other check in the next four hours prints a prompt"):
        assert checks(home, 5 * HOUR + 45, 9 * HOUR + 5, every=30) == [] and home.errors() == ""


def test_a_stalled_task_is_named_once_per_period(home, chats):
    with given("the water plan has not moved for 25 hours, and the user is at the desk"):
        garden = start_chats(home, chats)
        stays_here(home)
        stalled(home, garden, 25)
    with when("the check runs"):
        lines = woken(home, chats, 0)
    with then("it wakes LOBBY once, whose lines name the water plan as stalled"):
        assert STALE in lines and 'GARDEN "water plan"' in lines and rows_in(lines, DIALOG) == []
    with and_("the checks in the next four hours print nothing"):
        assert checks(home, 5, 235, every=30) == []
    with when("GARDEN finishes the water plan"):
        clock_at(home, 4 * HOUR)
        in_chat(home, garden, "board", "task", "done", "water plan")
    with then("no check prints a prompt again"):
        assert checks(home, 4 * HOUR + 5, 12 * HOUR, every=60) == [] and home.errors() == ""


def came_back_now(home):
    """Whether away_guard stored the current test time as the user's last return."""
    with open(state_file(home, "last_return.json"), encoding="utf-8") as handle:
        return json.load(handle).get("at") == float(home.env["HUB_NOW"])


def returns(home, chats, minute, words):
    """The user types at this minute after a break of over an hour. Returns whether it counted as a return."""
    clock_at(home, minute)
    typed(chats, words)
    return came_back_now(home)


def test_a_user_who_comes_back_often_still_gets_the_sweep_four_hours_after_the_last_one(home, chats):
    with given("the water plan has not moved for 25 hours, and the user says good morning at 0:00"):
        garden = start_chats(home, chats)
        stalled(home, garden, 25)
        typed(chats, "good morning")
    with when("the check runs at 0:05"):
        first = woken(home, chats, 5)
    with then("it wakes LOBBY, whose lines name the water plan as stalled"):
        assert first is not None and STALE in first and 'GARDEN "water plan"' in first
    with when("the user takes breaks of over an hour and comes back at 1:15 and 3:25, as the check runs every 5 minutes"):
        quiet = checks(home, 10, HOUR + 10)
        back = [returns(home, chats, HOUR + 15, "how are the beds?")]
        quiet += checks(home, HOUR + 20, 3 * HOUR + 20)
        back += [returns(home, chats, 3 * HOUR + 25, "back again")]
        quiet += checks(home, 3 * HOUR + 30, 4 * HOUR)
    with then("each prompt counts as a return, and no check before four hours since the last sweep prints a prompt"):
        assert back == [True, True] and quiet == []
    with when("the check runs at 4:05, four hours after the last sweep and 40 minutes after the user came back"):
        second = woken(home, chats, 4 * HOUR + 5)
    with then("it wakes LOBBY again, though the user came back since, and its lines name the water plan"):
        assert second is not None and STALE in second and 'GARDEN "water plan"' in second
    with when("the user keeps taking breaks and comes back at 5:30 and 7:40"):
        quiet = checks(home, 4 * HOUR + 10, 5 * HOUR + 25)
        back = [returns(home, chats, 5 * HOUR + 30, "the beans are up")]
        quiet += checks(home, 5 * HOUR + 35, 7 * HOUR + 35)
        back += [returns(home, chats, 7 * HOUR + 40, "back from lunch")]
        quiet += checks(home, 7 * HOUR + 45, 8 * HOUR)
    with then("no check wakes LOBBY until the next four hours have passed"):
        assert back == [True, True] and quiet == []
    with and_("the check at 8:05 wakes LOBBY once more for the water plan"):
        third = woken(home, chats, 8 * HOUR + 5)
        assert third is not None and STALE in third and home.errors() == ""


def test_an_overdue_sweep_waits_while_the_user_is_away_and_comes_when_they_are_back(home, chats):
    with given("the water plan has not moved for 25 hours, and the check swept at 0:05 while the user was here"):
        garden = start_chats(home, chats)
        stalled(home, garden, 25)
        typed(chats, "good morning")
        assert woken(home, chats, 5) is not None
    with when("the user types good night at 0:30, and the check runs every 15 minutes for ten hours"):
        clock_at(home, 30)
        typed(chats, "good night")
        night = checks(home, 45, 10 * HOUR + 30, every=15)
    with then("nothing wakes LOBBY while the user is away, though the sweep is six hours overdue"):
        assert night == [] and away_status(home) != "not away"
    with when("the user types good morning at 10:40"):
        clock_at(home, 10 * HOUR + 40)
        typed(chats, "good morning")
        assert away_status(home) == "not away"
    with then("the check at 10:45 wakes LOBBY at once, whose lines name the water plan as stalled"):
        lines = woken(home, chats, 10 * HOUR + 45)
        assert lines is not None and STALE in lines and 'GARDEN "water plan"' in lines
    with and_("the checks in the next hour print nothing"):
        assert checks(home, 10 * HOUR + 50, 11 * HOUR + 45) == [] and home.errors() == ""


def test_off_means_off(home, chats):
    with given("a question waits for five hours and the water plan has not moved for a day"):
        garden = start_chats(home, chats)
        stays_here(home)
        stalled(home, garden, 30)
        clock_at(home, -5 * HOUR)
        ask(home, garden, "seed order")
        clock_at(home, 0)
    with when("the user switches the periodic check off"):
        home.step("off", "coordinator.task_sweep.periodic")
    with then("the check still runs for upkeep, but it prints no prompt and leaves no sweep due"):
        assert check(home) == {"coordinator": True, "prompt": None, "sends": []}
        assert "due" not in periodic_state(home)
    with when("the user switches upkeep off too"):
        home.step("off", "coordinator.upkeep")
    with then("the check says this is no coordinator to check, and prints no prompt"):
        assert check(home) == {"coordinator": False, "prompt": None}
    with and_("the task sweep on a typed prompt works as before"):
        assert STALE in typed(chats, "good morning") and home.errors() == ""


def test_a_sweep_that_fails_wakes_the_coordinator_once(home, chats):
    with given("a question waits for five hours, and the state file of the question lines can not be written"):
        garden = start_chats(home, chats)
        stays_here(home)
        clock_at(home, -5 * HOUR)
        ask(home, garden, "seed order")
        clock_at(home, 0)
        typed(chats, "good morning")
        broken_lines(home)
    with and_("before any wake, the doctor names no wake count"):
        assert "woke the coordinator" not in home.step("doctor").stdout
    with when("the check wakes LOBBY, and LOBBY's lines fail"):
        lines = woken(home, chats, 5)
    with then("no dialog line comes, and the sweep stays due"):
        assert rows_in(lines, DIALOG) == [] and "due" in periodic_state(home)
    with and_("no check in the next hours wakes LOBBY again"):
        assert checks(home, 10, 3 * HOUR, every=10) == []
    with and_("the doctor counts the one wake"):
        assert "woke the coordinator 1 time in the last day" in home.step("doctor").stdout


def broken_lines(home):
    """The state file of the question lines becomes a folder, so LOBBY's lines fail on every prompt."""
    broken = os.path.join(home.state, "coordinator_needs_you.json")
    os.unlink(broken)
    os.makedirs(broken)


def test_no_wake_comes_while_a_sweep_is_still_due(home, chats):
    with given("the seed order has waited five hours, the user is at the desk, and LOBBY's lines fail"):
        garden = start_chats(home, chats)
        stays_here(home)
        clock_at(home, -5 * HOUR)
        ask(home, garden, "seed order")
        clock_at(home, 0)
        typed(chats, "good morning")
        broken_lines(home)
    with when("the check wakes LOBBY for the sweep, and the sweep fails, so it stays due"):
        assert woken(home, chats, 5) is not None and "due" in periodic_state(home)
    with and_("30 minutes later GARDEN asks about the frost cover, and its garden sensor job waits for that answer"):
        clock_at(home, 35)
        ask(home, garden, "frost cover")
        holds_up(home, garden, "frost cover", "garden sensor job")
    with then("no check in the next hour wakes LOBBY, since the user's next prompt takes the due sweep"):
        assert checks(home, 40, 100) == []


def test_a_question_that_holds_up_work_wakes_the_coordinator_only_once(home, chats):
    with given("the user typed good night two hours ago and is away, and LOBBY's lines fail"):
        garden = start_chats(home, chats)
        typed(chats, "good night")
        broken_lines(home)
        clock_at(home, 2 * HOUR)
        assert away_status(home) != "not away"
    with when("GARDEN asks about the frost cover, its garden sensor job waits for it, and the check wakes LOBBY"):
        ask(home, garden, "frost cover")
        holds_up(home, garden, "frost cover", "garden sensor job")
        lines = woken(home, chats, 2 * HOUR + 5)
    with then("LOBBY's lines fail, so no dialog line comes"):
        assert lines is not None and rows_in(lines, DIALOG) == []
    with and_("the checks every five minutes for the next two hours stay quiet all the same"):
        assert checks(home, 2 * HOUR + 10, 4 * HOUR + 10) == []


def test_a_listed_question_that_starts_to_hold_up_work_wakes_the_coordinator(home, chats):
    with given("the user typed good night, and LOBBY's lines list GARDEN's seed order, which holds up nothing"):
        garden = start_chats(home, chats)
        typed(chats, "good night")
        ask(home, garden, "seed order")
        assert rows_in(message(chats), LISTED) == ["seed order"]
    with when("two hours later, while the user is away, GARDEN's sowing job starts to wait for that answer"):
        clock_at(home, 2 * HOUR)
        holds_up(home, garden, "seed order", "sowing job")
        assert away_status(home) != "not away"
    with then("the next check wakes LOBBY, whose lines name the seed order for a dialog"):
        assert rows_in(woken(home, chats, 2 * HOUR + 5) or "", DIALOG) == ["seed order"]
    with and_("no later check wakes LOBBY for it again"):
        assert checks(home, 2 * HOUR + 10, 3 * HOUR) == [] and home.errors() == ""


def test_with_away_guard_off_only_a_new_question_that_holds_up_work_wakes_the_coordinator(home, chats):
    with given("away_guard is off, the water plan has not moved for 28 hours, and the seed order has waited five hours"):
        garden = start_chats(home, chats)
        home.step("off", "away_guard")
        stalled(home, garden, 28)
        clock_at(home, -5 * HOUR)
        ask(home, garden, "seed order")
        clock_at(home, 0)
        typed(chats, "good morning")
    with when("the check runs every 30 minutes for nine hours"):
        quiet = checks(home, 5, 9 * HOUR, every=30)
    with then("it never wakes LOBBY for the old question or the stalled task"):
        assert quiet == []
    with when("GARDEN asks about the frost cover, and its garden sensor job waits for that answer"):
        clock_at(home, 9 * HOUR + 1)
        ask(home, garden, "frost cover")
        holds_up(home, garden, "frost cover", "garden sensor job")
    with then("the check three minutes later wakes LOBBY, whose lines name only the frost cover for a dialog"):
        assert rows_in(woken(home, chats, 9 * HOUR + 5) or "", DIALOG) == ["frost cover"]
    with and_("the doctor says in one line that only this kind of wake runs"):
        assert "away_guard is off" in home.step("doctor").stdout and home.errors() == ""


def test_a_busy_night_wakes_the_coordinator_at_most_ten_times_a_day(home, chats):
    with given("the user typed good night two hours ago and is away"):
        garden = start_chats(home, chats)
        typed(chats, "good night")
        clock_at(home, 2 * HOUR)
        assert away_status(home) != "not away"
    with when("GARDEN asks twelve questions that hold up work, one every ten minutes, and the check runs after each"):
        found = []
        for bed in range(1, 13):
            asked_at = 2 * HOUR + bed * 10
            clock_at(home, asked_at)
            ask(home, garden, f"cover for bed {bed}")
            holds_up(home, garden, f"cover for bed {bed}", f"planting bed {bed}")
            found += checks(home, asked_at + 5, asked_at + 5)
    with then("the first ten questions each wake LOBBY once, and the last two wake nothing"):
        assert found == [2 * HOUR + bed * 10 + 5 for bed in range(1, 11)]
    with and_("no check later that night wakes LOBBY either"):
        assert checks(home, 4 * HOUR + 30, 8 * HOUR, every=30) == []
    with and_("the doctor counts the ten wakes and warns that the check reached its cap"):
        doctor = home.step("doctor").stdout
        assert "woke the coordinator 10 times in the last day" in doctor and "cap of 10 wakes" in doctor
        assert home.errors() == ""


def test_a_question_that_a_dialog_already_asked_wakes_nothing(home, chats):
    with given("the user typed good night and is away, and GARDEN's frost cover holds up its garden sensor job"):
        garden = start_chats(home, chats)
        typed(chats, "good night")
        clock_at(home, 2 * HOUR)
        ask(home, garden, "frost cover")
        holds_up(home, garden, "frost cover", "garden sensor job")
    with and_("LOBBY's lines name it for a dialog, and a dialog asked it, so the state keeps it as asked, not held"):
        assert rows_in(message(chats), DIALOG) == ["frost cover"]
        asked_by_a_dialog(home)
    with then("no check in the next two hours wakes LOBBY"):
        assert checks(home, 2 * HOUR + 5, 4 * HOUR) == [] and home.errors() == ""


def test_a_question_an_older_hub_only_named_for_a_dialog_still_wakes_the_coordinator(home, chats):
    with given("the user typed good night and is away, and GARDEN's frost cover holds up its garden sensor job"):
        garden = start_chats(home, chats)
        typed(chats, "good night")
        clock_at(home, 2 * HOUR)
        ask(home, garden, "frost cover")
        holds_up(home, garden, "frost cover", "garden sensor job")
    with and_("an older hub's lines named it for a dialog, so its state keeps it as held, and no dialog asked it"):
        assert rows_in(message(chats), DIALOG) == ["frost cover"]
        held_by_an_older_hub(home)
    with then("the check five minutes later wakes LOBBY, whose lines name the frost cover for a dialog"):
        assert rows_in(woken(home, chats, 2 * HOUR + 5) or "", DIALOG) == ["frost cover"] and home.errors() == ""


def test_question_lines_come_even_when_the_due_sweep_can_not_be_taken(home, chats):
    with given("the seed order has waited five hours, the user is at the desk, and LOBBY's lines listed it"):
        garden = start_chats(home, chats)
        stays_here(home)
        clock_at(home, -5 * HOUR)
        ask(home, garden, "seed order")
        clock_at(home, 0)
        assert rows_in(typed(chats, "good morning"), LISTED) == ["seed order"]
    with when("the check leaves a sweep due, GARDEN asks about the bean variety, and the lock of the sweep breaks"):
        clock_at(home, 5)
        prompt = check(home)["prompt"]
        clock_at(home, 6)
        ask(home, garden, "bean variety")
        broken_lock(home)
        lines = typed(chats, prompt)
    with then("LOBBY's lines still list the bean variety, and the sweep stays due"):
        assert rows_in(lines, LISTED) == ["bean variety"] and rows_in(lines, DIALOG) == []
        assert "due" in periodic_state(home)
    with when("the lock works again, and the user types"):
        os.rmdir(state_file(home, "coordinator_periodic.lock"))
        clock_at(home, 8)
        again = typed(chats, "how are the beds?")
    with then("the due sweep names the seed order for a dialog, and the bean variety is not listed twice"):
        assert rows_in(again, DIALOG) == ["seed order"] and rows_in(again, LISTED) == []
        assert "due" not in periodic_state(home) and home.errors() == ""


def test_a_wake_that_comes_while_a_prompt_runs_keeps_its_own_sweep(home, chats, monkeypatch):
    with given("the seed order has waited five hours, the user is at the desk, and GARDEN asks about the bean variety"):
        garden = start_chats(home, chats)
        stays_here(home)
        clock_at(home, -5 * HOUR)
        ask(home, garden, "seed order")
        clock_at(home, 0)
        typed(chats, "good morning")
        clock_at(home, 1)
        ask(home, garden, "bean variety")
    with and_("at 0:05 the check leaves a sweep due for the seed order only"):
        clock_at(home, 5)
        assert check(home)["prompt"] is not None
        first = periodic_state(home)["due"]
        assert len(first["rows"]) == 1
    with when("the user types at 4:10, and while LOBBY's hook runs, the check wakes LOBBY again for both questions"):
        clock_at(home, 4 * HOUR + 10)
        prompts = []
        lines = prompt_in_process(home, chats, monkeypatch, "how are the beds?",
                                  lambda: prompts.append(check(home)["prompt"]))
        second = periodic_state(home).get("due")
    with then("the typed prompt lists the bean variety, and leaves the new sweep due for its own wake"):
        assert prompts[0] is not None and rows_in(lines, LISTED) == ["bean variety"] and rows_in(lines, DIALOG) == []
        assert second is not None and second["at"] != first["at"] and len(second["rows"]) == 2
    with and_("the new wake's prompt names both questions for a dialog"):
        assert rows_in(typed(chats, prompts[0]), DIALOG) == ["seed order", "bean variety"] and home.errors() == ""

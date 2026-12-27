"""Due work is the jobs hub owes a chat. A script finds them, and the periodic check hands them out even while the
coordinator chat is never idle.

A made-up kind, the frost check, finds beds to cover from a file the scenario writes, and counts a bed as done when
another file names it. The check runs as the mod runs it, with --busy while the coordinator is busy. The scenario
plays the mod: it delivers each message the check hands out and reports it with `check sent`. LOBBY is the
coordinator, and GARDEN is a chat that works.
"""
import json
import os
import re
import shlex
import sys
import time

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN
from steps import and_, given, then, when
from test_alarm_widget import block
from test_board_kinds import in_chat
from test_due_work_texts import COORDINATOR as TEXTS, STEP, fill
from test_periodic_sweep import DIALOG, HOUR, PERIODIC, broken_lock, periodic_state, state_file, stays_here
from test_when_to_ask import START, ask, away_status, clock_at, holds_up, rows_in, shown, start_chats, typed

GARDEN = SESSIONS.get("GARDEN", "GARDEN")
COORDINATOR = "coordinator"  # the chat an item names when it is for the coordinator, whatever its session
FROST_TEXT = "Cover the {bed} against frost tonight."
FROST_TITLE = "Frost check"
TARP_TEXT = "Lay a tarp over the {bed} before dark."  # a second text, which an item names with text_file
TARP_FILE = "parts/demo_frost/text/due_tarp.md"
AGAIN_HOURS = 6
FROST_KIND = ('KINDS.append(Kind("frost", "demo_frost", "parts/demo_frost/frost.py", "message", '
              f'"parts/demo_frost/text/due_frost.md", 2, {AGAIN_HOURS}, '
              '"parts/demo_frost/text/due_frost_title.md"{follows}))\n')
FROST_PART = {
    "$schema": "../../../../schema/part.schema.json",
    "id": "demo_frost",
    "family": "notify",
    "kind": "hook",
    "default": "on",
    "privacy": "none",
    "runs_in": ["claude_code"],
    "does": "A made-up kind of due work for the tests. It finds beds to cover from a file and has no handler.",
}
FROST_FUNCTIONS = '''"""The frost check. The beds in frost_due.json are due, and a bed in frost_looked.json is done."""
import json
import os

from hub import files


def read(name, empty):
    path = files.state_path(name)
    if not os.path.exists(path):
        return empty
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def found(now):
    due = read("frost_due.json", [])
    if due == "broken":
        raise ValueError("the frost file can not be read")
    return due


def done(record, now):
    return record["key"] in read("frost_looked.json", [])


def again(record, now):
    return read("frost_again.json", {}).get(record["key"], 0) > record.get("handed_at", 0)
'''


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def frost_kind(home, follows=False):
    """Add the frost check to the installed plugin: its part, its functions, its texts and its line in the table.
    With follows, its records follow their items."""
    table = os.path.join(home.plugin, "lib", "hub", "due_work.py")
    with open(table, encoding="utf-8") as handle:
        source = handle.read()
    with open(table, "w", encoding="utf-8") as handle:
        handle.write(source + "\n" + FROST_KIND.format(follows=", follows=True" if follows else ""))
    folder = os.path.join(home.plugin, "parts", "demo_frost")
    os.makedirs(os.path.join(folder, "text"))
    with open(os.path.join(folder, "part.json"), "w", encoding="utf-8") as handle:
        json.dump(FROST_PART, handle)
    with open(os.path.join(folder, "frost.py"), "w", encoding="utf-8") as handle:
        handle.write(FROST_FUNCTIONS)
    with open(os.path.join(folder, "text", "due_frost.md"), "w", encoding="utf-8") as handle:
        handle.write(FROST_TEXT + "\n")
    with open(os.path.join(folder, "text", "due_frost_title.md"), "w", encoding="utf-8") as handle:
        handle.write(FROST_TITLE + "\n")
    with open(os.path.join(home.plugin, TARP_FILE), "w", encoding="utf-8") as handle:
        handle.write(TARP_TEXT + "\n")
    home.step("apply")
    home.step("on", "demo_frost")


def bed(name, chat, minute, route=None):
    """One bed as the frost check finds it, due since that minute of the scenario's clock."""
    return dict({"key": name, "chat": chat, "since": START + minute * 60, "values": {"bed": name}},
                **({"route": route} if route else {}))


def due(home, *beds):
    write_state(home, "frost_due.json", list(beds))


def looked(home, *names):
    write_state(home, "frost_looked.json", list(names))


def write_state(home, name, value):
    with open(state_file(home, name), "w", encoding="utf-8") as handle:
        json.dump(value, handle)


def line(name):
    return FROST_TEXT.format(bed=name)


def check(home, minute, busy=True):
    """The check as the mod runs it in LOBBY at this minute, as JSON."""
    clock_at(home, minute)
    found = home.step_from_mod("check", "--session", SESSIONS["LOBBY"], "--json", *(["--busy"] if busy else []))
    return json.loads(found.stdout)


def quiet(found):
    return found["prompt"] is None and not found.get("sends")


def loud_checks(home, start, end, every=60, busy=True):
    """The minutes from start to end at which the check printed a prompt or handed out a message."""
    return [minute for minute in range(start, end + 1, every) if not quiet(check(home, minute, busy))]


def sent(home, send, outcome="delivered", check=True):
    return home.step_from_mod("check", "sent", send["id"], str(send["attempt"]), outcome, check=check)


def frost_alarms(home, name):
    return [row for row in block(home)["rows"] if name in json.dumps(row)]


def press(home, alarm, label):
    button = next(button for button in alarm["buttons"] if button["label"] == label)
    home.step_from_mod(*button["args"])


def wakes(home):
    return periodic_state(home).get("wakes", [])


def test_due_work_reaches_every_chat_while_the_coordinator_is_never_idle(home, chats):
    night = 14 * HOUR  # 22:00
    with given("GARDEN and LOBBY run, the frost check is on, and LOBBY is busy at every check"):
        start_chats(home, chats)
        frost_kind(home)
    with when("the frost check finds the rose bed for GARDEN at 22:00"):
        due(home, bed("rose bed", GARDEN, night))
        first = check(home, night)
    with then("the first check hands out one message to GARDEN and wakes nobody"):
        assert first["prompt"] is None
        assert [(send["session"], send["text"]) for send in first["sends"]] == [(GARDEN, line("rose bed"))]
    with when("the mod delivers it and reports it"):
        sent(home, first["sends"][0])
    with then("the next checks hand it out no more"):
        assert loud_checks(home, night + 30, night + 60, every=30) == []
    with when("GARDEN covers the rose bed, and the frost check stops finding it"):
        looked(home, "rose bed")
        assert quiet(check(home, night + 70))
        due(home)
    with then("the checks stay quiet, and GARDEN's next prompt carries no frost line"):
        assert quiet(check(home, night + 80))
        assert "frost" not in typed(chats, "how are the beds?", chat="GARDEN")

    with when("the frost check finds the herb bed for the coordinator"):
        due(home, bed("herb bed", COORDINATOR, night + 90))
        found = check(home, night + 90)
    with then("no prompt comes and no wake is counted, since LOBBY is busy"):
        assert quiet(found) and wakes(home) == []
    with and_("LOBBY's next prompt carries the line once"):
        assert line("herb bed") in typed(chats, "what is next?")
        assert quiet(check(home, night + 100))
        assert line("herb bed") not in typed(chats, "and then?")
    looked(home, "rose bed", "herb bed")

    with when("the frost check finds the pond edge for GARDEN's next turn"):
        due(home, bed("pond edge", GARDEN, night + 120, route="next_turn"))
        found = check(home, night + 120)
    with then("nothing is sent, and GARDEN's next prompt carries the line once"):
        assert quiet(found)
        assert line("pond edge") in typed(chats, "anything for me?", chat="GARDEN")
        assert line("pond edge") not in typed(chats, "anything else?", chat="GARDEN")
    looked(home, "rose bed", "herb bed", "pond edge")

    frame = night + 3 * HOUR
    with when("the frost check finds the cold frame for the coordinator, and nobody types for two hours"):
        due(home, bed("cold frame", COORDINATOR, frame))
        assert loud_checks(home, frame, frame + 60) == []
        assert wakes(home) == []
        late = check(home, frame + 2 * HOUR)
    with then("one alarm on the band names the cold frame, with Try again and Skip"):
        assert quiet(late)
        [alarm] = frost_alarms(home, "cold frame")
        assert {"Try again", "Skip"} <= {button["label"] for button in alarm["buttons"]}
    with when("the user presses Try again"):
        press(home, alarm, "Try again")
        check(home, frame + 2 * HOUR + 5)
    with then("the alarm goes, and LOBBY's next prompt carries the line again"):
        assert frost_alarms(home, "cold frame") == []
        assert line("cold frame") in typed(chats, "what is waiting?")
    with when("two more hours pass with nothing done, and the user presses Skip on the new alarm"):
        check(home, frame + 4 * HOUR + 5)
        [alarm] = frost_alarms(home, "cold frame")
        press(home, alarm, "Skip")
        skipped = frame + 4 * HOUR + 10
    with then("the alarm goes, and the cold frame stays ended until six hours pass, though the check still finds it"):
        assert frost_alarms(home, "cold frame") == []
        assert loud_checks(home, skipped, skipped + (AGAIN_HOURS - 1) * HOUR) == []
        assert line("cold frame") not in typed(chats, "quiet night?")
        check(home, skipped + AGAIN_HOURS * HOUR)
        assert line("cold frame") in typed(chats, "anything new?")
    with when("its next alarm stays unpressed for a day"):
        again = skipped + AGAIN_HOURS * HOUR
        check(home, again + 2 * HOUR)
        assert len(frost_alarms(home, "cold frame")) == 1
        assert loud_checks(home, again + 4 * HOUR, again + 26 * HOUR, every=2 * HOUR) == []
    with then("it counts as Skip: the alarm is gone, and the cold frame comes back only after six more hours"):
        assert frost_alarms(home, "cold frame") == []
        ended = again + 26 * HOUR
        assert line("cold frame") not in typed(chats, "still there?")
        check(home, ended + AGAIN_HOURS * HOUR)
        assert line("cold frame") in typed(chats, "and now?")
        assert home.errors() == ""


def test_the_sweep_moves_into_due_work_and_waits_for_a_busy_coordinator(home, chats):
    with given("GARDEN asks about the seed order, and the frost check is on"):
        garden = start_chats(home, chats)
        frost_kind(home)
        stays_here(home)
        typed(chats, "good morning")
        ask(home, garden, "seed order")
    with when("the user types at 4:50, and the check runs at 5:00 while LOBBY is idle"):
        clock_at(home, 4 * HOUR + 50)
        typed(chats, "how are the beds?")
        found = check(home, 5 * HOUR, busy=False)
    with then("it wakes LOBBY once, and LOBBY's lines name the seed order for a dialog"):
        assert found["prompt"].startswith(PERIODIC)
        lines = typed(chats, found["prompt"])
        assert rows_in(lines, DIALOG) == ["seed order"]
        assert len(wakes(home)) == 1
    with when("the user types good night at 5:30, comes back at 10:40, and stays at the desk"):
        home.step("set", "away_guard.idle_minutes", "60")  # back to the default, so the night counts as away
        clock_at(home, 5 * HOUR + 30)
        typed(chats, "good night")
        assert loud_checks(home, 6 * HOUR, 10 * HOUR + 30, every=30, busy=False) == []
        clock_at(home, 10 * HOUR + 40)
        typed(chats, "good morning")
        assert away_status(home) == "not away"
        stays_here(home)
    with and_("LOBBY is busy at the check at 14:45, four hours after the return"):
        later = check(home, 14 * HOUR + 45)
    with then("it prints no prompt and counts no wake, and it leaves the sweep due"):
        assert quiet(later) and len(wakes(home)) == 1
        assert "due" in periodic_state(home)
    with and_("LOBBY's next prompt names the seed order for a dialog"):
        clock_at(home, 14 * HOUR + 50)
        lines = typed(chats, "what did I miss?")
        assert rows_in(lines, DIALOG) == ["seed order"]
        assert "due" not in periodic_state(home)
    with when("the check woke LOBBY ten times in the last day, and the frost check finds a bed for the coordinator"):
        state = periodic_state(home)
        state["wakes"] = [(START + (14 * HOUR + 50) * 60) - hour * 3600 for hour in range(10)]
        write_state(home, "coordinator_periodic.json", state)
        due(home, bed("seed tray", COORDINATOR, 15 * HOUR))
        capped = check(home, 15 * HOUR, busy=False)
    with then("no prompt comes even while LOBBY is idle, and the line waits for LOBBY's next prompt"):
        assert quiet(capped) and len(wakes(home)) == 10
        assert line("seed tray") in typed(chats, "back again")
        assert home.errors() == ""


def due_alarms(home):
    return [row for row in block(home)["rows"] if row["id"].startswith("due:")]


def waited(home, garden, name, hours_ago=5):
    """GARDEN asked about this that long ago, so the question has waited past the four-hour period."""
    clock_at(home, -hours_ago * HOUR)
    ask(home, garden, name)
    clock_at(home, 0)


def test_try_again_on_a_lost_sweep_leaves_one_new_sweep_that_ends_once_taken(home, chats):
    with given("the seed order has waited five hours, and the user typed at 23:55 and then went to bed"):
        garden = start_chats(home, chats)
        waited(home, garden, "seed order")
        clock_at(home, -5)
        typed(chats, "good night")
    with when("the check runs at midnight while LOBBY is busy, and nobody types for two hours"):
        assert quiet(check(home, 0))
        assert "due" in periodic_state(home)
        assert loud_checks(home, 60, 2 * HOUR) == []
    with then("one alarm on the band says the sweep is late, with Try again and Skip"):
        [alarm] = due_alarms(home)
        assert {"Try again", "Skip"} <= {button["label"] for button in alarm["buttons"]}
    with when("the sweep stays untaken past four hours, so it is lost, and then the user presses Try again"):
        assert loud_checks(home, 3 * HOUR, 4 * HOUR + 5, every=65) == []
        assert "lost" in periodic_state(home)
        press(home, alarm, "Try again")
        woken = check(home, 4 * HOUR + 15, busy=False)
    with then("the alarm goes, a new sweep is due, and that check wakes idle LOBBY for it once"):
        assert due_alarms(home) == []
        assert "due" in periodic_state(home)
        assert woken["prompt"] is not None and woken["prompt"].startswith(PERIODIC) and len(wakes(home)) == 1
        assert quiet(check(home, 4 * HOUR + 17, busy=False)) and len(wakes(home)) == 1
    with when("the woken prompt takes the new sweep, whose lines name the seed order for a dialog"):
        clock_at(home, 4 * HOUR + 20)
        assert rows_in(typed(chats, woken["prompt"]), DIALOG) == ["seed order"]
    with then("the next check counts the sweep as done, and no alarm comes back in the next six hours"):
        check(home, 4 * HOUR + 30)
        assert {record["state"] for record in periodic_state(home)["items"].values()} == {"done"}
        assert loud_checks(home, 5 * HOUR, 11 * HOUR) == []
        assert due_alarms(home) == []
        assert home.errors() == ""


def test_skip_on_a_late_sweep_ends_it_until_the_next_period(home, chats):
    with given("the seed order has waited five hours, and the user typed at 23:55 and then went to bed"):
        garden = start_chats(home, chats)
        waited(home, garden, "seed order")
        clock_at(home, -5)
        typed(chats, "good night")
    with when("the midnight sweep stays untaken while LOBBY is busy, and the user presses Skip on its alarm at 2:05"):
        assert quiet(check(home, 0))
        assert loud_checks(home, 60, 2 * HOUR) == []
        [alarm] = due_alarms(home)
        clock_at(home, 2 * HOUR + 5)
        press(home, alarm, "Skip")
    with then("the alarm goes, and the sweep counts as skipped"):
        assert due_alarms(home) == []
        assert {record["state"] for record in periodic_state(home)["items"].values()} == {"skipped"}
    with when("the user works in GARDEN at 2:10, and the check runs at 2:30 while LOBBY is idle"):
        clock_at(home, 2 * HOUR + 10)
        typed(chats, "how is the soil?", chat="GARDEN")
        idle = check(home, 2 * HOUR + 30, busy=False)
    with then("it does not wake LOBBY for the skipped sweep, which is no longer due"):
        assert quiet(idle) and wakes(home) == []
        assert "due" not in periodic_state(home)
    with and_("LOBBY's next prompt at 2:35 names the seed order only as the return brings it, and LOBBY asks it"):
        clock_at(home, 2 * HOUR + 35)
        assert rows_in(typed(chats, "anything new?"), DIALOG) == ["seed order"]
        shown(chats, "Is the seed order still wanted?")
    with and_("the prompt after it names nothing, and no sweep is due"):
        clock_at(home, 2 * HOUR + 38)
        assert rows_in(typed(chats, "and the beds?"), DIALOG) == []
        assert "due" not in periodic_state(home)
    with then("the checks until the next period leave no new sweep and raise no alarm"):
        assert loud_checks(home, 2 * HOUR + 40, 3 * HOUR + 50, every=10) == []
        assert loud_checks(home, 4 * HOUR, 4 * HOUR + 30, every=10) == []
        assert due_alarms(home) == [] and "due" not in periodic_state(home)
    with when("the user comes back in GARDEN at 6:40 and stays, and the check runs at 10:45 while LOBBY is idle"):
        clock_at(home, 6 * HOUR + 40)
        typed(chats, "I am back", chat="GARDEN")
        stays_here(home)
        found = check(home, 10 * HOUR + 45, busy=False)
    with then("the next period's sweep wakes LOBBY as usual, for the seed order that still waits"):
        assert found["prompt"] is not None and found["prompt"].startswith(PERIODIC)
        clock_at(home, 10 * HOUR + 46)
        assert rows_in(typed(chats, found["prompt"]), DIALOG) == ["seed order"]
        assert home.errors() == ""


def test_a_try_again_sweep_counts_as_the_sweep_so_the_return_does_not_bring_a_second(home, chats):
    with given("the seed order has waited five hours, and the user typed at 23:55 and then went to bed"):
        garden = start_chats(home, chats)
        waited(home, garden, "seed order")
        clock_at(home, -5)
        typed(chats, "good night")
    with when("the midnight sweep is lost while nobody types, and the user presses Try again at 4:10"):
        assert quiet(check(home, 0))
        assert loud_checks(home, 60, 2 * HOUR) == []
        assert loud_checks(home, 3 * HOUR, 4 * HOUR + 5, every=65) == []
        assert "lost" in periodic_state(home)
        [alarm] = due_alarms(home)
        clock_at(home, 4 * HOUR + 10)
        press(home, alarm, "Try again")
        assert quiet(check(home, 4 * HOUR + 15))
        assert periodic_state(home)["due"]["woken"] is False
    with and_("the user comes back at 4:20, and that prompt takes the new sweep, which names the seed order"):
        clock_at(home, 4 * HOUR + 20)
        assert rows_in(typed(chats, "what did I miss?"), DIALOG) == ["seed order"]
        assert away_status(home) == "not away" and "due" not in periodic_state(home)
    with then("the checks while LOBBY is idle in the next hours bring no second sweep"):
        assert loud_checks(home, 4 * HOUR + 25, 5 * HOUR + 25, every=30, busy=False) == []
        assert "due" not in periodic_state(home) and wakes(home) == []
        assert home.errors() == ""


def test_a_sweep_left_due_while_lobby_is_busy_wakes_it_once_idle_under_the_cap_with_the_user_here(home, chats):
    with given("the seed order has waited five hours, and the user is at the desk"):
        garden = start_chats(home, chats)
        stays_here(home)
        waited(home, garden, "seed order")
        typed(chats, "good morning")
    with when("the check runs at 5:00 while LOBBY is busy"):
        assert quiet(check(home, 5 * HOUR))
    with then("it leaves the sweep due and counts no wake"):
        assert "due" in periodic_state(home) and wakes(home) == []
    with when("the day already holds ten wakes, and the check runs at 5:05 while LOBBY is idle"):
        state = periodic_state(home)
        day_ago = START + (5 * HOUR + 7) * 60 - 24 * 3600
        write_state(home, "coordinator_periodic.json",
                    dict(state, wakes=[day_ago] + [START + (5 - hour) * 3600 for hour in range(1, 10)]))
        capped = check(home, 5 * HOUR + 5, busy=False)
    with then("it does not wake LOBBY, and the sweep stays due"):
        assert quiet(capped) and len(wakes(home)) == 10 and "due" in periodic_state(home)
    with when("the user has left the desk by 5:10, when the oldest wake has left the day"):
        home.step("set", "away_guard.idle_minutes", "60")
        away = check(home, 5 * HOUR + 10, busy=False)
    with then("the idle check does not wake LOBBY while the user is away"):
        assert quiet(away) and len(wakes(home)) == 10
    with when("the user comes back in GARDEN at 5:20, and the check runs at 5:25 while LOBBY is idle"):
        clock_at(home, 5 * HOUR + 20)
        typed(chats, "I am back", chat="GARDEN")
        found = check(home, 5 * HOUR + 25, busy=False)
    with then("it wakes LOBBY with the sweep, and counts one wake"):
        assert found["prompt"] is not None and found["prompt"].startswith(PERIODIC)
        assert len(wakes(home)) == 11 and wakes(home)[-1] == START + (5 * HOUR + 25) * 60
    with and_("the woken prompt names the seed order for a dialog and takes the sweep"):
        clock_at(home, 5 * HOUR + 26)
        assert rows_in(typed(chats, found["prompt"]), DIALOG) == ["seed order"]
        assert "due" not in periodic_state(home)
    with then("the idle checks in the next hour do not wake LOBBY again"):
        assert loud_checks(home, 5 * HOUR + 30, 6 * HOUR + 30, every=10, busy=False) == []
        assert len(wakes(home)) == 11 and home.errors() == ""


def test_a_question_that_holds_up_work_wakes_lobby_while_the_user_is_away_and_a_busy_sweep_waits(home, chats):
    with given("the seed order has waited five hours, and the user typed good night at midnight"):
        garden = start_chats(home, chats)
        waited(home, garden, "seed order")
        typed(chats, "good night")
    with when("the check runs at midnight while LOBBY is busy, and again at 1:30 while LOBBY is idle"):
        assert quiet(check(home, 0))
        assert periodic_state(home)["due"]["woken"] is False
        assert quiet(check(home, 90, busy=False))
    with then("the sweep waits for the user, who is away"):
        assert away_status(home) != "not away" and wakes(home) == []
    with when("at 2:00 GARDEN asks about the frost cover, and its garden sensor job waits for that answer"):
        clock_at(home, 2 * HOUR)
        ask(home, garden, "frost cover")
        holds_up(home, garden, "frost cover", "garden sensor job")
    with then("the idle check one minute later still waits for GARDEN's own message"):
        assert quiet(check(home, 2 * HOUR + 1, busy=False))
    with when("the idle check runs at 2:05"):
        woken = check(home, 2 * HOUR + 5, busy=False)
    with then("it wakes LOBBY once, whose lines take the left sweep and name the frost cover for a dialog while the "
              "user is away"):
        assert woken["prompt"] is not None and woken["prompt"].startswith(PERIODIC) and len(wakes(home)) == 1
        clock_at(home, 2 * HOUR + 6)
        assert rows_in(typed(chats, woken["prompt"]), DIALOG) == ["frost cover"]
        assert away_status(home) != "not away" and "due" not in periodic_state(home)
    with and_("the idle checks in the next two hours do not wake LOBBY again"):
        assert loud_checks(home, 2 * HOUR + 10, 4 * HOUR + 10, every=20, busy=False) == []
        assert len(wakes(home)) == 1 and home.errors() == ""


@pytest.mark.parametrize("pressed", [3 * HOUR + 55, 4 * HOUR + 2])
def test_try_again_while_a_new_sweep_is_due_keeps_both_sweeps_rows(home, chats, pressed):
    with given("GARDEN asked about the fence paint at 15:00, and a sweep at 20:00 named it for a dialog"):
        garden = start_chats(home, chats)
        stays_here(home)
        clock_at(home, -9 * HOUR)
        ask(home, garden, "fence paint")
        typed(chats, "good evening")
        first = check(home, -4 * HOUR, busy=False)
        assert rows_in(typed(chats, first["prompt"]), DIALOG) == ["fence paint"]
    with and_("GARDEN asks about the seed order at 23:55, and LOBBY lists it"):
        clock_at(home, -5)
        ask(home, garden, "seed order")
        assert "seed order" in typed(chats, "good morning")
    with when("the midnight sweep for the fence paint stays untaken while LOBBY is busy, so one alarm comes at 2:00"):
        assert quiet(check(home, 0))
        assert [row[1] for row in periodic_state(home)["due"]["rows"]] == ["fence paint"]
        assert loud_checks(home, 60, 3 * HOUR) == []
        [alarm] = due_alarms(home)
    with and_("the 4:00 check leaves a new sweep for the seed order alone, since the fence paint now waits eight "
              "hours, and the user presses Try again just before or after it"):
        after_press = pressed + 5 - pressed % 5
        if pressed > 4 * HOUR:
            assert quiet(check(home, 4 * HOUR))
            assert [row[1] for row in periodic_state(home)["due"]["rows"]] == ["seed order"]
        clock_at(home, pressed)
        press(home, alarm, "Try again")
        assert quiet(check(home, after_press))
    with then("one sweep is due, and it holds the rows of both sweeps"):
        mark = periodic_state(home)["due"]
        assert sorted(row[1] for row in mark["rows"]) == ["fence paint", "seed order"]
    with and_("LOBBY's next prompt names the fence paint and the seed order, already listed, for a dialog"):
        clock_at(home, after_press + 5)
        lines = typed(chats, "what did I miss?")
        assert rows_in(lines, DIALOG) == ["fence paint", "seed order"]
        assert "due" not in periodic_state(home) and home.errors() == ""


def late_marks(home):
    """When each sweep with an alarm went out, as hours of the scenario's clock."""
    return [(record["since"] - START) / 3600 for record in periodic_state(home).get("items", {}).values()
            if record["state"] == "late"]


def test_a_sweep_that_a_newer_sweep_replaced_raises_no_alarm_with_an_hourly_period(home, chats):
    with given("the sweep runs every hour, the seed order has waited five hours, and the user is at the desk"):
        garden = start_chats(home, chats)
        stays_here(home)
        home.step("set", "coordinator.task_sweep.periodic.every_hours", "1")
        waited(home, garden, "seed order")
        typed(chats, "good morning")
    with when("LOBBY stays busy at every check for five hours"):
        marks, alarms_at = [], []
        for minute in range(0, 5 * 60 + 1, 15):
            check(home, minute)
            at = periodic_state(home).get("due", {}).get("at")
            marks += [] if at is None or (at - START) / 3600 in marks else [(at - START) / 3600]
            alarms_at += [(minute / 60, late_marks(home))] if due_alarms(home) and not alarms_at else []
    with then("sweeps go out at 0:00, 1:00 and 3:00, as the seed order's wait backs off"):
        assert marks == [0, 1, 3]
    with and_("the one alarm comes at 2:00 for the 1:00 sweep, whose clock runs from the 0:00 sweep it replaced, and "
              "none comes for the replaced sweep"):
        assert alarms_at == [(2, [1])]
        [late] = [record for record in periodic_state(home)["items"].values() if record["state"] == "late"]
        assert late["out_at"] == START
        assert len(due_alarms(home)) == 1 and home.errors() == ""


def raised_alarms(home, seen):
    """The late records this check raised an alarm for, each as (id, when it went late), leaving out those in seen."""
    return [(key, record["late_at"]) for key, record in periodic_state(home).get("items", {}).items()
            if record["state"] == "late" and (key, record["late_at"]) not in seen]


def test_a_day_of_hourly_sweeps_that_no_prompt_takes_raises_one_alarm_two_hours_after_the_first(home, chats):
    with given("the sweep runs every hour, the seed order has waited five hours, and the user is at the desk all day"):
        garden = start_chats(home, chats)
        home.step("set", "away_guard.idle_minutes", "1500")
        home.step("set", "coordinator.task_sweep.periodic.every_hours", "1")
        waited(home, garden, "seed order")
        typed(chats, "good morning")
    with when("LOBBY stays busy at a check every five minutes for 24 hours, GARDEN asks about the fence paint at 2:00, "
              "and the user presses Skip on the band's alarm at 23:30"):
        marks, raised, on_band = [], [], []
        for minute in range(0, 24 * 60 + 1, 5):
            clock_at(home, minute)
            if minute == 2 * 60:
                ask(home, garden, "fence paint")
            if minute == 23 * 60 + 30:
                on_band = due_alarms(home)
                for alarm in on_band[:1]:  # the first alarm on the band, when there is one
                    press(home, alarm, "Skip")
            check(home, minute)
            at = periodic_state(home).get("due", {}).get("at")
            marks += [] if at is None or (at - START) / 3600 in marks else [(at - START) / 3600]
            raised += [(minute / 60, entry) for entry in raised_alarms(home, [entry for _, entry in raised])]
    with then("new sweeps keep coming all day, and no prompt takes any of them"):
        assert marks == [0, 1, 3, 4, 6, 7, 10, 11, 14, 15, 18, 19, 22, 23]
    with and_("exactly one alarm comes, at 2:00, two hours after the first sweep of the chain, and it stays on the "
              "band until the Skip"):
        assert [hour for hour, _ in raised] == [2]
        assert len(on_band) == 1
    with and_("the Skip drops the 23:00 sweep that the chain had reached, and the alarm goes"):
        assert "due" not in periodic_state(home)
        assert due_alarms(home) == [] and home.errors() == ""


def test_skip_on_a_sweep_that_a_try_again_joined_keeps_the_joined_rows_due(home, chats):
    with given("a midnight sweep for the fence paint went late, and the 4:00 sweep for the seed order is due"):
        garden = start_chats(home, chats)
        stays_here(home)
        clock_at(home, -9 * HOUR)
        ask(home, garden, "fence paint")
        typed(chats, "good evening")
        first = check(home, -4 * HOUR, busy=False)
        assert rows_in(typed(chats, first["prompt"]), DIALOG) == ["fence paint"]
        clock_at(home, -5)
        ask(home, garden, "seed order")
        assert "seed order" in typed(chats, "good morning")
        assert quiet(check(home, 0))
        assert loud_checks(home, 60, 3 * HOUR) == []
        [fence_alarm] = due_alarms(home)
        assert quiet(check(home, 4 * HOUR))
    with when("the user presses Try again on the fence paint's alarm at 4:02, so its rows join the seed order sweep"):
        clock_at(home, 4 * HOUR + 2)
        press(home, fence_alarm, "Try again")
        assert quiet(check(home, 4 * HOUR + 5))
        assert sorted(row[1] for row in periodic_state(home)["due"]["rows"]) == ["fence paint", "seed order"]
    with and_("LOBBY stays busy, the 4:00 sweep goes late at 6:00, and the user presses Skip on its alarm"):
        assert loud_checks(home, 4 * HOUR + 10, 6 * HOUR + 10) == []
        [seed_alarm] = due_alarms(home)
        clock_at(home, 6 * HOUR + 12)
        press(home, seed_alarm, "Skip")
    with then("the skipped sweep's own row leaves, and the fence paint the user asked to try again stays due"):
        assert due_alarms(home) == []
        assert [row[1] for row in periodic_state(home)["due"]["rows"]] == ["fence paint"]
    with and_("the next check gives the fence paint an open record of its own, with its own clock"):
        assert quiet(check(home, 6 * HOUR + 15))
        records = periodic_state(home)["items"].values()
        assert [(record["state"], record["since"]) for record in records if record["state"] == "out"] == [
            ("out", START + (6 * HOUR + 12) * 60)]
    with and_("LOBBY's next prompt names the fence paint for a dialog and takes the sweep"):
        clock_at(home, 6 * HOUR + 20)
        assert rows_in(typed(chats, "what did I miss?"), DIALOG) == ["fence paint"]
        assert "due" not in periodic_state(home) and home.errors() == ""


def hourly_chain(home, chats, asked=None):
    """The hourly sweep for the seed order goes out at 0:00 and 1:00 while LOBBY stays busy, and its one alarm comes
    at 2:00. asked is (minute, row) when GARDEN also asks about a row then."""
    garden = start_chats(home, chats)
    stays_here(home)
    home.step("set", "coordinator.task_sweep.periodic.every_hours", "1")
    waited(home, garden, "seed order")
    typed(chats, "good morning")
    for minute in range(0, 2 * 60 + 1, 15):
        if asked and minute == asked[0]:
            clock_at(home, minute)
            ask(home, garden, asked[1])
        check(home, minute)
    [alarm] = due_alarms(home)
    return alarm


def test_try_again_on_the_alarm_of_a_chain_whose_newest_sweep_was_lost_sends_its_rows_again(home, chats):
    with given("hourly sweeps for the seed order went out at 0:00, 1:00 and 3:00 while LOBBY stayed busy, and the "
               "chain's one alarm came at 2:00"):
        alarm = hourly_chain(home, chats)
        assert loud_checks(home, 2 * 60 + 15, 4 * HOUR + 5, every=15) == []
        assert "due" not in periodic_state(home) and "lost" in periodic_state(home)
    with when("the user presses Try again at 4:10, after the 3:00 sweep was lost, and LOBBY is still busy at 4:15"):
        clock_at(home, 4 * HOUR + 10)
        press(home, alarm, "Try again")
        assert quiet(check(home, 4 * HOUR + 15))
    with then("the alarm goes, and a new sweep for the seed order is due"):
        assert due_alarms(home) == []
        assert [row[1] for row in periodic_state(home)["due"]["rows"]] == ["seed order"]
    with and_("the first idle check wakes LOBBY, whose prompt names the seed order for a dialog"):
        woken = check(home, 4 * HOUR + 20, busy=False)
        assert woken["prompt"] is not None and woken["prompt"].startswith(PERIODIC)
        clock_at(home, 4 * HOUR + 21)
        assert rows_in(typed(chats, woken["prompt"]), DIALOG) == ["seed order"]
        assert "due" not in periodic_state(home) and home.errors() == ""


@pytest.mark.parametrize("label", ["Skip", "Try again"])
def test_the_alarm_of_a_chain_takes_on_the_rows_of_each_newer_sweep_it_follows(home, chats, label):
    with given("hourly sweeps for the seed order went out at 0:00 and 1:00 while LOBBY stayed busy, GARDEN asked "
               "about the fence paint at 1:15, and the chain's one alarm came at 2:00"):
        alarm = hourly_chain(home, chats, asked=(75, "fence paint"))
    with and_("the 2:30 sweep holds only the fence paint, and the alarm follows it"):
        assert quiet(check(home, 2 * 60 + 30))
        assert [row[1] for row in periodic_state(home)["due"]["rows"]] == ["fence paint"]
        assert len(due_alarms(home)) == 1
    with when(f"the user presses {label} on the alarm at 2:40, and LOBBY is idle at 2:45"):
        clock_at(home, 2 * 60 + 40)
        press(home, alarm, label)
        idle = check(home, 2 * 60 + 45, busy=False)
    if label == "Skip":
        with then("the alarm goes, no sweep is due, and the idle check does not wake LOBBY"):
            assert due_alarms(home) == []
            assert "due" not in periodic_state(home)
            assert quiet(idle) and wakes(home) == [] and home.errors() == ""
    else:
        with then("the alarm goes, and the idle check wakes LOBBY for one sweep that holds both rows"):
            assert due_alarms(home) == []
            assert idle["prompt"] is not None and idle["prompt"].startswith(PERIODIC)
            assert sorted(row[1] for row in periodic_state(home)["due"]["rows"]) == ["fence paint", "seed order"]
            assert home.errors() == ""


STALLED_ROWS = {"now": "dig the north bed", "--waits-for": "water the beds", "--after": "fix shed door #2",
                "other": "compost turn", "checked": "mend the fence"}
ASKED_ROWS = ["seed order", "shed door"]  # a row only the user can decide, and the short name the # row is asked by
FILLED = {"<what>": "a reply from alex", "<question>": "Which way for it?", "<label>": "go on",
          "<what it leads to>": "the work goes on", "<name>": "shed door", "<reason>": "the posts come on Monday"}


def stalled_text_commands():
    """Each board command the stalled rows text names, as the words after the step, in the text's order."""
    line = fill(TEXTS, "due_stalled.md", rows='"water the beds" (28 hours)')
    return [shlex.split(command)[3:] for command in re.findall(r"`([^`]+)`", line) if command.startswith(STEP)]


def role(words):
    return next((flag for flag in ("--waits-for", "--after") if flag in words), "now" if words[2:3] == ["now"] and
                len(words) == 4 else words[2] if words[2:3] in (["ask"], ["checked"]) else "other")


def run_filled(home, garden, words, row):
    filled = [row if word == "<row>" else FILLED.get(word, re.sub(r"<[a-z ]+>", lambda found: FILLED.get(
        found.group(), found.group()), word)) for word in words]
    code, out, err = in_chat(home, garden, *filled, check=False)
    assert code == 0, f"{shlex.join(filled)} was refused: {out}{err}"


def test_every_board_command_the_stalled_rows_text_names_settles_a_real_row(home, chats):
    with given("GARDEN's six rows have not moved for 28 hours, and only the water plan is running"):
        garden = start_chats(home, chats)
        clock_at(home, -28 * HOUR)
        for row in [STALLED_ROWS["now"], STALLED_ROWS["--after"], STALLED_ROWS["other"], STALLED_ROWS["checked"],
                    ASKED_ROWS[0]]:
            in_chat(home, garden, "board", "task", "add", row)
        in_chat(home, garden, "board", "task", "now", STALLED_ROWS["--waits-for"])
        clock_at(home, 0)
    with when("GARDEN runs each command the stalled rows text names, in its order, filled for the row it fits"):
        commands = stalled_text_commands()
        assert [role(words) for words in commands] == ["now", "--waits-for", "ask", "--after", "other", "checked"]
        for words in commands:
            for row in ASKED_ROWS if role(words) == "ask" else [STALLED_ROWS[role(words)]]:
                run_filled(home, garden, words, row)
    with then("the board takes every one, and each row ends as the text says"):
        tasks = {task["text"]: task for task in json.loads(in_chat(home, garden, "board", "task", "list",
                                                                   "--json"))["tasks"]}
        assert tasks[STALLED_ROWS["now"]]["state"] == "working"
        assert tasks[STALLED_ROWS["--waits-for"]]["after"]["outside"]["text"] == FILLED["<what>"]
        assert {tasks[row]["state"] for row in ASKED_ROWS} == {"needs_you"}
        assert tasks[STALLED_ROWS["--after"]]["after"]["steps"] != []
        assert tasks[STALLED_ROWS["other"]]["state"] == "later"
        assert tasks[STALLED_ROWS["checked"]]["state"] == "queued"
        assert tasks[STALLED_ROWS["checked"]]["checked"]["why"] == FILLED["<reason>"]
        assert home.errors() == ""


def test_a_lost_save_resends_once_and_a_broken_kind_does_not_stop_the_sweep(home, chats):
    with given("GARDEN runs, the frost check is on, and it finds the rose bed for GARDEN"):
        garden = start_chats(home, chats)
        frost_kind(home)
        due(home, bed("rose bed", GARDEN, 10))
        first = check(home, 10)
        [send] = first["sends"]
    with when("the lock breaks, so the mod's report of the delivery can not be saved"):
        broken_lock(home)
        report = sent(home, send, check=False)
    with then("the report fails"):
        assert report.returncode != 0
    with when("the lock works again, and the check runs"):
        os.rmdir(state_file(home, "coordinator_periodic.lock"))
        again = check(home, 20)
    with then("it hands the rose bed out once more, as a new attempt"):
        assert [(resend["id"], resend["attempt"], resend["text"]) for resend in again["sends"]] == [
            (send["id"], send["attempt"] + 1, line("rose bed"))]
    with when("that delivery is saved"):
        sent(home, again["sends"][0])
    with then("no later check hands it out again"):
        assert loud_checks(home, 30, 90, every=30) == []
        looked(home, "rose bed")
        assert loud_checks(home, 100, 160, every=30) == []

    with when("the frost file breaks, the seed order has waited four hours, and LOBBY is idle"):
        home.step("set", "away_guard.idle_minutes", "600")
        clock_at(home, 160)
        ask(home, garden, "seed order")
        typed(chats, "good morning")
        write_state(home, "frost_due.json", "broken")
        clock_at(home, 160 + 4 * HOUR - 10)
        typed(chats, "how are the beds?")
        found = check(home, 160 + 4 * HOUR, busy=False)
    with then("the sweep still wakes LOBBY, and the error log names the frost check"):
        assert found["prompt"] is not None and found["prompt"].startswith(PERIODIC)
        assert not found.get("sends")
        assert "frost" in home.errors()


def test_the_rules_hand_out_each_item_once_and_bring_it_back_only_when_asked():
    """The pure rules, walked over one item of each route with a stand-in clock and no files."""
    if os.path.join(PLUGIN, "lib") not in sys.path:
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import due_work

    frost = due_work.Kind("frost", "demo_frost", "parts/demo_frost/frost.py", "message",
                          "parts/demo_frost/text/due_frost.md", 2, AGAIN_HOURS,
                          "parts/demo_frost/text/due_frost_title.md")
    hour = 3600

    def item(name, chat, since, route=None):
        found = dict(bed(name, chat, 0), since=since, text=line(name))
        return dict(found, **({"route": route} if route else {}))

    def run(state, now, items, done=(), busy=True, woke=False):
        found = {due_work.item_id("frost", entry["key"]): entry for entry in items}
        return due_work.decide([due_work.Looked(frost, found, set(done))], state, now, busy, "LOBBY-SESSION",
                               woke=woke, most_wakes=10)

    with given("the frost check finds the rose bed for GARDEN, the herb bed for the coordinator and the pond edge "
               "for GARDEN's next turn"):
        beds = [item("rose bed", GARDEN, 0), item("herb bed", COORDINATOR, 0),
                item("pond edge", GARDEN, 0, route="next_turn")]
        rose, herb, pond = (due_work.item_id("frost", entry["key"]) for entry in beds)
    with when("the check runs while the coordinator is busy"):
        first = run({}, 0, beds)
    with then("the rose bed is sent, the herb bed and the pond edge are lines, and nobody is woken"):
        assert [(send["id"], send["attempt"], send["session"]) for send in first.sends] == [(rose, 1, GARDEN)]
        assert sorted(first.lines) == sorted([("LOBBY-SESSION", line("herb bed")), (GARDEN, line("pond edge"))])
        assert first.wake is False and first.state.get("wakes", []) == []
    with and_("a message for the coordinator's own session is a line for it too, since a chat can not send to itself"):
        own = run({}, 0, [item("seed tray", "LOBBY-SESSION", 0)])
        assert own.sends == [] and own.lines == [("LOBBY-SESSION", line("seed tray"))]
    with when("the same check runs while the coordinator is idle and the day holds nine wakes"):
        idle = run({"wakes": list(range(-9, 0))}, 0, beds, busy=False)
    with then("the herb bed wakes it, and the wake is counted"):
        assert idle.wake is True and idle.state["wakes"][-1] == 0
    with and_("with ten wakes, or a sweep wake this run, it does not"):
        assert run({"wakes": list(range(-10, 0))}, 0, beds, busy=False).wake is False
        assert run({}, 0, beds, busy=False, woke=True).wake is False

    with when("the next check runs before the mod reports the rose bed"):
        lost = run(first.state, 600, beds)
    with then("the rose bed is sent again as attempt two, and nothing else moves"):
        assert [(send["id"], send["attempt"]) for send in lost.sends] == [(rose, 2)] and lost.lines == []
    with when("the mod reports attempt one, then attempt two"):
        stale_report, refusal = due_work.sent(lost.state, rose, 1, "delivered")
        saved, accepted = due_work.sent(lost.state, rose, 2, "delivered")
    with then("only the matching attempt is saved, and the next check is quiet"):
        assert refusal and stale_report == lost.state and accepted is None
        quiet_run = run(saved, 1200, beds)
        assert quiet_run.sends == [] and quiet_run.lines == [] and quiet_run.alarms == []

    with when("two hours pass and none of the beds is done"):
        late = run(quiet_run.state, 2 * hour, beds)
    with then("each gets one alarm, and the next check raises none again"):
        assert sorted(alarm["id"] for alarm in late.alarms) == sorted([rose, herb, pond])
        assert run(late.state, 2 * hour + 600, beds).alarms == []
    with when("the rose bed is done, the user presses Try again on the herb bed and Skip on the pond edge"):
        state, _ = due_work.pressed(late.state, herb, "run", 2 * hour + 600)
        state, _ = due_work.pressed(state, pond, "skip", 2 * hour + 600)
        after = run(state, 2 * hour + 900, beds, done=[rose])
    with then("the rose bed's alarm is cleared, and only the herb bed is handed out again"):
        assert rose in after.cleared
        assert after.lines == [("LOBBY-SESSION", line("herb bed"))] and after.sends == []
    with when("the rose bed stops being found, and six hours pass after the pond edge was skipped"):
        still = [entry for entry in beds if entry["key"] != "rose bed"]
        skipped_at = 2 * hour + 600
        before = run(after.state, skipped_at + AGAIN_HOURS * hour - 60, still)
        back = run(before.state, skipped_at + AGAIN_HOURS * hour, still)
    with then("the rose bed is dropped, the herb bed is late again, and the pond edge comes back only at six hours"):
        assert rose not in before.state["items"]
        assert [alarm["id"] for alarm in before.alarms] == [herb]
        assert before.lines == [] and back.lines == [(GARDEN, line("pond edge"))]
    with when("the herb bed's alarm waits a whole day unpressed"):
        a_day = run(back.state, skipped_at + AGAIN_HOURS * hour - 60 + 24 * hour, still)
    with then("it counts as Skip: its alarm is cleared and it is not handed out"):
        assert herb in a_day.cleared and a_day.state["items"][herb]["state"] == "skipped"
        assert a_day.lines == [] and a_day.sends == []

    with when("a start item for GARDEN that went late to the coordinator is handed out"):
        tray = dict(item("seed tray", GARDEN, 0, route=due_work.START), attempt=1, out_at=0, state="out",
                    late_to=due_work.COORDINATOR, values={"bed": "seed tray", "verb": "cover"})
        _, sends, lines, _, wakes, start = due_work.hand_out(tray, "seed tray", "LOBBY-SESSION", 3 * hour, False)
    with then("it is a line for the coordinator that wakes it, and starts no run"):
        assert (sends, lines, wakes, start) == ([], [("LOBBY-SESSION", line("seed tray"))], True, None)


def tarp(name):
    return TARP_TEXT.format(bed=name)


def record_of(home, key):
    """The periodic check's saved record for the item with this key."""
    return next(record for record in periodic_state(home)["items"].values() if record["key"] == key)


def test_a_record_that_follows_its_item_takes_its_route_text_and_late_time_from_its_first_time_out(home, chats):
    night = 14 * HOUR  # 22:00
    first_out = START + night * 60

    def rose(route, **own):
        return dict(bed("rose bed", GARDEN, night, route=route), **own)

    with given("GARDEN and LOBBY run, and the frost check is on with records that follow their items"):
        start_chats(home, chats)
        frost_kind(home, follows=True)
    with when("the frost check finds the rose bed for GARDEN's next turn with the tarp text, and the herb bed with "
              "the kind's own text"):
        due(home, rose("next_turn", text_file=TARP_FILE), bed("herb bed", GARDEN, night, route="next_turn"))
        first = check(home, night)
    with then("GARDEN's next prompt carries the tarp line for the rose bed and the frost line for the herb bed"):
        assert quiet(first)
        context = typed(chats, "what needs doing?", chat="GARDEN")
        assert tarp("rose bed") in context and line("herb bed") in context and line("rose bed") not in context
    looked(home, "herb bed")

    with when("the rose bed's item drops the tarp text and stays on GARDEN's next turn"):
        due(home, rose("next_turn"))
        kept = check(home, night + 10)
    with then("nothing goes out again, and the record keeps the kind's text with its first time out"):
        assert quiet(kept)
        assert line("rose bed") not in typed(chats, "anything new?", chat="GARDEN")
        record = record_of(home, "rose bed")
        assert (record["text"], record["out_at"], record["attempt"]) == (line("rose bed"), first_out, 1)

    with when("GARDEN falls quiet, so the rose bed's item becomes a message"):
        due(home, rose("message"))
        moved = check(home, night + 20)
    with then("the check sends it at once as the second attempt, and the record keeps its first time out"):
        assert [(send["session"], send["text"], send["attempt"]) for send in moved["sends"]] == [
            (GARDEN, line("rose bed"), 2)]
        assert record_of(home, "rose bed")["out_at"] == first_out

    with when("before the mod reports the message, the item goes back to GARDEN's next turn"):
        due(home, rose("next_turn"))
        back = check(home, night + 25)
    with then("it goes out again on the route it just took, as a line in GARDEN's next prompt and not as a message"):
        assert quiet(back)
        assert line("rose bed") in typed(chats, "and now?", chat="GARDEN")

    with when("the item gets a late time of one hour and a result of its own"):
        due(home, rose("next_turn", late_hours=1, result="the rose bed is still bare"))
        before = check(home, night + 50)
        assert quiet(before) and frost_alarms(home, "rose bed") == []
        check(home, night + 60)
    with then("one alarm comes an hour after the first time out, and it names the item's result"):
        [alarm] = frost_alarms(home, "rose bed")
        assert "the rose bed is still bare" in json.dumps(alarm)
        assert home.errors() == ""


def says_again(home, *names):
    """The frost check says the ask for each bed comes again, from this real moment."""
    write_state(home, "frost_again.json", {name: time.time() for name in names})


def garden_lines(home, name):
    """The frost lines for a bed that wait for GARDEN's next prompt."""
    path = os.path.join(home.state, "chat_notices", GARDEN + ".jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return [text for text in (json.loads(row)["text"] for row in handle if row.strip()) if text == line(name)]


def test_an_ask_in_the_next_turn_goes_out_again_once_for_each_time_its_kind_says_so_and_keeps_its_first_time_out(
        home, chats):
    with given("GARDEN and LOBBY run, and the frost check is on with records that follow their items"):
        start_chats(home, chats)
        frost_kind(home, follows=True)
    with when("the frost check finds the rose bed for GARDEN's next turn"):
        due(home, bed("rose bed", GARDEN, 0, route="next_turn"))
        check(home, 0)
    with then("one rose line waits for GARDEN, and the record keeps the real time it was handed out"):
        assert len(garden_lines(home, "rose bed")) == 1
        record = record_of(home, "rose bed")
        assert record["out_at"] == START and record["handed_at"] > time.time() - 60, record

    with when("the kind says the ask comes back, and the check runs three times"):
        says_again(home, "rose bed")
        for minute in (5, 10, 15):
            check(home, minute)
    with then("one more rose line waits, not one for each check, and the record keeps its first time out"):
        assert len(garden_lines(home, "rose bed")) == 2
        record = record_of(home, "rose bed")
        assert (record["attempt"], record["out_at"]) == (2, START), record

    with when("the kind says so a second time"):
        says_again(home, "rose bed")
        check(home, 20)
    with then("a third line waits, still from the first time out"):
        assert len(garden_lines(home, "rose bed")) == 3
        assert record_of(home, "rose bed")["out_at"] == START

    with when("two hours pass from the first ask"):
        before = check(home, 115)
        assert frost_alarms(home, "rose bed") == [], before
        check(home, 120)
    with then("one alarm comes two hours after the first ask, not two hours after the last copy"):
        assert len(frost_alarms(home, "rose bed")) == 1

    with when("the bed is done while the kind still says the ask comes again"):
        looked(home, "rose bed")
        says_again(home, "rose bed")
        check(home, 125)
    with then("no line goes out, and the record is done: done comes first"):
        assert len(garden_lines(home, "rose bed")) == 3
        assert record_of(home, "rose bed")["state"] == "done"

    with when("a bed that goes out as a message is sent, and the kind says it comes again"):
        due(home, bed("herb bed", GARDEN, 130))
        [send] = check(home, 130)["sends"]
        sent(home, send)
        says_again(home, "herb bed")
        again = check(home, 135)
    with then("it is not sent a second time, since only an ask in the next turn comes again"):
        assert not again.get("sends"), again
        assert home.errors() == ""


def test_a_following_record_ends_first_when_done_comes_back_at_once_and_a_start_item_goes_out_while_it_does_not_wait(
        home, chats):
    night = 14 * HOUR  # 22:00
    pond = bed("pond edge", GARDEN, night, route="next_turn")
    tray = {"key": "seed tray", "chat": GARDEN, "since": START + night * 60, "route": "start",
            "values": {"bed": "seed tray", "verb": "cover", "wait": True}}

    with given("GARDEN and LOBBY run, and the frost check is on with records that follow their items"):
        start_chats(home, chats)
        frost_kind(home, follows=True)
    with when("the frost check finds the pond edge for GARDEN's next turn, and the seed tray to cover once it stops "
              "waiting"):
        due(home, pond, tray)
        check(home, night)
        assert line("pond edge") in typed(chats, "what needs doing?", chat="GARDEN")
    with and_("the pond edge is covered at the same check that its item becomes a message"):
        looked(home, "pond edge")
        due(home, dict(pond, route="message"), tray)
        done_check = check(home, night + 10)
    with then("it ends as done, and nothing is sent"):
        assert quiet(done_check)
        assert record_of(home, "pond edge")["state"] == "done"

    with when("the pond edge needs covering again while the check still finds it"):
        looked(home)
        back = check(home, night + 20)
    with then("it goes out at once, not after six hours"):
        assert [(send["session"], send["text"]) for send in back["sends"]] == [(GARDEN, line("pond edge"))]

    with when("the seed tray still waits at the next check, and its bed's name changes"):
        waiting = dict(tray, values=dict(tray["values"], bed="seed tray by the door"))
        due(home, dict(pond, route="message"), waiting)
        check(home, night + 30)
    with then("it is not handed out again, and its record takes the new text and values"):
        record = record_of(home, "seed tray")
        assert record["attempt"] == 1 and record["text"] == line("seed tray by the door")
        assert record["values"]["bed"] == "seed tray by the door"
    with when("the seed tray stops waiting, and the check runs twice"):
        due(home, dict(pond, route="message"), dict(waiting, values={"bed": "seed tray by the door", "verb": "cover"}))
        check(home, night + 40)
        after_one = record_of(home, "seed tray")
        check(home, night + 50)
    with then("it goes out at each check, from its first time out"):
        assert (after_one["attempt"], record_of(home, "seed tray")["attempt"]) == (2, 3)
        assert record_of(home, "seed tray")["out_at"] == START + night * 60
        assert home.errors() == ""

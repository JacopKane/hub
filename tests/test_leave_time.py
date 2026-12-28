"""The date watch's leave times: for each event with a place, the watch adds a "Leave now" event of its own with two
reminders that ring on the phone, and hub tells the leave time once, keeps the start point private and raises an
alarm when the phone will not ring.

LOBBY is the coordinator chat and PORCH the small chat that runs the watch. The schedule, mail, the state, the alarm
store and the switches are real. Only the hook input, the test clock and the Mac notification (the osascript fake)
are stand-ins, and the calendar is what PORCH's record says it did.
"""
import datetime
import json
import os
import platform
import stat
import zoneinfo

from steps import and_, given, then, when
from test_date_watch import (GARDEN_CHAT, a_date_watch, a_dated_record, format_for, newest_note, state_text,
                             texts_read)
from test_release_watch import notifications
from test_reply_watch import done, record, started, sweep, sweep_folder, user_notes
from test_schedule import ZONE, alarm_of, as_chat, at, chats, job, stamp, take, utc

assert chats  # the fixture, used by name

BERLIN = zoneinfo.ZoneInfo(ZONE)
STOP = "the stop by the park"
PLANNER = "Seed Planner"
SWAP = "Seed swap"
ASK_START = "Ask the owner once which stop to use"
ASK_SOUND = "Ask the owner once whether the phone rang at"
NOT_PROVEN = "Leave reminders are not proven to ring on your phone yet."
MADE_YES = "Yes, the watch added this event from this thread."
MADE_NO = "No, the watch did not add this event from this thread."
PUSH_EVERY_TRIP = "push line at once for every trip with a leave time, even when its \"Leave now\" event was made"


# the clock

def run_epoch(home):
    return utc(home.env["HUB_TEST_NOW"])


def local(epoch):
    """(day, HH:MM) of this moment in Berlin, as the record gives them."""
    moment = datetime.datetime.fromtimestamp(epoch, BERLIN)
    return moment.strftime("%Y-%m-%d"), moment.strftime("%H:%M")


def hour_after(home, hours):
    """The whole hour that starts some hours after the run."""
    return (run_epoch(home) + hours * 3600) // 3600 * 3600


SLOW_LISTING = "the chat listing (claude agents --json) failed, it took longer than"


def slow_listings(home):
    """How often hub's doctor log says the chat listing took longer than its 1.5 s limit."""
    path = os.path.join(home.state, "doctor.log")
    if not os.path.exists(path):
        return 0
    with open(path) as handle:
        return handle.read().count(SLOW_LISTING)


def its_run(home, hub, chat, event_id):
    """The watch's next run, started but not ended, as test_schedule's its_run starts it. On a busy machine the fake
    chat listing can take longer than hub's 1.5 s limit. Then hub hands out nothing and the run waits for the next
    take, as it would for the owner, so the scenario takes again, at most twice. A take that hands out nothing for any
    other reason still fails."""
    at(home, stamp(job(home, event_id)["next_at"] + 20))
    for _ in range(3):
        slow = slow_listings(home)
        sends = take(home, hub.session)["sends"]
        if sends or slow_listings(home) == slow:
            break
    [send] = sends
    assert send["fire"].startswith(event_id), send
    home.step_from_mod("schedule", "sent", send["fire"], "1", "delivered")
    assert as_chat(home, chat, "schedule", "start", send["fire"]).returncode == 0
    return send


# the records

def a_trip(event_id, title, starts, minutes, **extra):
    """One trip as the record gives it: an estimated way from the start point and a "Leave now" event read back."""
    day, time = local(starts)
    trip = {"event_id": event_id, "title": title, "date": day, "time": time, "place": "the seed shop",
            "place_from": "event", "start": "stop", "minutes": minutes, "estimate": True,
            "leave_at": local(starts - (minutes + 10) * 60)[1], "route": "leave_event",
            "leave_event_id": f"leave-{event_id}", "reminders_read_back": [10, 0], "push": "none"}
    trip.update(extra)
    return {name: value for name, value in trip.items() if value is not None}


def with_leaves(fire, leaves, dates=()):
    return dict(a_dated_record(fire, [texts_read(1, "2026-12-07T20:40")], dates), leaves=list(leaves))


# the steps

def prompt(chats):
    return chats.send("LOBBY", "UserPromptSubmit", prompt="anything new?").context


def coordinator_runs(home, lobby, *args):
    ran = sweep(home, lobby, *args)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def made_leave(home, chat, leave_event_id, trip):
    asked = sweep(home, chat, "made", stdin=json.dumps({"event_id": leave_event_id, "trip": trip}))
    assert asked.returncode == 0, asked.stderr
    return asked.stdout


def leave_file(home):
    return os.path.join(sweep_folder(home), "leave.json")


def everything_hub_shows(home, lobby):
    """Each note, mail, alarm and status line that hub keeps, as one text."""
    return json.dumps([user_notes(home), alarm_of(home, "no_sound"), sweep(home, lobby, "status").stdout,
                       state_text(home)])


LOCK_PROBE = """#!/usr/bin/env python3
import fcntl, os, sys
if "display notification" in " ".join(sys.argv[1:]):
    with open(os.environ["HUB_LOCK_PROBE"], "a") as probe, open(os.environ["HUB_LOCK_FILE"], "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            probe.write("free\\n")
        except BlockingIOError:
            probe.write("held\\n")
recorded = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recorded", "osascript")
os.execv(recorded, [recorded] + sys.argv[1:])
"""


def the_mac_notification_checks_the_state_lock(home):
    """The osascript fake, wrapped so each notification writes whether hub's state lock was free while it showed.
    Gives the file it writes to."""
    tools = os.path.join(home.root, "replay-bin")
    os.makedirs(os.path.join(tools, "recorded"))
    os.rename(os.path.join(tools, "osascript"), os.path.join(tools, "recorded", "osascript"))
    with open(os.path.join(tools, "osascript"), "w") as handle:
        handle.write(LOCK_PROBE)
    os.chmod(os.path.join(tools, "osascript"), 0o755)
    probe = os.path.join(home.root, "fake-tools", "lock-probe.txt")
    home.env.update(HUB_LOCK_PROBE=probe, HUB_LOCK_FILE=os.path.join(sweep_folder(home), "state.lock"))
    return probe


def probed(probe):
    if not os.path.exists(probe):
        return []
    with open(probe) as handle:
        return handle.read().split()


def a_watch_with_its_start_point(home, chats):
    lobby, porch, _ = started(home, chats)
    watch = a_date_watch(home, lobby)
    coordinator_runs(home, lobby, "start-point", STOP)
    return lobby, porch, watch


# scenario 1

def test_the_owner_leaves_on_time_for_the_seed_planner_and_a_change_moves_the_leave_time_once(home, chats):
    with given("a date watch for PORCH that the owner Added, and no start point yet"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
    with then("LOBBY asks the owner once for a start point, and never for a home address"):
        asks = [prompt(chats), prompt(chats)]
        assert ASK_START in asks[0] and "never ask for a home address" in asks[0], asks[0]
        assert ASK_START not in asks[1], asks[1]
    with when("the owner names the stop and LOBBY keeps it"):
        kept = coordinator_runs(home, lobby, "start-point", STOP)
    with then("hub says it kept it, and leave.json is the owner's own file"):
        assert "hub kept the start point for leave times" in kept, kept
        assert stat.S_IMODE(os.stat(leave_file(home)).st_mode) == 0o600
        assert ASK_START not in prompt(chats)

    with when("PORCH's run asks for the format"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
    with then("it gets the leave rules, the record's leaves, the reminders at 10 and 0 minutes and the stop"):
        for words in ("Leave rules.", "For leave times, a record may also hold `leaves`.",
                      "popup reminders at 10 and 0 minutes before its start", f"The start point is {STOP}."):
            assert words in rules, (words, rules)
        assert PUSH_EVERY_TRIP not in rules, rules

    with when("PORCH records the Seed Planner with an estimated 35 minutes and its Leave now event read back"):
        starts = hour_after(home, 5)
        trip = a_trip("evt-planner", PLANNER, starts, 35)
        leave_at = local(starts - 45 * 60)[1]
        sent = record(home, porch, with_leaves(run["fire"], [trip]))
    with then("one note tells the leave time, says it is an estimate and that the reminders are not proven yet"):
        assert sent.returncode == 0, sent.stderr
        [note] = user_notes(home)
        assert "1 leave time in your calendar" in json.dumps(note), note
        day, time = local(starts)
        for words in (f'Leave by {leave_at} for "{PLANNER}" at {day} {time}. The way takes about 35 minutes from your '
                      "start point. This is an estimate.", NOT_PROVEN):
            assert words in note["body"], (words, note["body"])
    with and_("no alarm rings, since the Leave now event rings on the phone"):
        assert alarm_of(home, "no_sound") == []
    with and_("hub said yes for its own Leave now event of this trip only"):
        assert made_leave(home, porch, "leave-evt-planner", "evt-planner").startswith(MADE_YES)
        assert made_leave(home, porch, "leave-evt-planner", "evt-other").startswith(MADE_NO)
        assert made_leave(home, porch, "evt-planner", "evt-planner").startswith(MADE_NO)
        done(home, porch, run["fire"])

    with when("the next run records the same trip again"):
        run = its_run(home, lobby, porch, watch)
        assert record(home, porch, with_leaves(run["fire"], [trip])).returncode == 0
    with then("nothing new is told"):
        assert len(user_notes(home)) == 1
        done(home, porch, run["fire"])

    with when("a later run reads that the bus now takes 45 minutes, and PORCH moves the Leave now event"):
        run = its_run(home, lobby, porch, watch)
        later = a_trip("evt-planner", PLANNER, starts, 45)
        assert record(home, porch, with_leaves(run["fire"], [later])).returncode == 0
    with then("one more note tells the new leave time and the old one"):
        assert len(user_notes(home)) == 2
        note = newest_note(home)
        assert "1 leave time changed" in json.dumps(note), note
        assert f'Now leave by {local(starts - 55 * 60)[1]} for "{PLANNER}", not {leave_at}, because the way or the ' \
               "time changed." in note["body"], note["body"]
        done(home, porch, run["fire"])
    with and_("the stop is in no note, mail, alarm, status or state, and the state holds no title"):
        assert STOP not in everything_hub_shows(home, lobby)
        for words in (PLANNER, "evt-planner"):
            assert words not in state_text(home), words
        assert home.errors() == ""


# scenario 2

def test_a_place_from_a_chat_things_to_bring_a_trip_too_far_a_cancelled_plan_and_a_leave_time_from_dates(
        home, chats):
    with given("a date watch for PORCH with its start point, and its first run"):
        lobby, porch, watch = a_watch_with_its_start_point(home, chats)
        run = its_run(home, lobby, porch, watch)
        starts = hour_after(home, 6)

    with when("PORCH records the Seed Planner, whose place comes from sam's message in GARDEN, with seed trays to "
              "bring and Seed swap ending 15 minutes before it, a trip whose start is missing, a trip with a leave "
              "time from DATES, and a Leave for event as if it were a trip"):
        planner = a_trip("evt-planner", PLANNER, starts, 35, start="before", place_from="chat", who="sam",
                         label=GARDEN_CHAT["label"], bring="seed trays",
                         clash={"with": SWAP, "kind": "too_far", "gap": 15})
        no_start = a_trip("evt-picnic", "Picnic", starts + 3600, 20, start="missing", leave_at=None, route="none",
                          leave_event_id=None, reminders_read_back=None)
        elsewhere = a_trip("evt-lunch", "Lunch", starts + 7200, 20, route="set_elsewhere", leave_event_id=None,
                           reminders_read_back=None)
        leave_event = a_trip("evt-dates", "Leave for the shop", starts, 20)
        sent = record(home, porch, with_leaves(run["fire"], [planner, no_start, elsewhere, leave_event]))
    with then("one note names the thread the place came from, what to bring and the trip that does not fit"):
        assert sent.returncode == 0, sent.stderr
        body = newest_note(home)["body"]
        day, time = local(starts)
        for words in ("from the event before it. This is an estimate.",
                      f'The place of "{PLANNER}", the seed shop, comes from "sam" in GARDEN, not from the calendar.',
                      f'For "{PLANNER}", bring or prepare: seed trays.',
                      f'"{PLANNER}" at {day} {time} starts 15 minutes after "{SWAP}" ends, and the way takes about '
                      "35 minutes.",
                      '"Picnic" at', "has no leave time, because no start point is set.",
                      'The leave time for "Lunch" is already in your calendar, so the watch added no "Leave now" '
                      "event."):
            assert words in body, (words, body)
    with and_("a Leave for event is never a trip of its own, and only the trip with a Leave now event is hub's"):
        assert "Leave for the shop" not in body, body
        assert made_leave(home, porch, "leave-evt-dates", "evt-dates").startswith(MADE_NO)
        assert made_leave(home, porch, "leave-evt-lunch", "evt-lunch").startswith(MADE_NO)
        assert made_leave(home, porch, "leave-evt-planner", "evt-planner").startswith(MADE_YES)
        done(home, porch, run["fire"])

    with when("the plan is cancelled, and PORCH deletes the Leave now event and reads back that it is gone"):
        run = its_run(home, lobby, porch, watch)
        gone = dict(planner, gone=True)
        assert record(home, porch, with_leaves(run["fire"], [gone])).returncode == 0
    with then("the note says the Leave now event was deleted, and it is no longer hub's"):
        assert f'"{PLANNER}" was cancelled or is gone, so its "Leave now" event was deleted.' in \
               newest_note(home)["body"]
        assert made_leave(home, porch, "leave-evt-planner", "evt-planner").startswith(MADE_NO)
        done(home, porch, run["fire"])

    with when("a record has no leaves, and one names a leave field hub does not know"):
        run = its_run(home, lobby, porch, watch)
        notes = len(user_notes(home))
        plain = record(home, porch, a_dated_record(run["fire"], [texts_read(1, "2026-12-07T20:40")]))
        done(home, porch, run["fire"])
        run = its_run(home, lobby, porch, watch)
        odd = record(home, porch, with_leaves(run["fire"], [dict(planner, address="12 Example Road")]))
    with then("the plain record is kept as before, and the odd one is refused with one line"):
        assert plain.returncode == 0, plain.stderr
        assert len(user_notes(home)) == notes
        assert odd.returncode == 1 and "address" in odd.stderr, odd.stderr
        done(home, porch, run["fire"])
        assert home.errors() == ""


# scenario 3

def test_the_owner_turns_leave_times_off_from_the_coordinator_chat_and_on_again(home, chats):
    with given("a date watch for PORCH that the owner Added, and leave times turned off from LOBBY"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        home.step("set", "sweep.leave_times", "off")
    with when("LOBBY gets a prompt, and PORCH's run asks for the format and records a trip"):
        asked = prompt(chats)
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        trip = a_trip("evt-planner", PLANNER, hour_after(home, 5), 35)
        sent = record(home, porch, with_leaves(run["fire"], [trip]))
    with then("there is no ask and no leave rule, the watch's first note tells no leave time, and the trip is not "
              "kept"):
        assert ASK_START not in asked
        assert "Leave rules." not in rules
        assert sent.returncode == 0, sent.stderr
        assert "leave" not in json.dumps(user_notes(home)).lower(), user_notes(home)
        assert made_leave(home, porch, "leave-evt-planner", "evt-planner").startswith(MADE_NO)
        done(home, porch, run["fire"])

    with when("the owner turns leave times on again"):
        home.step("set", "sweep.leave_times", "on")
        asked = prompt(chats)
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        sent = record(home, porch, with_leaves(run["fire"], [trip]))
    with then("LOBBY asks for the start point, the rules are back and the trip is told"):
        assert ASK_START in asked
        assert "Leave rules." in rules and "No start point is set yet." in rules
        assert sent.returncode == 0, sent.stderr
        assert "1 leave time in your calendar" in json.dumps(newest_note(home))
        done(home, porch, run["fire"])
        assert home.errors() == ""


# scenario 4

def test_the_phone_rings_by_one_route_or_the_owner_hears_at_once_why_not(home, chats):
    with given("a date watch for PORCH with its start point, and its first run"):
        lobby, porch, watch = a_watch_with_its_start_point(home, chats)
        probe = the_mac_notification_checks_the_state_lock(home)
        run = its_run(home, lobby, porch, watch)
        planner_starts = hour_after(home, 2)  # its leave minute passes before the next run
        swap_starts = hour_after(home, 4)  # its leave minute passes between the next run and the one after

    with when("PORCH records the Seed Planner read back, and Seed swap whose Leave now event could not be set, so "
              "it sent the push"):
        planner = a_trip("evt-planner", PLANNER, planner_starts, 35)
        swap = a_trip("evt-swap", SWAP, swap_starts, 20, route="none", leave_event_id=None,
                      reminders_read_back=None, push="not_sent")
        sent = record(home, porch, with_leaves(run["fire"], [planner, swap]))
        swap_leave = swap_starts - 30 * 60
    with then("only Seed swap raises the alarm, which ends at its leave time"):
        assert sent.returncode == 0, sent.stderr
        [alarm] = alarm_of(home, "no_sound")
        assert alarm["text"] == f'Your phone will not ring to leave for "{SWAP}" at {local(swap_leave)[1]}. Set an ' \
                                "alarm yourself.", alarm
        assert utc(alarm["ends_at"]) == swap_leave, alarm
    with and_("the note says why, and hub showed one Mac notification with a sound, after it let go of its state "
              "lock, so a slow notification never holds up another step"):
        body = newest_note(home)["body"]
        assert f'Your phone will not ring to leave for "{SWAP}" at {local(swap_leave)[1]}, because its "Leave now" ' \
               "event could not be set. Set an alarm yourself." in body, body
        shown = notifications(home)
        assert len(shown) == (1 if platform.system() == "Darwin" else 0), shown
        assert probed(probe) == ["free"] * len(shown), probed(probe)
        done(home, porch, run["fire"])

    with when("a later record leaves both trips out"):
        run = its_run(home, lobby, porch, watch)
        assert record(home, porch, with_leaves(run["fire"], [])).returncode == 0
    with then("the alarm stays, and no second Mac notification is shown"):
        assert len(alarm_of(home, "no_sound")) == 1
        assert len(notifications(home)) == (1 if platform.system() == "Darwin" else 0)
        done(home, porch, run["fire"])

    with when("the Seed Planner's leave minute has passed and LOBBY gets two prompts"):
        planner_leave = planner_starts - 45 * 60
        assert run_epoch(home) > planner_leave
        asks = [prompt(chats), prompt(chats)]
    with then("LOBBY asks once whether the phone rang at both minutes"):
        times = f"{local(planner_leave - 600)[1]} and {local(planner_leave)[1]}"
        assert f"{ASK_SOUND} {times}" in asks[0] and "sweep sound leave_event no" in asks[0], asks[0]
        assert ASK_SOUND not in asks[1], asks[1]

    with when("the owner says it did not ring, and the next run asks for the format"):
        coordinator_runs(home, lobby, "sound", "leave_event", "no")
        run = its_run(home, lobby, porch, watch)
    with then("the leave rules now tell PORCH to push every trip, since no reminder is known to ring"):
        assert PUSH_EVERY_TRIP in format_for(home, porch)
    with when("PORCH records a new trip read back"):
        walk_starts = hour_after(home, 5)
        walk = a_trip("evt-walk", "Garden walk", walk_starts, 20)
        assert record(home, porch, with_leaves(run["fire"], [walk])).returncode == 0
    with then("that trip counts as one with no route: the note says why and it raises its own alarm"):
        body = newest_note(home)["body"]
        assert 'because you said leave reminders did not ring' in body, body
        assert NOT_PROVEN not in body, body
        assert [alarm for alarm in alarm_of(home, "no_sound") if '"Garden walk"' in alarm["text"]]
    with and_("Seed swap's leave time has passed, so its alarm is gone"):
        assert run_epoch(home) > swap_leave
        assert not [alarm for alarm in alarm_of(home, "no_sound") if SWAP in alarm["text"]]
        done(home, porch, run["fire"])
        assert home.errors() == ""


# scenario 5

def test_a_later_run_that_sees_the_watchs_own_leave_now_event_keeps_it_the_watchs_to_move_or_delete(home, chats):
    with given("a date watch for PORCH with its start point, whose first run made a Leave now event for the Seed "
               "Planner and one for Seed swap"):
        lobby, porch, watch = a_watch_with_its_start_point(home, chats)
        run = its_run(home, lobby, porch, watch)
        planner_starts, swap_starts = hour_after(home, 6), hour_after(home, 7)
        planner = a_trip("evt-planner", PLANNER, planner_starts, 35)
        swap = a_trip("evt-swap", SWAP, swap_starts, 20)
        assert record(home, porch, with_leaves(run["fire"], [planner, swap])).returncode == 0
        notes = len(user_notes(home))
        done(home, porch, run["fire"])

    with when("the next run finds each trip's leave time already in the calendar, since it sees the watch's own Leave "
              "now events, and records both trips as set elsewhere"):
        run = its_run(home, lobby, porch, watch)
        seen = [{name: value for name, value in trip.items() if name not in ("leave_event_id", "reminders_read_back")}
                for trip in (planner, swap)]
        sent = record(home, porch, with_leaves(run["fire"], [dict(trip, route="set_elsewhere") for trip in seen]))
    with then("no note says the watch added no Leave now event, and both events are still the watch's own"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == notes, newest_note(home)
        assert made_leave(home, porch, "leave-evt-planner", "evt-planner").startswith(MADE_YES)
        assert made_leave(home, porch, "leave-evt-swap", "evt-swap").startswith(MADE_YES)
        done(home, porch, run["fire"])

    with when("a later run reads that the Seed Planner starts 30 minutes later and Seed swap is cancelled, so PORCH "
              "moves the one Leave now event and deletes the other, each after hub said yes"):
        run = its_run(home, lobby, porch, watch)
        assert made_leave(home, porch, "leave-evt-planner", "evt-planner").startswith(MADE_YES)
        assert made_leave(home, porch, "leave-evt-swap", "evt-swap").startswith(MADE_YES)
        delayed = a_trip("evt-planner", PLANNER, planner_starts + 1800, 35)
        sent = record(home, porch, with_leaves(run["fire"], [delayed, dict(swap, gone=True)]))
    with then("one note tells the new leave time with the old one, and that Seed swap's Leave now event was deleted"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == notes + 1
        body = newest_note(home)["body"]
        for words in (f'Now leave by {local(planner_starts - 15 * 60)[1]} for "{PLANNER}", not '
                      f"{local(planner_starts - 45 * 60)[1]}, because the way or the time changed.",
                      f'"{SWAP}" was cancelled or is gone, so its "Leave now" event was deleted.'):
            assert words in body, (words, body)
        assert "added no" not in body, body
    with and_("the moved event stays the watch's own, the deleted one is not, and no alarm rings"):
        assert made_leave(home, porch, "leave-evt-planner", "evt-planner").startswith(MADE_YES)
        assert made_leave(home, porch, "leave-evt-swap", "evt-swap").startswith(MADE_NO)
        assert alarm_of(home, "no_sound") == []
        done(home, porch, run["fire"])
        assert home.errors() == ""


# scenario 6

def test_the_owner_asks_to_ring_15_minutes_before_leaving_and_the_rules_and_the_ask_use_those_minutes(home, chats):
    with given("a date watch for PORCH with its start point"):
        lobby, porch, watch = a_watch_with_its_start_point(home, chats)
    with when("the owner says to ring 15 minutes before leaving, and LOBBY runs sweep leave-reminders 15 0"):
        kept = coordinator_runs(home, lobby, "leave-reminders", "15", "0")
    with then("hub gives the reminder line with the new minutes and keeps them in the owner's own leave.json"):
        assert "popup reminders at 15 and 0 minutes before its start" in kept, kept
        with open(leave_file(home)) as handle:
            assert json.load(handle)["reminders"] == [15, 0]
        assert stat.S_IMODE(os.stat(leave_file(home)).st_mode) == 0o600
    with and_("a minute below 0 is refused, and the kept minutes stay"):
        refused = sweep(home, lobby, "leave-reminders", "-5")
        assert refused.returncode == 2 and "the minutes must be 0 or more" in refused.stderr, refused.stderr
        with open(leave_file(home)) as handle:
            assert json.load(handle)["reminders"] == [15, 0]

    with when("PORCH's run asks for the format"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
    with then("the leave rules ring at 15 and 0 minutes, not at the default 10"):
        assert "popup reminders at 15 and 0 minutes before its start" in rules, rules
        assert "popup reminders at 10 and 0 minutes" not in rules, rules

    with when("PORCH records the Seed Planner with its Leave now event read back at 15 and 0, and the leave minute "
              "passes before the next run"):
        planner_starts = hour_after(home, 2)
        planner = a_trip("evt-planner", PLANNER, planner_starts, 35, reminders_read_back=[15, 0])
        assert record(home, porch, with_leaves(run["fire"], [planner])).returncode == 0
        done(home, porch, run["fire"])
        run = its_run(home, lobby, porch, watch)
        planner_leave = planner_starts - 45 * 60
        assert run_epoch(home) > planner_leave
        asked = prompt(chats)
    with then("LOBBY asks whether the phone rang 15 minutes before the leave minute and at it"):
        assert f"{ASK_SOUND} {local(planner_leave - 900)[1]} and {local(planner_leave)[1]}" in asked, asked
        done(home, porch, run["fire"])
        assert home.errors() == ""

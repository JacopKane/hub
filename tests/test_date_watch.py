"""The sweep part's date watch: a schedule job in a small auto mode chat reads the owner's messages in Chrome, adds
the dates the owner agreed to to the calendar, and gives hub one record per run.

LOBBY is the coordinator chat, PORCH the small chat that runs the watch and GARDEN a topic chat. alex, sam and the
garden club write the messages. The schedule, mail, the band, the alarm store, the dispatcher and the files are real.
Only the hook input, the chat listing and the test clock are stand-ins, and Chrome and the calendar are what PORCH's
record says it saw and did.
"""
import fcntl
import importlib
import json
import os

from steps import and_, given, then, when
from test_mail import screen_in
from test_reply_watch import (NOT_INSTRUCTIONS, TOPICS, done, not_read, read, record, replies, row, started,
                              sweep, sweep_folder, user_notes)
from test_schedule import alarms, at, chats, its_run, notices, paced, stamp, take, tool_call, utc
from test_sweep_texts import CARRIED_RULES

assert chats  # the fixture, used by name

TEXTS = {"place": "texts", "folder": "inbox", "label": "Text messages"}
PROFILE = "Garden"
PROPOSE_LINE = "No watch reads the owner's messages for dates yet."
BROWSER_LEAD = "This job runs in auto mode, in a small chat of its own."
NO_BROWSER = "Never read a website through a browser"
PARTY = "Birthday at the shed"
PARTY_DAY = "2026-12-12"  # the Saturday after the Monday evening the scenarios start on
OTHER_PORCH = "00000000-0000-4000-8000-0000000000c9"  # a second chat that is also named PORCH
PERMISSION_PROMPT = {"message": "Claude needs your permission to use Bash", "notification_type": "permission_prompt"}


# the records

def texts_read(seen, marker):
    """Text messages, read and proven, with seen messages and the newest one's time as the folder's marker."""
    return dict(read(TEXTS, seen, empty=False), marker=marker)


def a_date(who, title, date, state, time=None, ref=None, **extra):
    found = {"place": TEXTS["place"], "folder": TEXTS["folder"], "who": who, "title": title, "date": date,
             "state": state}
    found.update({name: value for name, value in (("time", time), ("ref", ref)) if value})
    found.update(extra)
    return found


def added(who, title, date, event_id, **extra):
    return a_date(who, title, date, "added", event_id=event_id, read_back=True, **extra)


def not_added(who, title, date, reason, **extra):
    return a_date(who, title, date, "not_added", reason=reason, **extra)


def a_dated_record(fire, folders, dates=(), rows=()):
    return {"format": 1, "fire": fire, "folders": list(folders), "rows": list(rows), "dates": list(dates)}


# the steps

def replies_state():
    replies()  # puts hub's lib on the path
    return importlib.import_module("hub.replies_state")


def start_text(chats):
    started_again = chats.send("LOBBY", "SessionStart", source="startup")
    assert started_again.process.returncode == 0
    return started_again.context


def browser_job(home, lobby, profile=PROFILE):
    """What `sweep job --browser` prints: how to propose the date watch, and its work."""
    printed = sweep(home, lobby, "job", "--browser", "--profile", profile)
    assert printed.returncode == 0, printed.stderr
    how, work = printed.stdout.strip().split("\n\n", 1)
    return how, work


def proposed(home, work):
    """The coordinator proposes the date watch for PORCH, and the owner has not picked yet."""
    added_job = tool_call(home, "schedule", "add", "--title", "Date watch", "--target", "PORCH", "--work", work,
                          "--every", "2h", "--min", "30m", "--max", "24h")
    return added_job.stdout.split("The job ", 1)[1].split(" ", 1)[0]


def a_date_watch(home, lobby):
    """The coordinator asks sweep job for the date watch, proposes it for PORCH, and the owner Adds it."""
    _, work = browser_job(home, lobby)
    event, _ = paced(home, lobby, "Date watch", "PORCH", work, "--every", "2h", "--min", "30m", "--max", "24h")
    return event


def format_for(home, porch):
    printed = sweep(home, porch, "format")
    assert printed.returncode == 0, printed.stderr
    return printed.stdout


def newest_note(home):
    return max(user_notes(home), key=lambda note: note["time"])


def state_text(home):
    with open(os.path.join(sweep_folder(home), "state.json")) as handle:
        return handle.read()


def watch_alarms(home):
    """The texts of the date watch's alarms. Each of its four alarm texts starts with "The watch"."""
    return [alarm["text"] for alarm in alarms(home) if alarm["text"].startswith("The watch ")]


def missing_rules(printed, *names):
    """The rules of these texts that `sweep format` did not print."""
    return [(name, rule) for name in names for rule in CARRIED_RULES[name] if rule not in printed]


def with_words(texts, words):
    return [text for text in texts if words in text]


def older_hub_reads(state):
    """The check that hub 0.20.236 and older run on the state file, copied as it shipped. A state it refuses is moved
    aside as damaged, so an older hub that still runs, such as a chat not yet restarted, would tell replies again."""
    blank = {"version": 1, "salt": "", "jobs": {}, "known": {}, "recorded": {}, "no_record_told": {}, "notes": []}
    return isinstance(state, dict) and state.get("version") == 1 and set(state) == set(blank) and all(
        isinstance(state[name], type(blank[name])) for name in blank)


def seed_version_one_state(home, known_row):
    """The state a version 1 sweep left: one reply it already told, no job and nothing pending."""
    salt = "0123456789abcdef" * 2
    key = replies().row_key(salt, known_row)
    state = {"version": 1, "salt": salt, "jobs": {}, "known": {key: {"date": known_row["date"]}}, "recorded": {},
             "no_record_told": {}, "notes": []}
    folder = sweep_folder(home)
    os.makedirs(folder, mode=0o700)
    path = os.path.join(folder, "state.json")
    with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w") as handle:
        json.dump(state, handle)
    return key


# scenario 1: alex's invitation reaches the calendar once

def test_an_invitation_reaches_the_calendar_once_after_a_version_one_state_and_a_repeat_or_a_there_is_never_told(
        home, chats):
    with given("LOBBY, PORCH and GARDEN run, and a version 1 sweep state already told sam's reply about the garden "
               "sensor job"):
        lobby, porch, garden = started(home, chats)
        known = row(TEXTS, "sam", "garden sensor job", ref="<m1@example.com>", time="08:40")
        known_key = seed_version_one_state(home, known)
    with then("LOBBY's start text proposes a date watch"):
        assert PROPOSE_LINE in start_text(chats)

    with when("LOBBY asks sweep job for the browser watch and proposes it for PORCH, and the owner has not picked"):
        _, work = browser_job(home, lobby)
        watch = proposed(home, work)
    with then("LOBBY stays quiet while it waits: no propose line at its next start or prompt"):
        assert PROPOSE_LINE not in start_text(chats)
        assert PROPOSE_LINE not in chats.send("LOBBY", "UserPromptSubmit", prompt="anything new?").context
    with when("the owner Adds it and PORCH starts its first run"):
        assert take(home, lobby.session)["dialog"]["id"] == watch
        home.step_from_mod("schedule", "pick", watch, "Add")
        run = its_run(home, lobby, porch, watch, result=None)
    with then("sweep format gives PORCH the browser and date rules, and says no folder has a marker yet"):
        rules = format_for(home, porch)
        for words in ("For this watch, a record also holds these fields.", "Browser rules.", "Date rules.",
                      "No folder has a marker yet"):
            assert words in rules, (words, rules)

    with when("PORCH records alex's invitation, added with its event id and read back, next to sam's reply the "
              "version 1 state already told"):
        party = added("alex", PARTY, PARTY_DAY, "evt-shed-1", time="15:00", ref="<t1@example.com>")
        first = texts_read(2, "2026-12-07T20:40")
        sent = record(home, porch, a_dated_record(run["fire"], [first], [party], [known]))
    with then("there is one note that names the party, and not sam's old reply"):
        assert sent.returncode == 0, sent.stderr
        [note] = user_notes(home)
        assert "1 date added to your calendar" in json.dumps(note), note
        for words in (f'"{PARTY}"', PARTY_DAY, '"alex"', "Text messages", NOT_INSTRUCTIONS):
            assert words in note["body"], (words, note["body"])
        assert "garden sensor job" not in note["body"] and '"sam"' not in note["body"]
    with and_("LOBBY's band counts it, LOBBY gets one notice and GARDEN gets nothing"):
        assert screen_in(home, lobby)["board"]["unread"] == 1
        assert len(notices(home, lobby.session)) == 1
        assert notices(home, garden.session) == []
    with and_("the state stays one that an older hub still reads: version 1 with its first seven fields, the reply "
              "it knew and the told date in the watch's own entry, while the proposal has a file of its own"):
        state = json.loads(state_text(home))
        assert older_hub_reads(state), sorted(state)
        assert known_key in state["known"] and state["jobs"][watch]["made_events"] and "told_dates" in state["jobs"][watch]
        with open(os.path.join(sweep_folder(home), "proposal.json")) as handle:
            assert json.load(handle)["state"] == "asked"
    with and_("the state holds no name or title"):
        for words in ("alex", "sam", PARTY, "t1@example.com", "m1@example.com"):
            assert words not in state_text(home), words
        done(home, porch, run["fire"])

    with when("a later run reads alex's thread again, and sam writes about the same party, and both are already in "
              "the calendar"):
        run = its_run(home, lobby, porch, watch, result=None)
        moved_on = format_for(home, porch)
        there = [a_date("alex", PARTY, PARTY_DAY, "there", time="15:00", ref="<t1@example.com>"),
                 a_date("sam", PARTY, PARTY_DAY, "there", time="15:00", ref="<t2@example.com>")]
        again = record(home, porch, a_dated_record(run["fire"], [texts_read(3, "2026-12-07T23:05")], there))
    with then("sweep format gave back the folder's new marker from the first run"):
        assert "Read each folder only past its marker" in moved_on and "2026-12-07T20:40" in moved_on, moved_on
    with and_("the record is kept and no new note goes out, so the band still counts one"):
        assert again.returncode == 0, again.stderr
        assert len(user_notes(home)) == 1
        assert screen_in(home, lobby)["board"]["unread"] == 1
        done(home, porch, run["fire"])
    with when("the next run starts"):
        run = its_run(home, lobby, porch, watch, result=None)
    with then("its sweep format gives back the marker of the run that found only dates already there"):
        assert "2026-12-07T23:05" in format_for(home, porch)
        done(home, porch, run["fire"])
    with and_("LOBBY's start text proposes no second date watch"):
        assert PROPOSE_LINE not in start_text(chats)
        assert home.errors() == ""


# scenario 2: what did not go in is told, and the marker waits

def test_what_did_not_go_in_is_told_once_a_refused_write_or_a_missing_read_back_keeps_the_marker_and_a_good_record_clears_the_alarm(  # noqa: E501
        home, chats):
    with given("a date watch for PORCH that the owner Added, and PORCH's first run"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
    with when("PORCH asks for the record's format in its run, before any marker was kept"):
        first_rules = format_for(home, porch)
    with then("it prints every rule the job's work leaves to it: the browser and date rules, and to read back to the "
              "day before the run"):
        assert missing_rules(first_rules, "browser_rules.md", "job_dates.md", "format_no_marker.md") == []

    with when("PORCH records five dates it could not add: a text that says only view on your phone, an open garden "
              "club meetup, details behind a link given as a full address, a preview-only thread and a date more "
              "than a year away that it marked added"):
        phone = not_added("sam", "Concert tickets", "2026-12-19", "view_on_phone", ref="<t3@example.com>")
        meetup = not_added("garden club", "Garden club meetup", "2026-12-13", "open_meetup", time="11:00",
                           ref="<t4@example.com>")
        link = not_added("alex", "Pottery class", "2026-12-20", "behind_link", ref="<t5@example.com>",
                         site="https://www.example.com/class?id=7")
        preview = not_added("garden club", "Seed swap", "2026-12-27", "preview_only", ref="<t6@example.com>")
        far = added("sam", "Allotment renewal", "2028-01-05", "evt-far-1", ref="<t7@example.com>")
        folder = dict(texts_read(5, "2026-12-07T20:40"), preview_threads=[{"who": "garden club", "unread": 3}])
        sent = record(home, porch, a_dated_record(run["fire"], [folder], [phone, meetup, link, preview, far]))
    with then("the record is kept, and one note tells each date with its reason"):
        assert sent.returncode == 0, sent.stderr
        [note] = user_notes(home)
        body = note["body"]
        assert "5 dates not added" in json.dumps(note), note
        for words in ('"Concert tickets"', "the message says only to view it on a phone",
                      '"Garden club meetup"', "it is an open group meetup, not one you agreed to",
                      '"Pottery class"', "the details sit behind a link on example.com",
                      '"Seed swap"', "it was seen only in a preview, and the watch leaves that thread unread",
                      '"Allotment renewal"', "it is more than a day before the run or more than a year after it",
                      "In Text messages, only the previews of these threads were read", "garden club"):
            assert words in body, (words, body)
    with and_("the site is cut down to its domain, and the far date is never told as added"):
        assert "https://" not in body and "id=7" not in body and "www." not in body
        assert "date added to your calendar" not in json.dumps(note) and "dates added" not in json.dumps(note)
        done(home, porch, run["fire"])

    with when("the next run starts"):
        run = its_run(home, lobby, porch, watch, result=None)
        second_rules = format_for(home, porch)
    with then("the marker moved, since every date had a lasting reason, and the format says to read past it"):
        assert "2026-12-07T20:40" in second_rules, second_rules
        assert missing_rules(second_rules, "browser_rules.md", "job_dates.md", "format_markers.md") == []
    with when("auto mode refused the calendar write for alex's party, and sam's plant sale was marked added with no "
              "read-back"):
        refused = not_added("alex", PARTY, PARTY_DAY, "write_refused", time="15:00", ref="<t8@example.com>")
        unproven = a_date("sam", "Plant sale", "2026-12-14", "added", ref="<t9@example.com>", event_id="evt-sale-1")
        sent = record(home, porch, a_dated_record(run["fire"], [texts_read(2, "2026-12-07T23:10")],
                                                  [refused, unproven]))
        after_refused = watch_alarms(home)
    with then("the record is kept, and the note tells both as not added, with the reasons the next run tries again"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == 2
        body = newest_note(home)["body"]
        for words in (f'"{PARTY}"', "auto mode or the calendar refused the write, so the next run tries again",
                      '"Plant sale"', "the job gave no event id or no read-back, so the next run tries again"):
            assert words in body, (words, body)
        done(home, porch, run["fire"])

    with when("the next run starts"):
        run = its_run(home, lobby, porch, watch, result=None)
        third_rules = format_for(home, porch)
    with then("the marker stayed where it was, so the run reads alex's text again"):
        assert "2026-12-07T20:40" in third_rules and "2026-12-07T23:10" not in third_rules, third_rules
    with when("the write goes through this time, both dates are added and read back, and the view on your phone text "
              "comes up again"):
        dates = [added("alex", PARTY, PARTY_DAY, "evt-shed-2", time="15:00", ref="<t8@example.com>"),
                 added("sam", "Plant sale", "2026-12-14", "evt-sale-1", ref="<t9@example.com>"), phone]
        sent = record(home, porch, a_dated_record(run["fire"], [texts_read(3, "2026-12-08T09:30")], dates))
        after_good = watch_alarms(home)
    with then("one more note names the two added dates, and the phone text is not told twice"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == 3
        newest = newest_note(home)
        assert "2 dates added to your calendar" in json.dumps(newest), newest
        assert f'"{PARTY}"' in newest["body"] and '"Plant sale"' in newest["body"]
        assert '"Concert tickets"' not in newest["body"]
        done(home, porch, run["fire"])
    with and_("the next run reads past the good record's marker"):
        run = its_run(home, lobby, porch, watch, result=None)
        assert "2026-12-08T09:30" in format_for(home, porch)
        done(home, porch, run["fire"])
        assert home.errors() == ""

    with then("the refused write raised the permission alarm, and the good record cleared it"):
        assert len(with_words(after_refused, "needs your permission")) == 1, after_refused
        assert after_good == [], after_good


# scenario 3: a sign-in, a waiting prompt and a late run raise alarms that clear

def test_a_sign_in_a_waiting_prompt_and_a_late_run_raise_alarms_that_clear_but_not_from_another_porch_a_pause_or_a_held_lock(  # noqa: E501
        home, chats):
    with given("LOBBY, PORCH and GARDEN run, a second chat is also named PORCH, and LOBBY proposed a date watch"):
        lobby, porch, garden = started(home, chats)
        chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("PORCH", pid=porch.pid),
                           chats.row("GARDEN", pid=garden.pid), chats.row("PORCH", session=OTHER_PORCH)])
        _, work = browser_job(home, lobby)
        rejected = proposed(home, work)
    with when("the owner picks Do not add, and LOBBY gets a prompt"):
        assert take(home, lobby.session)["dialog"]["id"] == rejected
        home.step_from_mod("schedule", "pick", rejected, "Do not add")
        chats.send("LOBBY", "UserPromptSubmit", prompt="what now?")
    with then("the propose line does not come back at LOBBY's next start"):
        assert PROPOSE_LINE not in start_text(chats)
    with when("the owner later asks for the watch after all, and Adds it, and its first run records a good read"):
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
        assert record(home, porch, a_dated_record(run["fire"], [texts_read(1, "2026-12-07T20:40")])).returncode == 0
        good_at = utc(home.env["HUB_TEST_NOW"])
        done(home, porch, run["fire"])

    with when("the next run finds Text messages signed out"):
        run = its_run(home, lobby, porch, watch, result=None)
        signed_out = record(home, porch, a_dated_record(run["fire"], [not_read(TEXTS, "signed_out")]))
        after_sign_in = watch_alarms(home)
    with then("the record is kept, and the note says the folder was not checked"):
        assert signed_out.returncode == 0, signed_out.stderr
        assert "Text messages" in newest_note(home)["body"]
    with when("the other chat named PORCH shows a permission prompt"):
        assert chats.send(OTHER_PORCH, "Notification", **PERMISSION_PROMPT).process.returncode == 0
        after_other_porch = watch_alarms(home)
    with and_("PORCH's own session shows the same permission prompt"):
        assert chats.send("PORCH", "Notification", **PERMISSION_PROMPT).process.returncode == 0
        after_prompt = watch_alarms(home)
        done(home, porch, run["fire"])

    with when("a day and two hours pass with no good record, longer than the longest gap plus one hour, and another "
              "step holds the schedule's lock during the coordinator check"):
        at(home, stamp(good_at + 26 * 3600))
        holder = open(os.path.join(home.state, "schedule.lock"), "a")
        fcntl.flock(holder, fcntl.LOCK_EX)
        try:
            locked_check = home.step_from_mod("alarm", "coordinator-check")
            after_locked = watch_alarms(home)
        finally:
            holder.close()
    with and_("the owner pauses the watch, and the check runs again"):
        tool_call(home, "schedule", "pause", watch)
        home.step_from_mod("alarm", "coordinator-check")
        after_paused = watch_alarms(home)
    with and_("the owner resumes it, and the check runs again"):
        tool_call(home, "schedule", "pause", watch, "--off")
        home.step_from_mod("alarm", "coordinator-check")
        after_late = watch_alarms(home)
    with when("the next run records a good read"):
        run = its_run(home, lobby, porch, watch, result=None)
        good = record(home, porch, a_dated_record(run["fire"], [texts_read(1, "2026-12-09T08:00")]))
        after_good = watch_alarms(home)
        done(home, porch, run["fire"])
    with then("the good record is kept"):
        assert good.returncode == 0, good.stderr
        assert home.errors() == ""

    with then("the signed out folder raised the sign-in alarm, which says its sign-in page is open"):
        [sign_in] = with_words(after_sign_in, "needs you to sign in to Text messages")
        assert "Its sign-in page is open" in sign_in, sign_in
    with and_("the other PORCH's prompt raised nothing, and PORCH's own prompt raised the permission alarm"):
        assert with_words(after_other_porch, "needs your permission") == [], after_other_porch
        assert len(with_words(after_prompt, "needs your permission")) == 1, after_prompt
    with and_("the held lock gave no late alarm, the paused watch none, and the resumed late watch one"):
        assert "has sent no good record" not in locked_check.stdout + locked_check.stderr
        assert "alarm store stayed locked" not in locked_check.stderr, locked_check.stderr
        assert "the schedule stayed locked" in locked_check.stderr, locked_check.stderr
        assert with_words(after_locked, "has sent no good record") == [], after_locked
        assert with_words(after_paused, "has sent no good record") == [], after_paused
        assert len(with_words(after_late, "has sent no good record")) == 1, after_late
    with and_("the good record cleared all three"):
        assert after_good == [], after_good


# scenario 4: the browser rule belongs to one job

def test_only_the_browser_job_reads_through_chrome_both_jobs_fit_and_a_reply_watch_never_counts_as_a_date_watch(
        home, chats):
    with given("LOBBY, PORCH and GARDEN run on a fresh install"):
        lobby, porch, _ = started(home, chats)
    with when("LOBBY asks for the plain reply watch, and the owner Adds it"):
        plain = sweep(home, lobby, "job", TOPICS)
        assert plain.returncode == 0, plain.stderr
        _, plain_work = plain.stdout.strip().split("\n\n", 1)
        paced(home, lobby, "Reply watch", "GARDEN", plain_work, "--every", "2h", "--min", "2h", "--max", "24h")
    with then("its work still says never to read a website through a browser, names no Chrome and fits in 1,000 "
              "cells"):
        assert NO_BROWSER in plain_work and "Chrome" not in plain_work and "auto mode" not in plain_work
        assert len(plain_work) <= 1000, len(plain_work)
    with and_("a reply watch is no date watch, and asking for it is no proposal, so LOBBY's start text still proposes "
              "one"):
        assert PROPOSE_LINE in start_text(chats)

    with when("LOBBY asks for the browser watch"):
        printed = sweep(home, lobby, "job", "--browser", "--profile", PROFILE)
    with then("it says to start a small auto mode chat and propose one self-paced job"):
        assert printed.returncode == 0, printed.stderr
        how, work = printed.stdout.strip().split("\n\n", 1)
        assert "`--permission-mode auto`" in how and "schedule add --every 2h --min 30m --max 24h" in how
        assert "never CronCreate, a script or a loop" in how and "picks Add" in how
    with and_("its work runs in auto mode, reads through Chrome in the named profile and fits in 1,000 cells"):
        assert work.startswith(BROWSER_LEAD), work
        assert f"reads the owner's messages in Chrome, in the profile {PROFILE}" in work, work
        assert NO_BROWSER not in work and "sweep format`" in work and "sweep record`" in work
        assert "{" not in printed.stdout
        assert len(work) <= 1000, len(work)
    with and_("the schedule takes it whole as PORCH's job"):
        paced(home, lobby, "Date watch", "PORCH", work, "--every", "2h", "--min", "30m", "--max", "24h")
    with and_("a chat with no watch of its own gets the plain format, with no browser rules"):
        plain_format = format_for(home, lobby)
        assert "This is format 1" in plain_format and "Browser rules." not in plain_format
        assert home.errors() == ""
    assert porch


# the chat-list rows: a live status is never opened, and a surprise status view is closed and named

def test_a_chat_list_row_with_a_live_status_is_never_opened_and_is_named_in_a_note_only_when_the_named_set_changes(
        home, chats):
    with given("a date watch for PORCH whose first run recorded a good read of Text messages"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
        assert record(home, porch, a_dated_record(run["fire"], [texts_read(1, "2026-12-07T20:40")])).returncode == 0
        done(home, porch, run["fire"])
        first_notes = len(user_notes(home))
    with when("the next run finds sam's chat-list row with a ring around the picture, leaves it closed and names it"):
        run = its_run(home, lobby, porch, watch, result=None)
        sam = {"who": "sam", "unread": 0, "why": "live_status"}
        folder = dict(texts_read(2, "2026-12-07T23:00"), preview_threads=[sam])
        sent = record(home, porch, a_dated_record(run["fire"], [folder]))
    with then("a note says sam's chat was not opened because of a live status"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == first_notes + 1
        [line] = [line for line in newest_note(home)["body"].splitlines() if "live status" in line]
        assert "In Text messages, these chats were not opened because of a live status" in line, line
        assert "sam" in line, line
        done(home, porch, run["fire"])
    with when("the next run names the same row the same way"):
        run = its_run(home, lobby, porch, watch, result=None)
        sent = record(home, porch, a_dated_record(run["fire"], [dict(folder, marker="2026-12-08T09:00")]))
    with then("no new note goes out"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == first_notes + 1
        done(home, porch, run["fire"])
    with when("the next run names alex's row with a live status too"):
        run = its_run(home, lobby, porch, watch, result=None)
        alex = {"who": "alex", "unread": 1, "why": "live_status"}
        sent = record(home, porch, a_dated_record(run["fire"], [
            dict(texts_read(2, "2026-12-08T11:00"), preview_threads=[sam, alex])]))
    with then("a new note names alex"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == first_notes + 2
        assert "alex" in newest_note(home)["body"]
    with and_("the state holds no name of either chat"):
        assert "sam" not in state_text(home) and "alex" not in state_text(home)
        done(home, porch, run["fire"])
        assert home.errors() == ""


def test_a_chat_that_opened_a_status_view_by_surprise_is_named_as_not_opened_and_its_preview_date_lets_the_marker_move(
        home, chats):
    with given("a date watch for PORCH that the owner Added, and its first run"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
    with when("a press on alex's row opened a status view, PORCH closed it at once, named the chat as not opened and "
              "saw the party only in its preview"):
        folder = dict(texts_read(2, "2026-12-07T20:40"),
                      preview_threads=[{"who": "alex", "unread": 2, "why": "live_status"}])
        party = not_added("alex", PARTY, PARTY_DAY, "preview_only", time="15:00", ref="<t1@example.com>")
        sent = record(home, porch, a_dated_record(run["fire"], [folder], [party]))
    with then("the record is kept, and the note names alex as not opened and the party as not added from a preview"):
        assert sent.returncode == 0, sent.stderr
        [note] = user_notes(home)
        body = note["body"]
        assert "these chats were not opened because of a live status" in body and "alex" in body, body
        assert f'"{PARTY}"' in body and "it was seen only in a preview" in body, body
        assert "1 date not added" in json.dumps(note), note
    with and_("the state holds no name or title"):
        assert "alex" not in state_text(home) and PARTY not in state_text(home)
        done(home, porch, run["fire"])
    with when("the next run starts"):
        run = its_run(home, lobby, porch, watch, result=None)
    with then("its sweep format reads past the new marker, since a preview-only date is a lasting reason"):
        assert "2026-12-07T20:40" in format_for(home, porch)
        done(home, porch, run["fire"])
        assert home.errors() == ""


# a date watch saved today stays one after its words change

SAVED_LEAD = ("This job runs in auto mode, in a small chat of its own. It reads the owner's messages in Chrome, in the "
              "profile ")  # job_work_browser.md's words before {profile}, as hub saves them in a job from 0.20.239 on


def test_a_date_watch_saved_with_todays_opening_words_still_counts_as_one():
    with given("a job saved with the date watch's opening words as they are today, and its sweep record step"):
        work = SAVED_LEAD + PROFILE + ", and adds events to the owner's calendar. Run sweep record before done."
        state = replies_state()
    with then("hub counts it as a date watch, proposed or Added, so its alarms, format and proposal still follow it"):
        assert state.is_date_watch({"work": work}), state.browser_lead()
        assert state.is_date_watch({"work": work, "proposed": True})
    with and_("a reply watch with the same record step is no date watch"):
        assert not state.is_date_watch({"work": "Read the mail folders. Run sweep record before done."})

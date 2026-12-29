"""The sweep part's date watch: a schedule job in a small auto mode chat reads the owner's messages in Chrome, adds
the dates the owner agreed to to the calendar, and gives hub one record per run.

LOBBY is the coordinator chat, PORCH the small chat that runs the watch and GARDEN a topic chat. alex, sam and the
garden club write the messages. The schedule, mail, the band, the alarm store, the dispatcher and the files are real.
Only the hook input, the chat listing and the test clock are stand-ins, and Chrome and the calendar are what PORCH's
record says it saw and did.
"""
import datetime
import fcntl
import importlib
import json
import os
import zoneinfo

from steps import and_, given, then, when
from test_mail import screen_in
from test_reply_watch import (NOT_INSTRUCTIONS, TOPICS, done, not_read, read, record, replies, row, started,
                              status, sweep, sweep_folder, user_notes)
from test_schedule import ZONE, alarms, as_chat, at, chats, its_run, notices, paced, stamp, take, tool_call, utc
from test_doors import mod_command
from test_sweep_texts import CARRIED_RULES, INSTALL_STEP

assert chats  # the fixture, used by name

TEXTS = {"place": "texts", "folder": "inbox", "label": "Text messages"}
PROFILE = "Garden"
PROPOSE_LINE = "No watch reads the owner's messages for dates yet."
BROWSER_LEAD = "This job runs in auto mode, in a small chat of its own."
NO_BROWSER = "Never read a website through a browser"
PARTY = "Birthday at the shed"
PARTY_DAY = "2026-12-12"  # the Saturday after the Monday evening the scenarios start on
OTHER_PORCH = "00000000-0000-4000-8000-0000000000c9"  # a second chat that is also named PORCH
LATE_RUNS = "runs, but since"  # the late alarm of a watch that still sends records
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


def a_date_watch(home, lobby, target="PORCH"):
    """The coordinator asks sweep job for the date watch, proposes it for the target chat, and the owner Adds it."""
    _, work = browser_job(home, lobby)
    event, _ = paced(home, lobby, "Date watch", target, work, "--every", "2h", "--min", "30m", "--max", "24h")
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
    with then("it prints every rule the job's work leaves to it: the browser and date rules, and to read back 14 "
              "days"):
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
                      '"Seed swap"', "it was seen only in a preview",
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
    with and_("the held lock gave no late alarm, the paused watch none, and the resumed late watch one, which says it "
              "runs and names the signed out folder"):
        assert LATE_RUNS not in locked_check.stdout + locked_check.stderr
        assert "alarm store stayed locked" not in locked_check.stderr, locked_check.stderr
        assert "the schedule stayed locked" in locked_check.stderr, locked_check.stderr
        assert with_words(after_locked, LATE_RUNS) == [], after_locked
        assert with_words(after_paused, LATE_RUNS) == [], after_paused
        assert "has sent no good record" not in locked_check.stdout + locked_check.stderr
        assert with_words(after_locked + after_paused, "has sent no good record") == []
        [late] = with_words(after_late, LATE_RUNS)
        assert late.endswith("it has not read Text messages."), late
        assert with_words(after_late, "has sent no good record") == [], after_late
    with and_("the good record cleared all three"):
        assert after_good == [], after_good


GATE = {"place": "gate", "folder": "inbox", "label": "Gate chat"}
LANE = {"place": "lane", "folder": "inbox", "label": "Lane chat"}


def job_status(home, porch):
    [job] = status(home, porch)["jobs"]
    return job


def test_folders_the_owner_dropped_leave_the_watch_and_folders_out_of_reach_for_good_still_let_a_run_count_as_good(
        home, chats):
    with given("a date watch for PORCH whose first run reads six folders, and Gate chat and Lane chat ask for a check "
               "by hand"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        by_hand = [not_read(GATE, "check_by_hand"), not_read(LANE, "check_by_hand")]
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40")]
              + [read(folder, 1, empty=False) for folder in (SHED, POND, BARN, WELL)] + by_hand)
        first_at = utc(home.env["HUB_TEST_NOW"])
        notes_before = len(user_notes(home))
    with and_("no run comes for a day and two hours, so the coordinator check raises the late alarm"):
        at(home, stamp(first_at + 26 * 3600))
        home.step_from_mod("alarm", "coordinator-check")
        assert len(with_words(watch_alarms(home), "has sent no good record since")) == 1, watch_alarms(home)
    with when("the owner drops Shed, Pond, Barn and Well chat, so the next run names only Text messages and the two "
              "folders that still ask for a check by hand"):
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-09T08:00")] + by_hand, hours_later=1)
        second_at = utc(home.env["HUB_TEST_NOW"])
        job = job_status(home, porch)
    with then("the good record clears the late alarm, and the next coordinator check does not raise it again"):
        home.step_from_mod("alarm", "coordinator-check")
        assert with_words(watch_alarms(home), LATE_RUNS) == [] and with_words(
            watch_alarms(home), "has sent no good record") == [], watch_alarms(home)
    with and_("that run is the last good record, and the four folders left the watch"):
        assert job["last_good_at"] == second_at, job
        assert sorted(folder["label"] for folder in job["folders"]) == ["Gate chat", "Lane chat", "Text messages"]
        assert "the record does not name it" not in json.dumps(job)
    with and_("one note names what the watch reads now"):
        assert len(user_notes(home)) == notes_before + 1
        assert "Watching: Text messages, Gate chat, Lane chat" in newest_note(home)["body"]
        assert home.errors() == ""


def test_a_watch_that_runs_but_times_out_on_a_folder_stays_late_and_the_alarm_names_that_folder_not_a_silent_watch(
        home, chats):
    with given("a date watch for PORCH that the owner Added"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        added_at = utc(home.env["HUB_TEST_NOW"])
    with when("each run reads Text messages and Pond chat times out, and from the second run on the record leaves out "
              "Shed chat, which the first run read"):
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40"), read(SHED, 1, empty=False),
                                          not_read(POND, "not_reachable")])
        for hours in (6, 6, 6):
            a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40"), not_read(POND, "not_reachable")],
                  hours_later=hours)
        last_record_at = utc(home.env["HUB_TEST_NOW"])
    with and_("a day and two hours after the Add, the coordinator check runs"):
        at(home, stamp(added_at + 26 * 3600))
        home.step_from_mod("alarm", "coordinator-check")
        late = watch_alarms(home)
    with then("the timeout kept every run from counting as good"):
        assert last_record_at > added_at + 18 * 3600
        assert job_status(home, porch)["last_good_at"] is None
    with and_("the late alarm says the watch runs and names Pond chat, and not the dropped Shed chat or the read "
              "Text messages"):
        [alarm] = with_words(late, LATE_RUNS)
        assert alarm.endswith("it has not read Pond chat."), alarm
        assert with_words(late, "has sent no good record") == [], late
        assert home.errors() == ""
    with when("the next run reads every folder"):
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-08T09:00"), read(POND, 1, empty=False)],
              hours_later=1)
        home.step_from_mod("alarm", "coordinator-check")
    with then("the good record clears it, and the check does not raise it again"):
        assert with_words(watch_alarms(home), LATE_RUNS) == []


def alarm_time(at):
    """A time as an alarm text writes it, in the time zone these scenarios give hub."""
    return datetime.datetime.fromtimestamp(at, zoneinfo.ZoneInfo(ZONE)).strftime("%Y-%m-%d %H:%M")


def watch_alarm_rows(home):
    """Each date watch alarm as its id, text and the time it was first raised."""
    return sorted((alarm["id"], alarm["text"], alarm["raised_at"]) for alarm in alarms(home)
                  if alarm["text"].startswith("The watch "))


def test_a_run_that_skips_on_purpose_leaves_no_note_keeps_every_alarm_as_it_was_and_the_next_run_tells_nothing_twice(
        home, chats):
    with given("a date watch for PORCH whose first run, late in its first day, reads Text messages and Shed chat "
               "while Pond chat times out"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        added_at = utc(home.env["HUB_TEST_NOW"])
        [line] = a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40"), read(SHED, 1, empty=False),
                                                   not_read(POND, "not_reachable")], hours_later=20)
    with and_("a day and two hours after the Add, the coordinator check raises the late alarm for Pond chat"):
        at(home, stamp(added_at + 26 * 3600))
        home.step_from_mod("alarm", "coordinator-check")
        before = watch_alarm_rows(home)
        notes_before = len(user_notes(home))
        job_before = job_status(home, porch)
        assert "Pond chat" in line["text"] and len(with_words(watch_alarms(home), LATE_RUNS)) == 1, before
    with when("the night run skips on purpose, so it reads nothing and marks every folder not_due"):
        a_run(home, lobby, porch, watch, [not_due(TEXTS), not_due(SHED), not_due(POND)], hours_later=1)
        home.step_from_mod("alarm", "coordinator-check")
        job = job_status(home, porch)
    with then("no note comes for it"):
        assert len(user_notes(home)) == notes_before, newest_note(home)["body"]
    with and_("it counts as no failed run: the band keeps the same alarms, raised at the same times, and sweep "
              "status still names only Pond chat as not checked"):
        assert watch_alarm_rows(home) == before
        assert job["records"] == job_before["records"] + 1
        assert job["last_good_at"] == job_before["last_good_at"] and job["folders"] == job_before["folders"], job
    with when("the morning run reads Text messages and Shed chat, and Pond chat still times out"):
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40"), read(SHED, 1, empty=False),
                                          not_read(POND, "not_reachable")], hours_later=6)
    with then("Pond chat is not told again, in a note or a new line"):
        assert len(user_notes(home)) == notes_before, newest_note(home)["body"]
        assert [row for row in watch_alarm_rows(home) if row[0] == line["id"]] == \
            [row for row in before if row[0] == line["id"]]
    with when("the next run, four hours later since three runs in a row picked no gap, reads every folder"):
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-08T09:00"), read(SHED, 1, empty=False),
                                          read(POND, 1, empty=False)], hours_later=4)
        home.step_from_mod("alarm", "coordinator-check")
    with then("the good record clears the line and the late alarm"):
        assert watch_alarms(home) == []
    with and_("sweep format tells the job how to send such a skip"):
        assert "A run that skips on purpose, such as at night, marks every folder it names not_due" in \
            format_for(home, porch)
        assert home.errors() == ""


def test_a_watch_that_reads_well_then_skips_past_its_longest_gap_raises_no_late_alarm_and_leaves_no_note(home, chats):
    with given("a date watch for PORCH whose run reads Text messages and Shed chat well"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40"), read(SHED, 1, empty=False)])
        good_at = utc(home.env["HUB_TEST_NOW"])
        notes_before = len(user_notes(home))
    with when("the next two runs skip on purpose, 12 and 25 hours after it, and the coordinator check runs an hour "
              "after the last skip, past the watch's longest gap of a day plus an hour"):
        for hours in (12, 13):
            a_run(home, lobby, porch, watch, [not_due(TEXTS), not_due(SHED)], hours_later=hours)
        skipped_at = utc(home.env["HUB_TEST_NOW"])
        at(home, stamp(skipped_at + 3600))
        home.step_from_mod("alarm", "coordinator-check")
    with then("the band holds no alarm of the watch, and no note came"):
        assert watch_alarms(home) == [], watch_alarms(home)
        assert len(user_notes(home)) == notes_before, newest_note(home)["body"]
    with and_("sweep status names the good read as the last good record and the last skip as the last record"):
        job = job_status(home, porch)
        assert (job["last_good_at"], job["last_record_at"]) == (good_at, skipped_at), job
        assert home.errors() == ""


def test_a_watch_that_only_skips_after_one_good_read_goes_late_a_skip_does_not_clear_it_and_a_good_read_does(
        home, chats):
    with given("a date watch for PORCH whose run reads Text messages and Shed chat well"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40"), read(SHED, 1, empty=False)])
        good_at = utc(home.env["HUB_TEST_NOW"])
        notes_before = len(user_notes(home))
    with when("every run after it skips on purpose, such as a job with a wrong clock, at 12, 24 and 36 hours, and "
              "the coordinator check runs at 38 hours, 26 hours after the first skip"):
        for hours in (12, 12, 12):
            a_run(home, lobby, porch, watch, [not_due(TEXTS), not_due(SHED)], hours_later=hours)
        at(home, stamp(good_at + 38 * 3600))
        home.step_from_mod("alarm", "coordinator-check")
    with then("only the first skip kept the watch on time, so the late alarm comes and names the good read"):
        [late] = with_words(watch_alarms(home), "has sent no good record since")
        assert alarm_time(good_at) in late, late
    with and_("sweep status names the good read as the last good record, not a skip"):
        assert job_status(home, porch)["last_good_at"] == good_at
    with when("one more run skips on purpose, at 48 hours"):
        a_run(home, lobby, porch, watch, [not_due(TEXTS), not_due(SHED)], hours_later=10)
        home.step_from_mod("alarm", "coordinator-check")
    with then("the late alarm stays, and no note came for any skip"):
        assert with_words(watch_alarms(home), "has sent no good record since") == [late], watch_alarms(home)
        assert len(user_notes(home)) == notes_before, newest_note(home)["body"]
    with when("the next run, 12 hours later as the runs before it, reads every folder"):
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-09T09:00"), read(SHED, 1, empty=False)],
              hours_later=12)
        home.step_from_mod("alarm", "coordinator-check")
    with then("the good record clears the late alarm"):
        assert watch_alarms(home) == [], watch_alarms(home)
        assert home.errors() == ""


def test_a_watch_that_went_silent_after_a_good_read_stays_late_when_a_skip_comes(home, chats):
    with given("a date watch for PORCH whose run reads Text messages and Shed chat well, then sends nothing for a "
               "day and two hours, so the coordinator check raises the late alarm"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_run(home, lobby, porch, watch, [texts_read(1, "2026-12-07T20:40"), read(SHED, 1, empty=False)])
        good_at = utc(home.env["HUB_TEST_NOW"])
        at(home, stamp(good_at + 26 * 3600))
        home.step_from_mod("alarm", "coordinator-check")
        [late] = with_words(watch_alarms(home), "has sent no good record since")
    with when("the next run skips on purpose"):
        a_run(home, lobby, porch, watch, [not_due(TEXTS), not_due(SHED)], hours_later=1)
        home.step_from_mod("alarm", "coordinator-check")
    with then("the skip does not clear the late alarm, and sweep status still names the good read"):
        assert with_words(watch_alarms(home), "has sent no good record since") == [late], watch_alarms(home)
        assert job_status(home, porch)["last_good_at"] == good_at
        assert home.errors() == ""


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
        assert "`--permission-mode auto`" in how and "schedule add --every 30m --min 30m --max 24h" in how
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


# scenario 8: one line per run, and a dismissal or a lasting lock keeps quiet until a source changes

SHED = {"place": "shed", "folder": "inbox", "label": "Shed chat"}
POND = {"place": "pond", "folder": "inbox", "label": "Pond chat"}
BARN = {"place": "barn", "folder": "inbox", "label": "Barn chat"}
WELL = {"place": "well", "folder": "inbox", "label": "Well chat"}


def band_rows(home):
    """The alarm rows the band draws now, as the mod reads them."""
    printed = home.step_from_mod("screen", "--json", "--band")
    return json.loads(printed.stdout)["alarms"]["rows"]


def not_read_rows(home):
    return [row for row in band_rows(home) if "could not read" in row["text"]]


def not_due(folder):
    return dict(folder, state="not_due")


def a_late_run(home, lobby, porch, hours):
    """The watch's run hours after the last step, past its next time. its_run would set the clock back to that time."""
    at(home, stamp(utc(home.env["HUB_TEST_NOW"]) + hours * 3600))
    [send] = take(home, lobby.session)["sends"]
    home.step_from_mod("schedule", "sent", send["fire"], "1", "delivered")
    assert as_chat(home, porch, "schedule", "start", send["fire"]).returncode == 0
    return send


def a_run(home, lobby, porch, watch, folders, hours_later=0):
    """One run of the watch that sends this record, at its next time or hours_later, and the not read lines the band
    draws after it."""
    run = a_late_run(home, lobby, porch, hours_later) if hours_later else its_run(home, lobby, porch, watch,
                                                                                    result=None)
    sent = record(home, porch, a_dated_record(run["fire"], folders))
    assert sent.returncode == 0, sent.stderr
    done(home, porch, run["fire"])
    return not_read_rows(home)


def an_old_dismissed_line(home, watch, folder):
    """A line for one source as hub 0.20.260 and older stored it, which the owner already dismissed."""
    path = os.path.join(home.state, "alarms", "alarms.json")
    now = utc(home.env["HUB_TEST_NOW"])
    old = {"id": f"sweep:{watch}:not_read:{folder['place']}/{folder['folder']}", "source": "sweep",
           "kind": "not_read", "level": "warning", "chat": {"name": "PORCH", "session": None},
           "text": f'The watch "Date watch" in PORCH could not read {folder["label"]}, because a step was refused.',
           "detail": None, "actions": [], "check": {"job": watch}, "raised_at": stamp(now),
           "updated_at": stamp(now), "ends_at": stamp(now + 20 * 3600), "dismissed_at": stamp(now),
           "later_until": None, "notified_at": None}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        json.dump({"version": 1, "alarms": [old]}, handle)


def failing(*extra):
    """A run that reads Text messages, and where Shed chat and Pond chat refuse a step."""
    return [texts_read(1, "2026-12-07T20:40"), not_read(SHED, "refused"), not_read(POND, "refused"), *extra]


def test_one_run_gives_one_line_a_dismissal_holds_through_a_run_a_day_and_the_line_s_end_and_a_lock_is_told_once(  # noqa: E501
        home, chats):
    with given("a date watch for PORCH that the owner Added, and a Shed chat line that an older hub kept and the "
               "owner dismissed"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        an_old_dismissed_line(home, watch, SHED)
    with when("a run cannot read three sources: Shed chat and Pond chat refuse a step, Barn chat cannot be reached"):
        first = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable")))
    with then("one line names Pond chat and Barn chat, leaves out the Shed chat the owner dismissed, and says what "
              "to type"):
        [line] = first
        assert "Pond chat" in line["text"] and "Barn chat" in line["text"], line
        assert "Shed chat" not in line["text"], line
        typed = line["typed"]
        assert typed.startswith("alarm dismiss ") and len(typed.split()) == 3, typed
    with and_("/hub alarms lists the same words, under the name hub's command has where /hub is taken"):
        assert f"· type /hub {typed}" in home.step_from_mod("alarms").stdout
        mod_command(home, {"used": "hub-flags", "refused": {"hub": "it is the user's /hub"}})
        assert f"· type /hub-flags {typed}" in home.step_from_mod("alarms").stdout
        mod_command(home, {"used": "hub", "refused": {}})
    with when("the owner types the line's words in place of a click"):
        dismissed = home.step_from_mod(*typed.split())
    with then("the line is gone from the band"):
        assert dismissed.returncode == 0, dismissed.stderr
        assert not_read_rows(home) == []

    with when("the next run fails the same way"):
        same = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable")))
    with and_("a day and two hours later the sources still fail the same way"):
        a_day_later = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable")), hours_later=26)
    with then("no line came back"):
        assert same == [] and a_day_later == [], (same, a_day_later)

    with when("Barn chat reads fine once, then cannot be reached again"):
        barn_read = a_run(home, lobby, porch, watch, failing(read(BARN, 1, empty=False)))
        barn_again = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable")))
    with then("the good read shows nothing, and the new failure shows one line that names Barn chat alone"):
        assert barn_read == [], barn_read
        [barn_line] = barn_again
        assert "Barn chat" in barn_line["text"], barn_line
        assert "Shed chat" not in barn_line["text"] and "Pond chat" not in barn_line["text"], barn_line

    with when("Well chat, a new source, is locked by a PIN, and the owner leaves the line alone for two runs"):
        well_new = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable"), not_read(WELL, "locked")))
        well_next = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable"),
                                                             not_read(WELL, "locked")))
    with and_("the line's day runs out, and the next run fails the same way"):
        after_its_day = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable"),
                                                                 not_read(WELL, "locked")), hours_later=26)
    with then("Well chat joins the one line, and the line stays as it is while it lasts"):
        [with_well] = well_new
        assert "Well chat" in with_well["text"] and "Barn chat" in with_well["text"], with_well
        assert [row["id"] for row in well_next] == [with_well["id"]], well_next
    with and_("after the line's day only Barn chat, which may come back, is named again, and the PIN lock stays "
              "quiet"):
        [later_line] = after_its_day
        assert "Barn chat" in later_line["text"] and "Well chat" not in later_line["text"], later_line

    with when("the owner presses Dismiss on that line, and no run comes until its day is over"):
        pressed = home.step_from_mod("alarm", "act", later_line["id"], "dismiss")
        at(home, stamp(utc(home.env["HUB_TEST_NOW"]) + 25 * 3600))
        home.step_from_mod("alarm", "coordinator-check")
        gone_before_the_run = all(alarm["id"] != later_line["id"] for alarm in alarms(home))
    with and_("a run comes two hours after the line ended, and Barn chat still cannot be reached"):
        after_the_gap = a_run(home, lobby, porch, watch, failing(not_read(BARN, "not_reachable"),
                                                                 not_read(WELL, "locked")), hours_later=1)
    with then("the dismissal holds, though the store had already let go of the ended line"):
        assert pressed.returncode == 0, pressed.stderr
        assert gone_before_the_run, alarms(home)
        assert after_the_gap == [], after_the_gap
    with and_("the store never held more than one not read line for the watch, and nothing went to the error log"):
        assert len([alarm for alarm in alarms(home) if alarm["kind"] == "not_read"]) <= 1, alarms(home)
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


# every source

def chat_folders(count):
    """Made-up chat sources that the watch found at run time, each read and proven empty."""
    return [read({"place": "chat", "folder": f"room-{number}", "label": f"Garden chat {number}"})
            for number in range(1, count + 1)]


def test_every_source_the_watch_names_is_kept_and_each_new_one_is_named_in_one_note(home, chats):
    with given("a date watch for PORCH that the owner Added, and its first run"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
    with then("sweep format tells PORCH to read every source this Chrome profile is signed in to, to only name a "
              "service a message names, and to read a source with its own paced module only through it"):
        printed = format_for(home, porch)
        assert missing_rules(printed, "sources.md") == []
    with when("PORCH reads only its text messages on this first run"):
        assert record(home, porch, a_dated_record(run["fire"], [texts_read(0, "2026-12-07T20:40")])).returncode == 0
        done(home, porch, run["fire"])
        notes_before = len(user_notes(home))

    with when("the next run reads 29 more sources this Chrome profile is signed in to, so the watch names 30, "
              "more than the reply watch's old 20"):
        run = its_run(home, lobby, porch, watch, result=None)
        found = chat_folders(29)
        sent = record(home, porch, a_dated_record(run["fire"], [texts_read(0, "2026-12-07T21:10"), *found]))
    with then("the record is kept and one new note names each new source on its own line, and not the old one"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == notes_before + 1
        body = newest_note(home)["body"]
        [named] = [line for line in body.splitlines() if line.startswith("New sources: ")]
        assert named == "New sources: " + ", ".join(f"Garden chat {number}" for number in range(1, 30)), named
        assert "Text messages" not in named
    with and_("its Watching line does not name the new sources again"):
        assert [line for line in body.splitlines() if line.startswith("Watching: ")] == ["Watching: Text messages"]
        done(home, porch, run["fire"])

    with when("a later run reads the same 30 sources and finds nothing new"):
        run = its_run(home, lobby, porch, watch, result=None)
        again = record(home, porch, a_dated_record(run["fire"], [texts_read(0, "2026-12-07T21:40"), *found]))
    with then("the record is kept and no note goes out, so each new source was named once"):
        assert again.returncode == 0, again.stderr
        assert len(user_notes(home)) == notes_before + 1
        done(home, porch, run["fire"])

    with when("a run reads 70 more sources with labels as long as a label may be, so the watch names 100"):
        run = its_run(home, lobby, porch, watch, result=None)
        long_ones = [read({"place": "chat", "folder": f"long-{number}",
                           "label": f"Garden club seed swap and frost check room {number:03d}".ljust(60, "x")})
                     for number in range(70)]
        full = record(home, porch, a_dated_record(run["fire"], [texts_read(0, "2026-12-07T22:10"), *long_ones]))
    with then("the record is kept, and its note fits the mail's limit and still ends with whose word it is"):
        assert full.returncode == 0, full.stderr
        body = newest_note(home)["body"]
        assert len(body) <= 8000, len(body)
        assert body.endswith("hub did not read these folders itself."), body[-200:]
        done(home, porch, run["fire"])
        assert home.errors() == ""


def long_label(number):
    """A label as long as a label may be."""
    return f"Garden club seed swap and frost check room {number:03d}".ljust(60, "x")


def test_a_note_too_long_for_the_mail_is_cut_at_a_line_end_and_counts_the_lines_it_left_out(home, chats):
    with given("a date watch for PORCH that the owner Added, and its first run"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
    with when("the run names 100 folders, all new, all not checked, each with a 60-letter label"):
        folders = [not_read({"place": "chat", "folder": f"long-{number}", "label": long_label(number)},
                            "not_reachable") for number in range(100)]
        sent = record(home, porch, a_dated_record(run["fire"], folders))
    with then("the record is kept, and its note fits the mail's limit and still ends with whose word it is"):
        assert sent.returncode == 0, sent.stderr
        body = newest_note(home)["body"]
        assert len(body) <= 8000, len(body)
        assert body.endswith("hub did not read these folders itself."), body[-200:]
    with and_("no line is cut mid-way: each line that names a folder names it whole, as a full line"):
        named = [line for line in body.splitlines() if "Garden club" in line]
        whole = {f"{long_label(number)}: NOT CHECKED (the tool could not reach it)" for number in range(100)}
        watching = "Watching: " + ", ".join(long_label(number) for number in range(100))
        assert [line for line in named if line not in whole and line != watching] == [], named[-1]
    with and_("a short last line counts the lines left out, which are the 100 folder lines and the Watching line "
              "that did not fit"):
        [counted] = [line for line in body.splitlines() if line.startswith("Lines left out to fit the mail limit: ")]
        assert counted == f"Lines left out to fit the mail limit: {101 - len(named)}", counted
        assert 0 < len(named) < 100
        done(home, porch, run["fire"])
        assert home.errors() == ""


# all sources at once: every run reads every source, and a watch that does not run says so

SEED_PLANNER = "the Seed Planner app"
GARDEN_CHAT = {"place": "chat", "folder": "garden", "label": "GARDEN"}
WORK_CHAT = {"place": "work", "folder": "team", "label": "Work chat"}
DINNER = "Dinner at the allotment"
NOT_REACHED = "no job for it reached the schedule"
NOT_ADDED_ALARM = "has waited for your Add since"
MISSED_ALARM = "missed its run at"


def receipts_job(home, lobby, sources):
    """What `sweep job --browser --receipts-off` prints, with the test's step swapped for one as long as an install
    path. The test's step sits deep in pytest's temp folder, far longer than an install's."""
    printed = sweep(home, lobby, "job", "--browser", "--profile", PROFILE, "--receipts-off", sources)
    assert printed.returncode == 0, printed.stderr
    how, work = printed.stdout.strip().split("\n\n", 1)
    test_step = work.split("First run `", 1)[1].split(" sweep format`", 1)[0]
    assert work.count(test_step) == 2, work
    return how, work.replace(test_step, INSTALL_STEP)


def proposed_pace(how):
    """The bounds the propose text names, as schedule add takes them."""
    return how.split("schedule add ", 1)[1].split("`", 1)[0].split()


def other_sources(count):
    return [read({"place": "chat", "folder": f"shed-{number}", "label": f"SHED room {number}"})
            for number in range(1, count + 1)]


def coordinator_check(home):
    checked = home.step_from_mod("alarm", "coordinator-check")
    assert checked.returncode == 0, checked.stderr
    return checked


def without_lobby(chats, porch, garden):
    chats.set_listing([chats.row("PORCH", pid=porch.pid), chats.row("GARDEN", pid=garden.pid)])


def with_lobby(chats, lobby, porch, garden):
    chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("PORCH", pid=porch.pid),
                       chats.row("GARDEN", pid=garden.pid)])


def test_one_run_reads_every_source_adds_the_dates_from_texts_and_a_group_chat_refuses_not_due_and_names_a_new_source(  # noqa: E501
        home, chats):
    with given("LOBBY asks for the date watch with the owner's read receipts answer for one chat app"):
        lobby, porch, _ = started(home, chats)
        how, work = receipts_job(home, lobby, SEED_PLANNER)
    with then("the work keeps the saved opening words, names every kind of source and the owner's answer for that "
              "one app only, and fits in 1,000 cells under a step as long as an install path"):
        assert work.startswith(SAVED_LEAD + PROFILE + ", from every source there"), work
        assert "such as texts, chat apps, work chats and mail" in work
        assert work.endswith(f"The owner turned read receipts off in {SEED_PLANNER}, so open unread threads there, "
                             "groups too, and mark them unread again."), work
        assert len(work) <= 1000, len(work)
        assert replies_state().is_date_watch({"work": work})
    with and_("the answer belongs to the browser job only, and an empty answer is refused"):
        plain = sweep(home, lobby, "job", TOPICS, "--receipts-off", SEED_PLANNER)
        empty = sweep(home, lobby, "job", "--browser", "--profile", PROFILE, "--receipts-off", "  ")
        assert plain.returncode == 2 and "--receipts-off" in plain.stderr, plain.stderr
        assert empty.returncode == 2 and "--receipts-off" in empty.stderr, empty.stderr

    with when("LOBBY proposes it with the bounds the text names, and the owner Adds it"):
        pace = proposed_pace(how)
        assert pace == ["--every", "30m", "--min", "30m", "--max", "24h"], pace
        added_at = utc(home.env["HUB_TEST_NOW"])
        watch, _ = paced(home, lobby, "Date watch", "PORCH", work, *pace)
    with then("the first run is due 30 minutes after the Add"):
        run = its_run(home, lobby, porch, watch, result=None)
        assert utc(home.env["HUB_TEST_NOW"]) - added_at == 30 * 60 + 20
    with and_("PORCH's first sweep format says to read every source, mail too, opens unread chats, groups too, "
              "reads back 14 days and gives no not_due example"):
        rules = format_for(home, porch)
        for words in ("Read every source", "Mail is a source too.",
                      "Open each unread chat you need, groups too",
                      "read each one back 14 days before this run", "none of its folders is not_due"):
            assert words in rules, (words, rules)
        assert '"state": "not_due"' not in rules and "not due this run" not in rules

    with when("PORCH first sends a record that skips one source as not_due, and then one with a made-up state"):
        skipped = record(home, porch, a_dated_record(run["fire"], [
            texts_read(1, "2026-12-07T20:40"), dict(GARDEN_CHAT, state="not_due")]))
        made_up = record(home, porch, a_dated_record(run["fire"], [
            texts_read(1, "2026-12-07T20:40"), dict(GARDEN_CHAT, state="later")]))
    with then("both are refused, the first with the rule that every run that does not skip reads every source, the "
              "second with only read and not_read as choices, and nothing is kept"):
        assert skipped.returncode == 1
        assert ("the folder chat garden is not_due, but every run that does not skip reads every source"
                in skipped.stderr), skipped.stderr
        assert made_up.returncode == 1
        assert "is not one of read or not_read" in made_up.stderr, made_up.stderr
        assert user_notes(home) == [] and not os.path.exists(os.path.join(sweep_folder(home), "state.json"))

    with when("PORCH's record then names 22 sources, more than the old limit of 20: alex's party from a text eight "
              "days old, sam's dinner invite to the owner in the GARDEN group chat, read in full, the garden club's "
              "open meetup there, an unread text group read from its preview, and a work chat that shows a sign-in "
              "page"):
        texts = dict(texts_read(3, "2026-12-07T20:40"), preview_threads=[{"who": "garden club", "unread": 4}])
        garden_chat = dict(read(GARDEN_CHAT, 2, empty=False), marker="2026-12-07T19:05")
        folders = [texts, garden_chat, not_read(WORK_CHAT, "signed_out"), *other_sources(19)]
        dates = [added("alex", PARTY, PARTY_DAY, "evt-shed-1", time="15:00", ref="<t1@example.com>"),
                 dict(added("sam", DINNER, "2026-12-11", "evt-dinner-1", time="19:00", ref="<g1@example.com>"),
                      place="chat", folder="garden"),
                 dict(not_added("garden club", "Garden club meetup", "2026-12-13", "open_meetup",
                                ref="<g2@example.com>"), place="chat", folder="garden"),
                 not_added("garden club", "Seed swap", "2026-12-27", "preview_only", ref="<t6@example.com>")]
        sent = record(home, porch, a_dated_record(run["fire"], folders, dates))
        after_record = watch_alarms(home)
    with then("the record is kept, and one note names both events with their sources and the meetup as not added"):
        assert sent.returncode == 0, sent.stderr
        [note] = user_notes(home)
        body = note["body"]
        assert "2 dates added to your calendar" in json.dumps(note), note
        for words in (f'"{PARTY}"', "Text messages", f'"{DINNER}"', "GARDEN", '"Garden club meetup"',
                      "it is an open group meetup", "Work chat"):
            assert words in body, (words, body)
    with and_("the signed out work chat raised the sign-in alarm"):
        assert len(with_words(after_record, "needs you to sign in to Work chat")) == 1, after_record
        done(home, porch, run["fire"])

    with when("the next run starts"):
        run = its_run(home, lobby, porch, watch, result=None)
        second_rules = format_for(home, porch)
    with then("each read folder's marker moved, and every other folder is read back 14 days"):
        for words in ("Text messages (2026-12-07T20:40)", "GARDEN (2026-12-07T19:05)",
                      "Read any other folder back 14 days before this run"):
            assert words in second_rules, (words, second_rules)
    with when("this run names one more chat app"):
        seed_planner = read({"place": "chat", "folder": "seed-planner", "label": "Seed Planner"})
        again = record(home, porch, a_dated_record(run["fire"], [
            texts_read(1, "2026-12-07T21:30"), dict(read(GARDEN_CHAT), marker="2026-12-07T19:05"),
            read(WORK_CHAT), *other_sources(19), seed_planner]))
    with then("it is kept, and the new note gives it one New sources line and clears the sign-in alarm"):
        assert again.returncode == 0, again.stderr
        assert len(user_notes(home)) == 2
        assert [line for line in newest_note(home)["body"].splitlines()
                if line.startswith("New sources: ")] == ["New sources: Seed Planner"]
        assert watch_alarms(home) == []
        done(home, porch, run["fire"])
    with and_("the next run reads the new source back 14 days, since it has no marker yet"):
        run = its_run(home, lobby, porch, watch, result=None)
        third_rules = format_for(home, porch)
        assert "Seed Planner (" not in third_rules and "Read any other folder back 14 days" in third_rules
        done(home, porch, run["fire"])
        assert home.errors() == ""


def test_a_watch_that_never_reached_the_schedule_waits_for_its_add_or_missed_a_run_says_so_and_the_alarm_clears(
        home, chats):
    with given("LOBBY asks for the date watch, and its schedule add is refused, so no job reached the schedule"):
        lobby, porch, garden = started(home, chats)
        how, work = browser_job(home, lobby)
        refused = tool_call(home, "schedule", "add", "--title", "Date watch", "--target", "PORCH", "--work",
                            work + " " + "x" * 1000, *proposed_pace(how), check=False)
        assert refused.returncode != 0
    with when("the owner writes to LOBBY, twice"):
        first = chats.send("LOBBY", "UserPromptSubmit", prompt="anything new?").context
        second = chats.send("LOBBY", "UserPromptSubmit", prompt="and now?").context
    with then("LOBBY gets one line that says no job reached the schedule and to propose it again, and no Reject is "
              "kept"):
        assert NOT_REACHED in first and "Tell the owner and propose it again" in first, first
        assert NOT_REACHED not in second, second
        assert not os.path.exists(os.path.join(sweep_folder(home), "proposal.json"))
    with and_("the propose line comes back at LOBBY's next start"):
        assert PROPOSE_LINE in start_text(chats)

    with when("LOBBY proposes it again, and the owner picks Do not add"):
        _, work = browser_job(home, lobby)
        turned_down = proposed(home, work)
        assert take(home, lobby.session)["dialog"]["id"] == turned_down
        home.step_from_mod("schedule", "pick", turned_down, "Do not add")
    with then("the Reject is kept, so LOBBY stays quiet at its prompts and starts for good"):
        assert NOT_REACHED not in chats.send("LOBBY", "UserPromptSubmit", prompt="what now?").context
        quiet_start = start_text(chats)
        assert PROPOSE_LINE not in quiet_start and NOT_REACHED not in quiet_start
        with open(os.path.join(sweep_folder(home), "proposal.json")) as handle:
            assert json.load(handle)["state"] == "rejected"

    with when("the owner later asks for the watch after all, and it waits for the Add for 30 minutes plus an hour "
              "and one minute"):
        how, work = browser_job(home, lobby)
        asked_at = utc(home.env["HUB_TEST_NOW"])
        added_job = tool_call(home, "schedule", "add", "--title", "Date watch", "--target", "PORCH", "--work", work,
                              *proposed_pace(how))
        watch = added_job.stdout.split("The job ", 1)[1].split(" ", 1)[0]
        at(home, stamp(asked_at + 30 * 60 + 3600 - 60))
        coordinator_check(home)
        too_soon = watch_alarms(home)
        at(home, stamp(asked_at + 30 * 60 + 3600 + 60))
        coordinator_check(home)
        waiting = watch_alarms(home)
        waiting_start = start_text(chats)
    with then("the check raises the not-added alarm only once that time is past, and LOBBY's start text names it"):
        assert too_soon == [], too_soon
        [not_added_alarm] = waiting
        assert NOT_ADDED_ALARM in not_added_alarm and "so it has not run yet" in not_added_alarm, not_added_alarm
        assert NOT_ADDED_ALARM in waiting_start, waiting_start
    with when("the owner Adds it, and the check runs"):
        assert take(home, lobby.session)["dialog"]["id"] == watch
        home.step_from_mod("schedule", "pick", watch, "Add")
        added_at = utc(home.env["HUB_TEST_NOW"])
        coordinator_check(home)
    with then("the not-added alarm is cleared, and LOBBY's start text no longer names it"):
        assert watch_alarms(home) == []
        assert NOT_ADDED_ALARM not in start_text(chats)

    with when("LOBBY runs and the run is more than an hour past, as just after a wake before the next take"):
        at(home, stamp(added_at + 30 * 60 + 3600 + 120))
        coordinator_check(home)
        while_running = watch_alarms(home)
    with and_("LOBBY is closed and the check runs from another chat"):
        without_lobby(chats, porch, garden)
        coordinator_check(home)
        closed = watch_alarms(home)
    with and_("another step holds the schedule's lock during the next check"):
        holder = open(os.path.join(home.state, "schedule.lock"), "a")
        fcntl.flock(holder, fcntl.LOCK_EX)
        try:
            locked_check = home.step_from_mod("alarm", "coordinator-check")
        finally:
            holder.close()
    with then("nothing is raised while LOBBY runs, the missed alarm once it is closed, and the held lock changes "
              "nothing and gives no alarm-store line"):
        assert while_running == [], while_running
        [missed] = closed
        assert MISSED_ALARM in missed and "because the coordinator chat was not running" in missed, missed
        assert "alarm store stayed locked" not in locked_check.stderr, locked_check.stderr
        assert "the schedule stayed locked" in locked_check.stderr, locked_check.stderr
        assert watch_alarms(home) == closed
    with and_("LOBBY's next start names the missed run"):
        assert MISSED_ALARM in start_text(chats)
    with when("the owner pauses the watch, and the check runs"):
        tool_call(home, "schedule", "pause", watch)
        coordinator_check(home)
    with then("a paused watch raises no missed alarm"):
        assert watch_alarms(home) == []
    with when("the owner resumes it, and with LOBBY still closed its next run is again more than an hour past"):
        tool_call(home, "schedule", "pause", watch, "--off")
        resumed_at = utc(home.env["HUB_TEST_NOW"])
        at(home, stamp(resumed_at + 30 * 60 + 3600 + 60))
        coordinator_check(home)
        missed_again = watch_alarms(home)
    with and_("LOBBY runs again, and its next take sends the run"):
        with_lobby(chats, lobby, porch, garden)
        sends = take(home, lobby.session)["sends"]
        coordinator_check(home)
    with then("the missed alarm came back, the run went out, and the take cleared the alarm"):
        assert len(with_words(missed_again, MISSED_ALARM)) == 1, missed_again
        assert [send["fire"] for send in sends if send["fire"].startswith(watch)], sends
        assert watch_alarms(home) == []
        assert MISSED_ALARM not in start_text(chats)

    with when("the owner has LOBBY remove the Added watch, and then writes to LOBBY"):
        removed = tool_call(home, "schedule", "remove", watch)
        after_remove = chats.send("LOBBY", "UserPromptSubmit", prompt="is it gone?").context
    with then("the remove says the job is removed, LOBBY is not told it never reached the schedule, and its next "
              "start does not propose the watch again"):
        assert f"The job {watch} is removed from hub's schedule." in removed.stdout, removed.stdout
        assert NOT_REACHED not in after_remove, after_remove
        assert PROPOSE_LINE not in start_text(chats)
        assert home.errors() == ""


# A later message moves or cancels the party

MOVED_DAY = "2026-12-13"
MADE_YES = "Yes, the watch added this event from this thread."
MADE_NO = "No, the watch did not add this event from this thread."


def made(home, chat, who, event_id, folder=TEXTS):
    """What `sweep made` answers when the chat asks whether the watch added this event from this thread."""
    asked = sweep(home, chat, "made", stdin=json.dumps(
        {"place": folder["place"], "folder": folder["folder"], "who": who, "event_id": event_id}))
    assert asked.returncode == 0, asked.stderr
    return asked.stdout


def test_a_later_message_in_the_invites_thread_moves_or_cancels_only_the_watchs_own_event_and_the_note_tells_each(
        home, chats):
    with given("a date watch for PORCH that the owner Added, and a first run that added alex's party and sam's plant "
               "sale, each from its own thread"):
        lobby, porch, garden = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
        first = [added("alex", PARTY, PARTY_DAY, "evt-shed-1", time="15:00", ref="<t1@example.com>"),
                 added("sam", "Plant sale", "2026-12-14", "evt-sale-1", ref="<t2@example.com>")]
        assert record(home, porch, a_dated_record(run["fire"], [texts_read(2, "2026-12-07T20:40")], first)
                      ).returncode == 0
        done(home, porch, run["fire"])
        notes_before = len(user_notes(home))

    with when("a later run reads alex's message that moves the party to Sunday, and PORCH asks sweep made first"):
        run = its_run(home, lobby, porch, watch, result=None)
        rules = format_for(home, porch)
        from_alex = made(home, porch, "alex", "evt-shed-1")
    with then("the date rules tell PORCH to ask first, and hub says yes for alex's own thread"):
        assert "sweep made" in rules and "Never move or delete any other event" in rules, rules
        assert from_alex.startswith(MADE_YES), from_alex
    with and_("hub says no for the same event asked from sam's thread, for an event of the owner's own and for a "
              "chat that runs no date watch"):
        assert made(home, porch, "sam", "evt-shed-1").startswith(MADE_NO)
        assert made(home, porch, "alex", "evt-owner-9").startswith(MADE_NO)
        assert made(home, garden, "alex", "evt-shed-1").startswith(MADE_NO)
    with and_("a question that is not JSON is refused with one line, and nothing is kept"):
        broken = sweep(home, porch, "made", stdin="not json")
        assert broken.returncode == 1 and "hub could not check this event, because" in broken.stderr, broken.stderr

    with when("PORCH moves alex's party and reads it back, leaves sam's plant sale because it now has guests, leaves "
              "the event sam's thread names because hub said no, and also reports that it removed the owner's own "
              "event"):
        dates = [a_date("alex", PARTY, MOVED_DAY, "moved", time="16:00", ref="<t3@example.com>",
                        event_id="evt-shed-1", read_back=True),
                 not_added("sam", "Plant sale", "2026-12-15", "has_guests", ref="<t4@example.com>"),
                 not_added("sam", PARTY, MOVED_DAY, "not_own_event", time="17:00", ref="<t5@example.com>"),
                 a_date("alex", "Dentist", "2026-12-16", "removed", time="09:00", ref="<t6@example.com>",
                        event_id="evt-owner-9", read_back=True)]
        sent = record(home, porch, a_dated_record(run["fire"], [texts_read(4, "2026-12-08T09:30")], dates))
    with then("the record is kept, and one note counts the move, the change to check and the two left alone"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == notes_before + 1
        note = newest_note(home)
        for words in ("1 event moved in your calendar", "1 calendar change to check", "2 dates not added"):
            assert words in json.dumps(note), (words, note)
    with and_("its body names each one with its reason, and the owner's own event as a change to check"):
        body = note["body"]
        for words in (f'"{PARTY}", moved to {MOVED_DAY} 16:00, from "alex" in Text messages',
                      '"Plant sale", 2026-12-15, from "sam" in Text messages, not added because it moves or cancels '
                      "an event that has guests, so the watch left the event as it was",
                      "an event the watch did not add from this thread, so the watch left the event as it was",
                      '"Dentist", 2026-12-16 09:00, from "alex" in Text messages, changed in your calendar, but the '
                      "watch did not add it from this thread, so check that event"):
            assert words in body, (words, body)
        assert "removed from your calendar" not in body
    with and_("the state still holds no name, title or event id"):
        for words in ("alex", "sam", PARTY, "Dentist", "evt-shed-1", "evt-owner-9"):
            assert words not in state_text(home), words
        done(home, porch, run["fire"])

    with when("the next run reads alex's thread again, where the move is already done, and then alex's message that "
              "cancels the party, and PORCH removes it and reads the calendar back. sam's plant sale is moved too, "
              "but with no read-back"):
        run = its_run(home, lobby, porch, watch, result=None)
        moved_on = format_for(home, porch)
        assert made(home, porch, "alex", "evt-shed-1").startswith(MADE_YES)
        dates = [a_date("alex", PARTY, MOVED_DAY, "moved", time="16:00", ref="<t3@example.com>",
                        event_id="evt-shed-1", read_back=True),
                 a_date("alex", PARTY, MOVED_DAY, "removed", time="16:00", ref="<t7@example.com>",
                        event_id="evt-shed-1", read_back=True),
                 a_date("sam", "Plant sale", "2026-12-21", "moved", ref="<t8@example.com>", event_id="evt-sale-1")]
        sent = record(home, porch, a_dated_record(run["fire"], [texts_read(2, "2026-12-08T12:00")], dates))
    with then("the marker moved past the first change, since each of its dates was handled"):
        assert "2026-12-08T09:30" in moved_on, moved_on
    with and_("one more note tells only the removal and the unproven move, and not the move it already told"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == notes_before + 2
        note = newest_note(home)
        assert "1 event removed from your calendar" in json.dumps(note), note
        body = note["body"]
        assert f'"{PARTY}", {MOVED_DAY} 16:00, from "alex" in Text messages, removed from your calendar' in body, body
        assert '"Plant sale", 2026-12-21, from "sam" in Text messages, not added because the job gave no event id or ' \
               "no read-back, so the next run tries again" in body, body
        assert "moved to" not in body, body
        done(home, porch, run["fire"])

    with when("the run after that starts, and PORCH reads the same removal again"):
        run = its_run(home, lobby, porch, watch, result=None)
        kept_back = format_for(home, porch)
        gone = made(home, porch, "alex", "evt-shed-1")
        again = record(home, porch, a_dated_record(run["fire"], [texts_read(1, "2026-12-08T12:00")], dates[1:2]))
    with then("the marker stayed, since the unproven move is tried again"):
        assert "2026-12-08T09:30" in kept_back and "2026-12-08T12:00" not in kept_back, kept_back
    with and_("the removed event is no longer the watch's to change, and the repeat removal is told no second time"):
        assert gone.startswith(MADE_NO), gone
        assert again.returncode == 0, again.stderr
        assert len(user_notes(home)) == notes_before + 2
        done(home, porch, run["fire"])
        assert home.errors() == ""


def test_a_move_to_a_day_more_than_a_year_out_is_told_as_moved_since_the_watch_already_moved_it(home, chats):
    with given("a date watch for PORCH that the owner Added, and a first run that added alex's party"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
        first = [added("alex", PARTY, PARTY_DAY, "evt-shed-1", time="15:00", ref="<t1@example.com>")]
        assert record(home, porch, a_dated_record(run["fire"], [texts_read(1, "2026-12-07T20:40")], first)
                      ).returncode == 0
        done(home, porch, run["fire"])

    with when("a later run reads alex's message that moves the party to a day more than a year away, and PORCH, "
              "which sweep made said yes to, moves it and reads it back"):
        run = its_run(home, lobby, porch, watch, result=None)
        assert made(home, porch, "alex", "evt-shed-1").startswith(MADE_YES)
        far = a_date("alex", PARTY, "2028-01-08", "moved", time="16:00", ref="<t2@example.com>",
                     event_id="evt-shed-1", read_back=True)
        sent = record(home, porch, a_dated_record(run["fire"], [texts_read(2, "2026-12-08T09:30")], [far]))
    with then("the note tells the move as it happened, and not as a date that was not added"):
        assert sent.returncode == 0, sent.stderr
        note = newest_note(home)
        assert "1 event moved in your calendar" in json.dumps(note), note
        assert f'"{PARTY}", moved to 2028-01-08 16:00, from "alex" in Text messages' in note["body"], note["body"]
        assert "not added" not in json.dumps(note), note
        done(home, porch, run["fire"])

    with when("a later message in alex's thread cancels the party"):
        run = its_run(home, lobby, porch, watch, result=None)
        still_own = made(home, porch, "alex", "evt-shed-1")
    with then("the moved event is still the watch's own, so the watch may remove it"):
        assert still_own.startswith(MADE_YES), still_own
        done(home, porch, run["fire"])
        assert home.errors() == ""

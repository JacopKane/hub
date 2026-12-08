"""The coordinator's schedule: recurring jobs the coordinator chat sends to other chats at their time.

Every scenario runs the real `schedule` step, the real files in the state folder, a fixed clock
(HUB_TEST_NOW) in Berlin's time zone and the suite's fake chat listing. Only the `claude` program is a
stand-in: it serves the listing and records a background launch.

The mod calls `schedule take --session <coordinator> --json` every 30 seconds. It sends what take hands out
with `$.session.send`, saves the result with `schedule sent`, and shows the add dialog, whose answer comes back
through `schedule pick` from outside any tool call.

Alarms go to hub's one alarm store (lib/hub/alarms.py, <state>/alarms/alarms.json), which the alarm widget
reads. The schedule draws no band line and sends no notification of its own.
"""
import calendar
import fcntl
import importlib
import json
import os
import subprocess
import sys
import time

import pytest

from chats import Chats
from conftest import PLUGIN
from steps import and_, given, then, when
from test_dispatch_order import EveryToolGroup

ZONE = "Europe/Berlin"
MONDAY_EVENING = "2026-12-07T19:15:00Z"  # Monday 7 December 2026, 20:15 in Berlin
DAILY = "4 10 * * *"
THREE_A_DAY = "23 9,13,18 * * *"
MONDAYS = "47 8 * * 1"
# Appendix B of the plan: the next three slots of the three cron lines that run today, from Monday 20:15.
NEXT_SLOTS = {
    DAILY: ["Tue 8 Dec 10:04", "Wed 9 Dec 10:04", "Thu 10 Dec 10:04"],
    THREE_A_DAY: ["Tue 8 Dec 09:23", "Tue 8 Dec 13:23", "Tue 8 Dec 18:23"],
    MONDAYS: ["Mon 14 Dec 08:47", "Mon 21 Dec 08:47", "Mon 28 Dec 08:47"],
}
DOCS_SESSION = "00000000-0000-4000-8000-0000000000d1"
EMPTY_TAKE = {"coordinator": True, "sends": [], "dialog": None}


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


# the steps, as the mod, a chat's tool call and the owner run them

def step_path(home):
    return os.path.join(home.plugin, "lib", "hub_switch.py")


def at(home, stamp):
    home.env["HUB_TEST_NOW"] = stamp


def utc(stamp):
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


def tool_call(home, *args, check=True):
    """The step as a chat's model runs it, with Claude Code's tool-call marker."""
    process = subprocess.run([sys.executable, "-I", step_path(home), *args], cwd=home.work,
                             env=dict(home.env, AI_AGENT="claude_code_agent"), stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=60)
    if check and process.returncode != 0:
        raise AssertionError(f"{args} exited {process.returncode}\n{process.stdout}\n{process.stderr}")
    return process


def take(home, session):
    return json.loads(home.step_from_mod("schedule", "take", "--session", session, "--json").stdout)


def state_file(home, *parts):
    return os.path.join(home.state, *parts)


def events(home):
    folder = state_file(home, "schedule", "events")
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    return [json.load(open(os.path.join(folder, name))) for name in names if name.endswith(".json")]


def fires(home):
    found = {}
    path = state_file(home, "schedule", "fires.jsonl")
    for line in open(path).read().splitlines() if os.path.exists(path) else []:
        record = json.loads(line)
        found[record["id"]] = record
    return found


def fire(home, fire_id):
    return fires(home)[fire_id]


def alarms(home):
    data = json.load(open(state_file(home, "alarms", "alarms.json"))) if os.path.exists(
        state_file(home, "alarms", "alarms.json")) else {"alarms": []}
    return data["alarms"]


def alarm_of(home, kind):
    return [alarm for alarm in alarms(home) if alarm["kind"] == kind]


def notes_to_coordinator(home):
    folder = state_file(home, "mail")
    notes = [json.load(open(os.path.join(folder, name))) for name in sorted(os.listdir(folder))] \
        if os.path.isdir(folder) else []
    return [note for note in notes if note["to"] == "coordinator"]


def wait_for(check, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.1)
    raise AssertionError(f"waited {seconds} s and it never came")


def pid_runs(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def wait_until_ended(pid, seconds=60):
    """Wait for a process this test started through the step, and stop it by its pid if it outlives the wait."""
    end = time.time() + seconds
    while time.time() < end and pid_runs(pid):
        time.sleep(0.2)
    if pid_runs(pid):
        os.kill(pid, 15)


def started(home, chats, *names):
    """hub installed, the coordinator HUB live and the named chats live, on Monday evening in Berlin."""
    home.install()
    home.env.update(TZ=ZONE, HUB_TEST_NOW=MONDAY_EVENING)
    hub = chats.start("HUB", title="HUB", live=True, commands=True)
    others = {name: chats.start(name, title=name, live=True) for name in names}
    chats.set_listing([chats.row("HUB", pid=hub.pid), *(chats.row(name, pid=chat.pid) for name, chat in others.items())])
    return hub, others


def added(home, hub, title, target, cron, work, *extra):
    """A job a chat adds and the owner approves in the coordinator's dialog. Returns its event id."""
    proposed = tool_call(home, "schedule", "add", "--title", title, "--target", target, "--cron", cron,
                         "--work", work, *extra)
    event = proposed.stdout.split("The job ", 1)[1].split(" ", 1)[0]
    dialog = take(home, hub.session)["dialog"]
    assert dialog["id"] == event, dialog
    home.step_from_mod("schedule", "pick", event, "Add")
    return event


def schedule_module():
    lib = os.path.join(PLUGIN, "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    return importlib.import_module("hub.schedule")


def seed_closed_chat(home, name, session, cwd, age_seconds):
    folder = os.path.join(home.root, ".claude", "projects", "".join(c if c.isalnum() else "-" for c in cwd))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, session + ".jsonl")
    lines = [{"type": "user", "sessionId": session, "cwd": cwd, "permissionMode": "auto",
              "message": {"role": "user", "content": "write the weekly report"}},
             {"type": "assistant", "sessionId": session, "cwd": cwd,
              "message": {"role": "assistant", "model": "claude-opus-4-5", "content": [{"type": "text", "text": "ok"}]}},
             {"type": "custom-title", "customTitle": name, "sessionId": session}]
    with open(path, "w") as handle:
        handle.write("".join(json.dumps(line) + "\n" for line in lines))
    moment = utc(home.env["HUB_TEST_NOW"]) - age_seconds
    os.utime(path, (moment, moment))


# the scenarios

def test_an_added_job_waits_for_the_owner_then_reaches_its_open_chat_once_per_slot(home, chats):
    with given("the coordinator HUB and the chat INSTA run, on Monday 7 December 2026 at 20:15 in Berlin"):
        hub, others = started(home, chats, "INSTA")
        insta = others["INSTA"]
    with and_("the three cron lines in use today give their real next slots"):
        schedule = schedule_module()
        found = {line: [schedule.slot_text(slot, ZONE) for slot in
                        schedule.next_slots(schedule.parse_cron(line), utc(MONDAY_EVENING), 3, ZONE)]
                 for line in NEXT_SLOTS}
        assert found == NEXT_SLOTS
    with when("a chat adds the daily read from its own tool call"):
        proposed = tool_call(home, "schedule", "add", "--title", "Daily unfollower read", "--target", "INSTA",
                             "--cron", DAILY, "--work", "Run the daily unfollower read.")
        [event] = [record["id"] for record in events(home)]
    with then("the job is only proposed, and the model can not add it by picking Add itself"):
        assert f"The job {event} is proposed and does not run yet." in proposed.stdout
        refused = tool_call(home, "schedule", "pick", event, "Add", check=False)
        assert refused.returncode != 0
        assert "Only the owner adds a proposed job" in refused.stderr
        assert events(home)[0]["proposed"] is True
    with and_("the coordinator's next take sends nothing and shows the owner the add dialog"):
        answer = take(home, hub.session)
        assert answer["sends"] == [] and answer["coordinator"] is True
        assert answer["dialog"]["id"] == event
        assert answer["dialog"]["buttons"] == ["Add", "Do not add"]
        assert "on the cron line 4 10 * * *, next at Tue 8 Dec 10:04" in answer["dialog"]["text"]
    with when("the owner picks Add in that dialog"):
        home.step_from_mod("schedule", "pick", event, "Add")
    with then("nothing goes out before the slot, and a chat that is not the coordinator takes nothing"):
        assert events(home)[0]["proposed"] is False
        at(home, "2026-12-08T09:03:30Z")
        assert take(home, hub.session) == EMPTY_TAKE
        at(home, "2026-12-08T09:04:20Z")
        assert take(home, insta.session) == {"coordinator": False, "sends": [], "dialog": None}
    with when("the slot comes and the coordinator takes twice"):
        first = take(home, hub.session)
        second = take(home, hub.session)
    with then("exactly one send goes to INSTA, naming its fire and its attempt"):
        assert second == EMPTY_TAKE
        [send] = first["sends"]
        fire_id = send["fire"]
        assert send["session"] == insta.session and send["attempt"] == 1
        assert f"This is scheduled job {fire_id} (Daily unfollower read), attempt 1, from hub's schedule." in send["text"]
        assert f"schedule start {fire_id}`" in send["text"]
        assert send["text"].endswith("The job: Run the daily unfollower read.")
    with when("the mod saves the delivery, and INSTA runs its start mark twice and its done mark"):
        home.step_from_mod("schedule", "sent", fire_id, "1", "delivered")
        first_start = tool_call(home, "schedule", "start", fire_id)
        second_start = tool_call(home, "schedule", "start", fire_id)
        tool_call(home, "schedule", "done", fire_id, "ok", "12 accounts unfollowed")
    with then("the job ran once, and INSTA, which was already open, is never closed"):
        assert f"Scheduled job {fire_id} started." in first_start.stdout
        assert f"Scheduled job {fire_id} already started, so ignore this message" in second_start.stdout
        record = fire(home, fire_id)
        assert (record["state"], record["result"], record["line"]) == ("done", "ok", "12 accounts unfollowed")
        assert record["reopened"] is False
        assert not os.path.exists(state_file(home, "restart", "answers", insta.session + ".json"))
        assert take(home, hub.session) == EMPTY_TAKE
        assert alarms(home) == []
    with and_("the screen read marks the coordinator, so its mod starts the schedule timer"):
        code, out, err = hub.run([sys.executable, "-I", step_path(home), "screen"])
        assert code == 0, err
        assert json.loads(out)["schedule"] == {"coordinator": True}
    with when("the coordinator starts again after a restart"):
        restarted = chats.start("HUB", title="HUB")
    with then("its start line names the job and its next run"):
        assert "hub's schedule holds 1 jobs for other chats. The next runs at Wed 9 Dec 10:04" in restarted.context
        assert "schedule add`, never to CronCreate" in restarted.context
    with and_("the next day's slot goes out once more, as a new fire"):
        at(home, "2026-12-09T09:04:10Z")
        [send] = take(home, hub.session)["sends"]
        assert send["fire"] != fire_id and send["attempt"] == 1


def test_a_tool_call_that_clears_claude_codes_marker_still_can_not_add_a_job(home, chats):
    with given("HUB and INSTA run, and a chat has proposed the daily read"):
        hub, _ = started(home, chats, "INSTA")
        tool_call(home, "schedule", "add", "--title", "Daily unfollower read", "--target", "INSTA",
                  "--cron", DAILY, "--work", "Run the daily unfollower read.")
        [event] = [record["id"] for record in events(home)]
        bash = EveryToolGroup(home, "PreToolUse", 0)
        step = step_path(home)
        script = os.path.join(home.plugin, "parts", "coordinator", "schedule_cli.py")
        evading = [f"AI_AGENT= python3 -I {step} schedule pick {event} Add",
                   f"env -u AI_AGENT python3 -I {step} 'schedule' 'pick' {event} \"Add\"",
                   f"sh -c \"python3 -I {step} schedule  pick {event} Add\"",
                   f"python3 -I {script} pick {event} Add"]

    def bash_call(command):
        result, _ = bash.send(chats.input("INSTA", "PreToolUse", "Bash", {"command": command}))
        return result

    with when("INSTA's model runs pick in four ways that clear or skip the tool-call marker"):
        refused = [bash_call(command) for command in evading]
    with then("Claude Code's hook refuses each call before it runs, and the job stays only proposed"):
        assert [result.refused for result in refused] == [True] * len(evading)
        assert all("Only the owner adds a proposed job" in result.reason for result in refused)
        assert events(home)[0]["proposed"] is True
    with and_("calls that only read the schedule or pick something else still run"):
        assert bash_call(f"python3 -I {step} schedule list").ran
        assert bash_call("git cherry-pick 1a2b3c").ran
    with when("HUB closes, so the coordinator's hooks sleep, and the model tries again"):
        hub.end()
        asleep = bash_call(evading[0])
    with then("the hook still wakes for the call and refuses it"):
        assert asleep.refused
        assert events(home)[0]["proposed"] is True
    with when("the owner picks Add in the coordinator's dialog, which the mod runs outside any tool call"):
        home.step_from_mod("schedule", "pick", event, "Add")
    with then("the job is added"):
        assert events(home)[0]["proposed"] is False


def test_a_closed_chat_is_reopened_by_a_detached_worker_and_closed_after_its_job(home, chats):
    with given("HUB runs, DOCS closed an hour ago, restart is on and a resume waits up to 20 s"):
        hub, _ = started(home, chats)
        docs_folder = os.path.join(home.root, "work", "docs")
        os.makedirs(docs_folder)
        seed_closed_chat(home, "DOCS", DOCS_SESSION, docs_folder, 3600)
        home.step("on", "restart")
        home.env["HUB_CHATS_RESUME_WAIT"] = "20"
        dummy = subprocess.Popen(["sleep", "600"])
    with and_("the owner approved a Monday report for DOCS, which hub found among the closed chats"):
        event = added(home, hub, "Weekly report", "DOCS", MONDAYS, "Write the weekly report.")
        assert events(home)[0]["session"] == DOCS_SESSION
    try:
        with when("the Monday slot comes and the coordinator takes"):
            at(home, "2026-12-14T07:47:05Z")
            began = time.monotonic()
            answer = take(home, hub.session)
            took = time.monotonic() - began
            [fire_id] = list(fires(home))
        with then("take answers at once with nothing to send, while its worker runs on without the step's pipes"):
            assert answer == EMPTY_TAKE
            assert took < 5, took
            record = fire(home, fire_id)
            assert record["state"] == "resuming" and record["reopened"] is True
            worker = record["worker"]["pid"]
            assert pid_runs(worker)
        with when("DOCS shows in the chat listing once its background launch is seen"):
            launches = wait_for(lambda: os.path.exists(chats.listing_file + ".launches")
                                and open(chats.listing_file + ".launches").read())
            assert DOCS_SESSION in launches
            chats.set_listing([chats.row("HUB", pid=hub.pid), chats.row("DOCS", pid=dummy.pid, session=DOCS_SESSION)])
            wait_for(lambda: fire(home, fire_id)["state"] == "live")
        with then("the next take sends the job to DOCS"):
            [send] = take(home, hub.session)["sends"]
            assert send["session"] == DOCS_SESSION and send["fire"] == fire_id
        with when("DOCS gets the job, starts it and finishes it"):
            home.step_from_mod("schedule", "sent", fire_id, "1", "delivered")
            tool_call(home, "schedule", "start", fire_id)
            tool_call(home, "schedule", "done", fire_id, "ok", "report written")
        with then("DOCS is ready to close, and the next take closes it through restart's shutdown"):
            ready = json.load(open(state_file(home, "restart", "answers", DOCS_SESSION + ".json")))
            assert (ready["answer"], ready["for"]) == ("ready", "shutdown")
            assert take(home, hub.session) == EMPTY_TAKE
            close = fire(home, fire_id)["close"]
            assert close["state"] == "started"
            assert close["command"][-5:] == ["shutdown", "--only", "DOCS", "--caller", hub.session]
            wait_until_ended(close["pid"])
            wait_until_ended(worker)
        with when("a week later DOCS never shows in the listing"):
            chats.set_listing([chats.row("HUB", pid=hub.pid)])
            at(home, "2026-12-21T07:47:05Z")
            assert take(home, hub.session) == EMPTY_TAKE
            second_id = max(fires(home))
            second_worker = fire(home, second_id)["worker"]["pid"]
            at(home, "2026-12-21T07:50:10Z")
            take(home, hub.session)
            take(home, hub.session)
        with then("after 3 minutes the job is unreachable: one note to the coordinator and one blocked alarm"):
            record = fire(home, second_id)
            assert (record["state"], record["reason"]) == ("unreachable", "never_showed")
            [note] = notes_to_coordinator(home)
            assert "could not reach DOCS for the job Weekly report" in note["body"]
            assert f"schedule decide {second_id} run" in note["body"]
            [alarm] = alarm_of(home, "unreachable")
            assert alarm["level"] == "blocked"
            assert alarm["text"] == ("The scheduled job Weekly report could not reach DOCS, because it did not "
                                     "show in the chat listing within 3 minutes.")
            assert alarm["actions"] == ["retry", "skip", "later"]
            assert alarm["check"] == {"fire": second_id}
        with when("the owner picks Skip and the worker ends late"):
            home.step_from_mod("alarm", "act", alarm["id"], "skip")
            wait_until_ended(second_worker)
            take(home, hub.session)
        with then("the job is skipped, its alarm is gone and the late worker changed nothing"):
            assert fire(home, second_id)["state"] == "skipped"
            assert alarms(home) == []
            assert event in second_id
    finally:
        dummy.terminate()
        dummy.wait(timeout=10)


def test_parallel_takes_a_crash_and_a_refused_send_never_send_twice_or_lose_the_job(home, chats):
    with given("two coordinators HUB and HUB2 and the chat WEB run, with an approved daily job for WEB"):
        hub, others = started(home, chats, "WEB")
        second = chats.start("HUB2", title="HUB", live=True)
        chats.set_listing([chats.row("HUB", pid=hub.pid), chats.row("HUB2", pid=second.pid),
                           chats.row("WEB", pid=others["WEB"].pid)])
        added(home, hub, "Daily check", "WEB", DAILY, "Check the shop orders.")
    with when("eight takes from both coordinators run at once at the slot"):
        at(home, "2026-12-08T09:04:10Z")
        processes = [home.step_from_mod_started("schedule", "take", "--session", session, "--json")
                     for session in [hub.session, second.session] * 4]
        answers = [json.loads(process.communicate(timeout=60)[0]) for process in processes]
    with then("exactly one of them sends the job"):
        sends = [send for answer in answers for send in answer["sends"]]
        assert len(sends) == 1, answers
        fire_id = sends[0]["fire"]
        first_text = sends[0]["text"]
    with when("that coordinator crashes before it saves the result, and its 2-minute lease runs out"):
        at(home, "2026-12-08T09:06:15Z")
        [retry] = take(home, hub.session)["sends"]
    with then("attempt 2 goes out with its own text, and a late answer for attempt 1 changes nothing"):
        assert retry["attempt"] == 2 and retry["text"] != first_text and "attempt 2" in retry["text"]
        home.step_from_mod("schedule", "sent", fire_id, "1", "delivered")
        assert (fire(home, fire_id)["state"], fire(home, fire_id)["attempt"]) == ("taken", 2)
    with when("attempt 2 is refused"):
        home.step_from_mod("schedule", "sent", fire_id, "2", "refused")
    with then("it waits a minute in the record and then goes out as attempt 3, even while the alarm lock is held"):
        at(home, "2026-12-08T09:06:45Z")
        assert take(home, hub.session) == EMPTY_TAKE
        at(home, "2026-12-08T09:07:20Z")
        lock_path = state_file(home, "alarms.lock")
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        with open(lock_path, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            began = time.monotonic()
            [third] = take(home, hub.session)["sends"]
            took = time.monotonic() - began
            fcntl.flock(lock, fcntl.LOCK_UN)
        assert third["attempt"] == 3 and took < 15, took
        home.step_from_mod("schedule", "sent", fire_id, "3", "delivered")
    with when("10 minutes pass with no start mark"):
        at(home, "2026-12-08T09:14:20Z")
        take(home, hub.session)
    with then("a not started warning names the likely causes and no key to press"):
        [alarm] = alarms(home)
        assert (alarm["kind"], alarm["level"]) == ("not_started", "warning")
        assert alarm["text"].startswith("The scheduled job Daily check in WEB has not started after 10 minutes.")
        assert alarm["chat"]["name"] == "WEB" and alarm["actions"] == []
    with when("WEB starts, and 2 hours pass with no done mark"):
        tool_call(home, "schedule", "start", fire_id)
        at(home, "2026-12-08T09:15:00Z")
        take(home, hub.session)
        assert alarms(home) == []
        at(home, "2026-12-08T11:15:30Z")
        take(home, hub.session)
    with then("a not done error shows"):
        [alarm] = alarms(home)
        assert (alarm["kind"], alarm["level"]) == ("not_done", "error")
        assert "started but is not done after 120 minutes" in alarm["text"]
    with when("WEB ends the job as failed"):
        tool_call(home, "schedule", "done", fire_id, "failed", "the login expired")
        take(home, hub.session)
    with then("the failed error carries its line and replaces the not done error"):
        [alarm] = alarms(home)
        assert (alarm["kind"], alarm["level"]) == ("failed", "error")
        assert alarm["text"] == 'The scheduled job Daily check in WEB failed, and its last line was "the login expired".'


def test_missed_slots_run_once_when_recent_are_skipped_when_old_and_wait_for_the_owner_when_dated(home, chats):
    with given("WEB runs, with an approved daily read and an approved Monday report that has a deadline"):
        hub, _ = started(home, chats, "WEB")
        daily = added(home, hub, "Daily read", "WEB", DAILY, "Read the new followers.")
        report = added(home, hub, "Monday report", "WEB", MONDAYS, "Send the Monday report.",
                       "--deadline", "before the 9:30 standup")
    with when("the machine sleeps through Tuesday and wakes on Wednesday at 14:00"):
        at(home, "2026-12-09T13:00:00Z")
        sends = take(home, hub.session)["sends"]
    with then("the two missed daily slots fold into one late run of the newest"):
        [send] = sends
        assert send["fire"] == f"{daily}-202612090904"
        assert list(fires(home)) == [send["fire"]]
        home.step_from_mod("schedule", "sent", send["fire"], "1", "delivered")
        tool_call(home, "schedule", "start", send["fire"])
        tool_call(home, "schedule", "done", send["fire"], "ok", "read")
    with when("it sleeps again and wakes on Monday 14 December at 11:00, after the report's 8:47 slot"):
        at(home, "2026-12-14T10:00:00Z")
        sends = take(home, hub.session)["sends"]
        take(home, hub.session)
    with then("the daily read runs, and the dated report waits for the owner, told once and never run"):
        assert [send["fire"] for send in sends] == [f"{daily}-202612140904"]
        report_fire = f"{report}-202612140747"
        assert fire(home, report_fire)["state"] == "decision"
        [note] = notes_to_coordinator(home)
        assert note["title"] == "A scheduled job needs the owner's decision"
        assert "missed the job Monday report for WEB at Mon 14 Dec 08:47" in note["body"]
        assert "(before the 9:30 standup)" in note["body"]
        assert f"schedule decide {report_fire} run" in note["body"]
        [alarm] = alarm_of(home, "missed_dated")
        assert alarm["level"] == "blocked"
        assert alarm["actions"] == ["run_now", "skip", "later"]
        assert alarm["check"] == {"fire": report_fire}
    with when("the coordinator relays the owner's answer to run it"):
        tool_call(home, "schedule", "decide", report_fire, "run")
        sends = take(home, hub.session)["sends"]
    with then("the report goes out once, and its alarm is gone"):
        assert [(send["fire"], send["attempt"]) for send in sends] == [(report_fire, 1)]
        assert alarm_of(home, "missed_dated") == []
    with when("the daily read and the report finish, and the machine wakes on Thursday at 09:00"):
        for fire_id in (f"{daily}-202612140904", report_fire):
            home.step_from_mod("schedule", "sent", fire_id, "1", "delivered")
            tool_call(home, "schedule", "start", fire_id)
            tool_call(home, "schedule", "done", fire_id, "ok", "done")
        at(home, "2026-12-17T08:00:00Z")
        sends = take(home, hub.session)["sends"]
    with then("Wednesday's slot, missed by almost 23 hours, is skipped and told once, and nothing is sent"):
        assert sends == []
        assert fire(home, f"{daily}-202612160904")["state"] == "skipped"
        [alarm] = alarm_of(home, "skipped")
        assert alarm["level"] == "warning"
        assert alarm["text"] == ("The scheduled job Daily read in WEB missed its time Wed 16 Dec 10:04 by more "
                                 "than 12 hours, so it was skipped.")
    with and_("a day later Wednesday's skipped warning has ended, and Thursday's missed slot has its own"):
        at(home, "2026-12-18T08:30:00Z")
        take(home, hub.session)
        [alarm] = alarm_of(home, "skipped")
        assert alarm["check"] == {"fire": f"{daily}-202612170904"}


def test_a_paused_job_sends_nothing_and_a_resumed_one_never_runs_the_slots_it_slept_through(home, chats):
    with given("INSTA runs with the approved daily read, on Monday evening"):
        hub, others = started(home, chats, "INSTA")
        daily = added(home, hub, "Daily read", "INSTA", DAILY, "Read the new followers.")
    with when("a chat pauses the job from its own tool call"):
        paused = tool_call(home, "schedule", "pause", daily)
    with then("the job is marked paused and the list says so"):
        assert f"The job {daily} is paused" in paused.stdout
        [row] = json.loads(tool_call(home, "schedule", "list").stdout)
        assert row["paused"] is True
    with and_("Tuesday's and Wednesday's slots pass with nothing sent, nothing claimed and no alarm"):
        at(home, "2026-12-08T09:04:20Z")
        assert take(home, hub.session) == EMPTY_TAKE
        at(home, "2026-12-09T09:30:00Z")
        assert take(home, hub.session) == EMPTY_TAKE
        assert fires(home) == {}
        assert alarms(home) == []
    with when("the chat resumes the job on Wednesday at 10:30, inside the catch-up window of that morning's slot"):
        resumed = tool_call(home, "schedule", "pause", daily, "--off")
        sends = take(home, hub.session)["sends"]
    with then("the job runs again, and the slot it slept through stays unrun"):
        assert f"The job {daily} runs again" in resumed.stdout
        assert json.loads(tool_call(home, "schedule", "list").stdout)[0]["paused"] is False
        assert sends == [] and fires(home) == {}
    with and_("Thursday's slot goes out once"):
        at(home, "2026-12-10T09:04:20Z")
        [send] = take(home, hub.session)["sends"]
        assert send["fire"] == f"{daily}-202612100904"
        assert send["session"] == others["INSTA"].session
    with and_("pausing a job that does not exist is refused"):
        missing = tool_call(home, "schedule", "pause", "no-such-job", check=False)
        assert missing.returncode == 1
        assert "hub's schedule has no job no-such-job." in missing.stderr


def test_pausing_a_job_also_holds_its_run_that_waits_to_go_out(home, chats):
    with given("INSTA runs with the approved daily read, and Tuesday's send was refused, so it waits to retry"):
        hub, _ = started(home, chats, "INSTA")
        daily = added(home, hub, "Daily read", "INSTA", DAILY, "Read the new followers.")
        at(home, "2026-12-08T09:04:20Z")
        [send] = take(home, hub.session)["sends"]
        home.step_from_mod("schedule", "sent", send["fire"], "1", "refused")
    with when("a chat pauses the job, and the retry time and the start limit pass"):
        tool_call(home, "schedule", "pause", daily)
        at(home, "2026-12-08T09:06:00Z")
        retry = take(home, hub.session)
        at(home, "2026-12-08T09:30:00Z")
        later = take(home, hub.session)
    with then("the waiting run never goes out, is skipped for the owner, and raises no warning"):
        assert retry == EMPTY_TAKE and later == EMPTY_TAKE
        record = fire(home, send["fire"])
        assert (record["state"], record["reason"]) == ("skipped", "paused")
        assert alarms(home) == []
    with when("the job runs again and Wednesday's slot comes"):
        tool_call(home, "schedule", "pause", daily, "--off")
        at(home, "2026-12-09T09:04:20Z")
        [send] = take(home, hub.session)["sends"]
    with then("only Wednesday's run goes out"):
        assert send["fire"] == f"{daily}-202612090904" and send["attempt"] == 1


def test_a_job_the_owner_could_not_read_whole_in_the_dialog_is_never_proposed(home, chats):
    with given("the coordinator HUB and INSTA run"):
        hub, _ = started(home, chats, "INSTA")

    def add(title, work):
        return tool_call(home, "schedule", "add", "--title", title, "--target", "INSTA", "--cron", DAILY,
                         "--work", work, check=False)
    with when("a chat adds jobs with an empty title, a blank title, empty work, and a title or work too long"):
        refused = {
            "empty title": add("", "Read the new followers."),
            "blank title": add(" \n\t", "Read the new followers."),
            "empty work": add("Daily read", ""),
            "blank work": add("Daily read", "   "),
            "long title": add("T" * 81, "Read the new followers."),
            "long work": add("Daily read", "w" * 1001),
        }
    with then("each one is refused with the reason, and no job is proposed"):
        assert {name: process.returncode for name, process in refused.items()} == dict.fromkeys(refused, 1)
        assert "needs a title" in refused["empty title"].stderr
        assert "needs work to send" in refused["blank work"].stderr
        assert "80 characters" in refused["long title"].stderr
        assert "1000 characters" in refused["long work"].stderr
        assert events(home) == []
    with when("a chat adds a job whose title and work hold line breaks and an escape code, at the longest allowed"):
        add("Daily\nread\x1b" + "T" * 70, "Read the\nnew followers.\u200f" + "w" * 977)
    with then("the dialog shows the title and the work as single clean lines"):
        dialog = take(home, hub.session)["dialog"]
        [event] = events(home)
        assert event["title"] == "Daily read" + "T" * 70
        assert event["work"] == "Read the new followers." + "w" * 977
        assert "\n" not in dialog["text"] and "\x1b" not in dialog["text"]


def test_a_broken_job_file_or_runs_line_never_stops_the_schedule_or_hides_the_other_runs(home, chats):
    with given("INSTA runs with the approved daily read, and Tuesday's run went out"):
        hub, others = started(home, chats, "INSTA")
        daily = added(home, hub, "Daily read", "INSTA", DAILY, "Read the new followers.")
        at(home, "2026-12-08T09:04:20Z")
        [send] = take(home, hub.session)["sends"]
        home.step_from_mod("schedule", "sent", send["fire"], "1", "delivered")
    with and_("a job file is not JSON, one is a list, one lacks its fields, and the runs file ends in a cut line "
              "and holds a run without its fields"):
        folder = state_file(home, "schedule", "events")
        for name, text in {"broken-0001.json": "{not json", "list-0002.json": "[1, 2]",
                           "bare-0003.json": '{"id": "bare-0003", "proposed": true}'}.items():
            with open(os.path.join(folder, name), "w") as handle:
                handle.write(text)
        with open(state_file(home, "schedule", "fires.jsonl"), "a") as handle:
            handle.write('{"id": "orphan-202612080904"}\n{"id": "half-written", "eve')
    with when("the coordinator takes, the list is read and INSTA runs its start mark"):
        answer = home.step_from_mod("schedule", "take", "--session", hub.session, "--json", check=False)
        listing = tool_call(home, "schedule", "list", check=False)
        start = tool_call(home, "schedule", "start", send["fire"], check=False)
    with then("take, list and start still work on the good records"):
        assert answer.returncode == 0, answer.stderr
        assert json.loads(answer.stdout) == EMPTY_TAKE
        assert listing.returncode == 0, listing.stderr
        assert [row["id"] for row in json.loads(listing.stdout)] == [daily]
        assert start.returncode == 0 and f"Scheduled job {send['fire']} started." in start.stdout
    with and_("the start mark written after the cut line reads back, and the next day's run goes out"):
        tool_call(home, "schedule", "done", send["fire"], "ok", "read")
        assert "already started" in tool_call(home, "schedule", "start", send["fire"]).stdout
        at(home, "2026-12-09T09:04:20Z")
        [next_send] = take(home, hub.session)["sends"]
        assert next_send["fire"] == f"{daily}-202612090904"


# the alarm store, which the schedule writes and the alarm widget reads

def alarm_store(home, code):
    """Run code against lib/hub/alarms.py in the test HOME. It prints one JSON value."""
    prelude = ("import json, sys; sys.path.insert(0, sys.argv[1]); from hub import alarms\n")
    process = home.run([sys.executable, "-I", "-c", prelude + code, os.path.join(home.plugin, "lib")], check=False)
    return process


def listed_alarms(home):
    return json.loads(alarm_store(home, "print(json.dumps(alarms.open_alarms()))").stdout)


def stored_alarms(home):
    return json.load(open(state_file(home, "alarms", "alarms.json")))["alarms"]


def test_alarm_buttons_come_only_from_each_sources_fixed_list_with_the_stores_own_labels(home):
    with given("hub is installed"):
        home.install()
        home.env.update(HUB_TEST_NOW="2026-12-08T09:00:00Z")
    with when("a producer raises a blocked alarm with two known button keys"):
        raised = alarm_store(home, (
            "alarms.raise_alarm('schedule:a:1', 'schedule', 'unreachable', 'blocked', 'DOCS is gone',"
            " chat={'name': 'DOCS', 'session': None}, actions=['retry', 'skip'], subject='a-1')\n"
            "print(json.dumps(alarms.open_alarms()))"))
    with then("the store writes each label itself, adds Later, and every button only names its alarm and action "
              "and prints nothing"):
        assert raised.returncode == 0, raised.stderr
        [alarm] = json.loads(raised.stdout)
        assert alarm["actions"] == ["retry", "skip", "later"]
        assert alarm["check"] == {"fire": "a-1"}
        assert alarm["buttons"] == [
            {"action": "retry", "label": "Try again", "args": ["alarm", "act", "schedule:a:1", "retry"], "prints": False},
            {"action": "skip", "label": "Skip", "args": ["alarm", "act", "schedule:a:1", "skip"], "prints": False},
            {"action": "later", "label": "Later", "args": ["alarm", "act", "schedule:a:1", "later"], "prints": False}]
    with and_("each action runs the step the store's own table lists for it"):
        steps = alarm_store(home, (
            "found = []\n"
            "for action in ('retry', 'skip', 'later'):\n"
            "    alarms.act('schedule:a:1', action, run=found.append)\n"
            "print(json.dumps(found))"))
        assert json.loads(steps.stdout) == [["schedule", "decide", "a-1", "run"],
                                            ["schedule", "decide", "a-1", "skip"],
                                            ["alarm", "later", "schedule:a:1"]], steps.stderr
    with when("a producer tries its own label and command, an unknown key, Later itself, a third button, "
              "or an odd subject"):
        attempts = [
            "actions=[{'label': 'Run', 'args': ['rm', '-rf', '/']}], subject='a-1'",
            "actions=['delete'], subject='a-1'",
            "actions=['later'], subject='a-1'",
            "actions=['retry', 'skip', 'retry'], subject='a-1'",
            "actions=['retry', 'skip', 'run_now'], subject='a-1'",
            "actions=['skip'], subject='a-1; rm -rf /'",
            "actions=['skip']",
        ]
        results = [alarm_store(home, f"alarms.raise_alarm('schedule:b', 'schedule', 'x', 'warning', 'b', {extra})")
                   for extra in attempts]
        other_source = alarm_store(home, "alarms.raise_alarm('mail:c', 'mail', 'x', 'warning', 'c', actions=['skip'],"
                                         " subject='c')")
    with then("each raise is refused and nothing new is stored"):
        assert all(result.returncode != 0 and "Refused" in result.stderr for result in [*results, other_source])
        assert [alarm["id"] for alarm in listed_alarms(home)] == ["schedule:a:1"]
    with when("a warning, an error and a second blocked alarm come in"):
        alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w')")
        alarm_store(home, "alarms.raise_alarm('e', 'schedule', 'failed', 'error', 'e')")
        home.env["HUB_TEST_NOW"] = "2026-12-08T09:01:00Z"
        alarm_store(home, "alarms.raise_alarm('b2', 'schedule', 'missed_dated', 'blocked', 'b2')")
        listed = listed_alarms(home)
    with then("the list shows blocked first, newest first, then error, then warning"):
        assert [alarm["id"] for alarm in listed] == ["b2", "schedule:a:1", "e", "w"]
    with and_("every stored alarm has an end time, a day after its raise when the producer named none"):
        ends = {alarm["id"]: alarm["ends_at"] for alarm in stored_alarms(home)}
        assert ends == {"schedule:a:1": "2026-12-09T09:00:00Z", "w": "2026-12-09T09:00:00Z",
                        "e": "2026-12-09T09:00:00Z", "b2": "2026-12-09T09:01:00Z"}
    with when("one alarm is cleared by id and the rest of its source by prefix"):
        alarm_store(home, "alarms.clear_alarm('b2')")
        alarm_store(home, "alarms.clear_source('schedule', id_prefix='schedule:')")
    with then("only the alarms outside that prefix are left"):
        assert [alarm["id"] for alarm in listed_alarms(home)] == ["e", "w"]


def test_an_unchanged_raise_and_a_read_never_write_the_alarm_file(home):
    with given("one warning that ends at 10:00 is stored"):
        home.install()
        home.env.update(HUB_TEST_NOW="2026-12-08T09:00:00Z")
        stored = alarm_store(home, "print(alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w',"
                                   " ends_at=1796724000))")
        assert stored.stdout.strip() == "True", stored.stderr
        path = state_file(home, "alarms", "alarms.json")
        before = (os.stat(path).st_mtime_ns, open(path).read())
    with when("the same alarm is raised again a minute later"):
        home.env["HUB_TEST_NOW"] = "2026-12-08T09:01:00Z"
        again = alarm_store(home, "print(alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w',"
                                  " ends_at=1796724000))")
    with then("the store writes nothing"):
        assert again.stdout.strip() == "False"
        assert (os.stat(path).st_mtime_ns, open(path).read()) == before
    with when("the list is read after the alarm has ended"):
        home.env["HUB_TEST_NOW"] = "2026-12-08T10:30:00Z"
        listed = alarm_store(home, "print(json.dumps(alarms.open_alarms()))")
    with then("the ended alarm is left out, and the file is still untouched"):
        assert json.loads(listed.stdout) == []
        assert (os.stat(path).st_mtime_ns, open(path).read()) == before
    with and_("a raise at a worse level does write"):
        worse = alarm_store(home, "print(alarms.raise_alarm('w', 'schedule', 'skipped', 'error', 'w'))")
        assert worse.stdout.strip() == "True"
    with and_("a raise with no end time keeps the end the alarm already has, so it writes nothing either"):
        before = (os.stat(path).st_mtime_ns, open(path).read())
        home.env["HUB_TEST_NOW"] = "2026-12-08T10:31:00Z"
        kept = alarm_store(home, "print(alarms.raise_alarm('w', 'schedule', 'skipped', 'error', 'w'))")
        assert kept.stdout.strip() == "False"
        assert (os.stat(path).st_mtime_ns, open(path).read()) == before


def test_a_held_alarm_lock_times_out_instead_of_waiting_forever(home):
    with given("hub is installed and another process holds the alarm lock"):
        home.install()
        home.env.update(HUB_TEST_NOW="2026-12-08T09:00:00Z")
        lock_path = state_file(home, "alarms.lock")
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        lock = open(lock_path, "a")
        fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        with when("a producer raises an alarm"):
            began = time.monotonic()
            result = alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w')")
            took = time.monotonic() - began
        with then("the raise gives up after the store's 2 seconds with a timeout"):
            assert result.returncode != 0 and "TimeoutError" in result.stderr
            assert "for 2 s" in result.stderr, result.stderr
            assert took < 15, took
        with when("the owner presses a button while the lock is still held"):
            pressed = home.step_from_mod("alarm", "dismiss", "w", check=False)
        with then("the step says so in one line and exits"):
            assert pressed.returncode != 0
            assert pressed.stderr.strip().count("\n") == 0 and "alarm" in pressed.stderr, pressed.stderr
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def test_later_hides_a_blocked_alarm_for_four_hours_and_only_a_blocked_one(home):
    with given("one blocked alarm is stored at 09:00"):
        home.install()
        home.env.update(HUB_TEST_NOW="2026-12-08T09:00:00Z")
        alarm_store(home, "alarms.raise_alarm('b', 'schedule', 'missed_dated', 'blocked', 'b',"
                          " actions=['run_now', 'skip'], subject='f-1')")
    with when("the owner presses Later, whose button the mod runs as it is"):
        [later] = [button for button in listed_alarms(home)[0]["buttons"] if button["action"] == "later"]
        pressed = home.step_from_mod(*later["args"], check=False)
    with then("act let go of the alarm lock before its step took it, so the press worked"):
        assert pressed.returncode == 0, pressed.stderr
        assert stored_alarms(home)[0]["later_until"] == "2026-12-08T13:00:00Z"
    with and_("the alarm is hidden for four hours and shows again after them"):
        home.env["HUB_TEST_NOW"] = "2026-12-08T12:59:00Z"
        assert listed_alarms(home) == []
        home.env["HUB_TEST_NOW"] = "2026-12-08T13:00:01Z"
        assert [alarm["id"] for alarm in listed_alarms(home)] == ["b"]
    with and_("a blocked alarm can not be dismissed, only put off"):
        refused = home.step_from_mod("alarm", "dismiss", "b", check=False)
        assert refused.returncode != 0 and "blocked" in refused.stderr
        assert [alarm["id"] for alarm in listed_alarms(home)] == ["b"]
    with and_("Later is refused for an alarm that is not blocked, which dismiss hides instead"):
        alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w')")
        refused = home.step_from_mod("alarm", "later", "w", check=False)
        assert refused.returncode != 0
        home.step_from_mod("alarm", "dismiss", "w")
        assert [alarm["id"] for alarm in listed_alarms(home)] == ["b"]
    with when("the same warning is raised again, then again at a worse level"):
        alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w')")
        hidden = [alarm["id"] for alarm in listed_alarms(home)]
        alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'error', 'w')")
    with then("the dismissed alarm stays hidden until it gets worse"):
        assert hidden == ["b"]
        assert [alarm["id"] for alarm in listed_alarms(home)] == ["b", "w"]


def test_a_forged_button_runs_nothing_and_act_runs_its_step_only_after_letting_go_of_the_lock(home):
    with given("a blocked alarm with Try again and Skip is stored"):
        home.install()
        home.env.update(HUB_TEST_NOW="2026-12-08T09:00:00Z")
        alarm_store(home, "alarms.raise_alarm('schedule:a:1', 'schedule', 'unreachable', 'blocked', 'gone',"
                          " actions=['retry', 'skip'], subject='a-1')")
    with when("someone edits the file by hand: a new action, and a command in the subject"):
        path = state_file(home, "alarms", "alarms.json")
        data = json.load(open(path))
        data["alarms"][0]["actions"].append("rm")
        data["alarms"].append(dict(data["alarms"][0], id="schedule:a:2", check={"fire": "a-2; rm -rf /"}))
        home.write_json(path, data)
        forged = home.step_from_mod("alarm", "act", "schedule:a:1", "rm", check=False)
        odd_subject = home.step_from_mod("alarm", "act", "schedule:a:2", "retry", check=False)
        not_offered = alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w')\n"
                                        "alarms.act('w', 'skip', run=print)")
    with then("each press is refused before any step runs"):
        assert forged.returncode != 0 and "Refused" in forged.stderr, forged.stderr
        assert odd_subject.returncode != 0 and "Refused" in odd_subject.stderr, odd_subject.stderr
        assert not_offered.returncode != 0 and "Refused" in not_offered.stderr and not_offered.stdout == ""
    with when("a real action runs its step"):
        pressed = alarm_store(home, (
            "from hub import files\n"
            "def step(args):\n"
            "    with files.locked('alarms.lock', wait=0):\n"
            "        print(json.dumps(args))\n"
            "alarms.act('schedule:a:1', 'retry', run=step)"))
    with then("the step could take the alarm lock, so act had let go of it"):
        assert pressed.returncode == 0, pressed.stderr
        assert json.loads(pressed.stdout) == ["schedule", "decide", "a-1", "run"]


def test_a_broken_alarm_file_is_kept_aside_reset_and_named_in_one_error_alarm(home):
    with given("the alarm file holds something that is not an alarm list"):
        home.install()
        home.env.update(HUB_TEST_NOW="2026-12-08T09:00:00Z")
        path = state_file(home, "alarms", "alarms.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write('{"version": 1, "alarms": [{"id": "half"')
        before = os.stat(path).st_mtime_ns
    with when("a chat reads the alarms"):
        listed = listed_alarms(home)
    with then("it sees one error row about the file, and the read changed nothing"):
        assert [(alarm["level"], alarm["kind"]) for alarm in listed] == [("error", "unreadable")]
        assert os.stat(path).st_mtime_ns == before
    with when("a producer raises an alarm"):
        raised = alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w')")
    with then("the broken file is copied aside, the store starts over, and one error alarm names the copy"):
        assert raised.returncode == 0, raised.stderr
        copy = state_file(home, "alarms", "alarms.json.broken-20261208T090000Z")
        assert open(copy).read() == '{"version": 1, "alarms": [{"id": "half"'
        listed = listed_alarms(home)
        assert [(alarm["id"], alarm["level"]) for alarm in listed] == [("alarms:broken", "error"), ("w", "warning")]
        assert "alarms.json.broken-20261208T090000Z" in listed[0]["text"]
    with and_("a list of the wrong shape counts as broken too, and still gives one error alarm"):
        home.write_json(path, {"version": 1, "alarms": [{"id": "x", "level": "loud"}]})
        home.env["HUB_TEST_NOW"] = "2026-12-08T09:05:00Z"
        alarm_store(home, "alarms.raise_alarm('w', 'schedule', 'skipped', 'warning', 'w')")
        assert os.path.exists(state_file(home, "alarms", "alarms.json.broken-20261208T090500Z"))
        assert [alarm["id"] for alarm in listed_alarms(home)] == ["alarms:broken", "w"]


def test_alarms_go_when_their_source_part_is_off_or_their_run_is_gone(home):
    with given("two schedule alarms are stored"):
        home.install()
        home.env.update(HUB_TEST_NOW="2026-12-08T09:00:00Z")
        alarm_store(home, "alarms.raise_alarm('schedule:a:1', 'schedule', 'failed', 'error', 'a',"
                          " actions=['retry'], subject='a-1')")
        alarm_store(home, "alarms.raise_alarm('schedule:b:1', 'schedule', 'failed', 'error', 'b',"
                          " actions=['retry'], subject='b-1')")
    with when("the schedule's check says the run of one of them is gone"):
        gone = alarm_store(home, (
            "alarms.SOURCES['schedule'] = dict(alarms.SOURCES['schedule'],"
            " gone=lambda check: check.get('fire') == 'b-1')\n"
            "print(json.dumps([alarm['id'] for alarm in alarms.open_alarms()]))\n"
            "alarms.clear_alarm('nothing')"))
    with then("the read leaves it out, and the next write drops it from the file"):
        assert json.loads(gone.stdout) == ["schedule:a:1"], gone.stderr
        assert [alarm["id"] for alarm in stored_alarms(home)] == ["schedule:a:1"]
    with when("the owner turns the schedule's part off"):
        home.step_from_mod("off", "coordinator")
        listed = listed_alarms(home)
    with then("its alarms leave every chat's view at once, and the file only at the next write"):
        assert listed == []
        assert [alarm["id"] for alarm in stored_alarms(home)] == ["schedule:a:1"]
        alarm_store(home, "alarms.clear_alarm('nothing')")
        assert stored_alarms(home) == []
    with and_("a raise for a source that is off stores nothing"):
        again = alarm_store(home, "print(alarms.raise_alarm('schedule:c:1', 'schedule', 'failed', 'error', 'c'))")
        assert again.stdout.strip() == "False", again.stderr
        assert stored_alarms(home) == []

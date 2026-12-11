"""Schedule and alarm waits (one board for everything).

Two other things wait on the user besides the chats' rows. A scheduled job that a chat proposed waits for the
user's Add or Skip in the coordinator's dialog, and a blocked alarm waits on the band's alarm row. The board shows
each proposed job as a read-only waiting row on the band, on /hub board and in `board --json`, which the
coordinator's status reads. Only the Add or Skip click ends that row, so `board task` refuses to answer, drop,
reopen or put it off. Blocked alarms stay on the alarm row, and /hub board adds one line that counts them. Chats are
real stand-in processes, and the clocks are HUB_NOW and HUB_TEST_NOW.
"""
import json
import os
import sys

from conftest import PLUGIN
from steps import and_, given, then, when
from test_alarm_widget import block, raise_alarm
from test_schedule import MONDAY_EVENING, ZONE, chats, events, take, tool_call, utc  # noqa: F401  (chats is a fixture)

DAILY = "4 10 * * *"
WEEKLY = "30 8 * * 1"
REFUSED = ('"{name}" is a scheduled job that waits for the user, and only the Add or Skip click in its dialog in '
           "the coordinator chat ends it, so this call changed nothing.")
COUNT_LINE = "{count} blocked alarms wait on the user on the band's alarm row."


def set_up(home, chats):
    """hub with the coordinator HUB, its schedule and the chat board on, and the chat INSTA, on Monday evening."""
    home.install()
    home.env.update(TZ=ZONE, HUB_TEST_NOW=MONDAY_EVENING, HUB_NOW=str(utc(MONDAY_EVENING)))
    home.step("on", "coordinator")
    home.step("on", "coordinator.schedule")
    home.step("on", "chat_board")
    hub = chats.start("HUB", title="HUB", live=True, commands=True)
    insta = chats.start("INSTA", title="INSTA", live=True, commands=True)
    chats.set_listing([chats.row("HUB", pid=hub.pid), chats.row("INSTA", pid=insta.pid)])
    return hub, insta


def in_chat(home, chat, *args, check=True):
    """A hub step as the chat's own child, the way `board task` runs in a chat."""
    code, out, err = chat.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", f"HUB_TEST_NOW={home.env['HUB_TEST_NOW']}",
                               f"TZ={ZONE}", sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), *args])
    if check:
        assert code == 0, out + err
    return (code, out, err) if not check else out


def band_rows(home, chat):
    """The band's task rows as the chat's band reads them, or [] when it shows none."""
    tasks = json.loads(in_chat(home, chat, "screen", "--json"))["board"]["tasks"]
    return [(row["line"], row["state"]) for row in (tasks or {}).get("rows", [])]


def board_json(home):
    return json.loads(home.step("board", "--json").stdout)


def waiting_column(home):
    data = json.loads(home.step("board", "tasks", "--json").stdout)
    return next(column["tasks"] for column in data["columns"] if column["state"] == "needs_you")


def proposed(home, title, cron, work):
    """A job a chat proposes from its own tool call. Returns its id."""
    tool_call(home, "schedule", "add", "--title", title, "--target", "INSTA", "--cron", cron, "--work", work)
    return next(event["id"] for event in events(home) if event["title"] == title)


def job(home, job_id):
    """One job's file as the schedule stored it. The folder also holds broken files, which events() can not read."""
    with open(os.path.join(home.state, "schedule", "events", job_id + ".json"), encoding="utf-8") as handle:
        return json.load(handle)


def row_line(title):
    return f"add the scheduled job {title} (Add or Skip in its dialog)"


def test_a_job_that_waits_for_the_users_add_is_a_waiting_row_that_only_add_or_skip_ends(home, chats):
    with given("HUB and INSTA run, and INSTA has a question of its own that waits on the user"):
        hub, insta = set_up(home, chats)
        in_chat(home, insta, "board", "task", "ask", "deck order", "--question", "Which deck goes first?",
                "--option", "swap it", "the new deck opens", "--option", "keep it", "no change")
    with when("a chat proposes two jobs, and the schedule folder also holds a broken file and a list"):
        daily = proposed(home, "Daily unfollower read", DAILY, "Run the daily unfollower read.")
        weekly = proposed(home, "Weekly report", WEEKLY, "Write the weekly report.")
        folder = os.path.join(home.state, "schedule", "events")
        with open(os.path.join(folder, "aaa-broken.json"), "w", encoding="utf-8") as broken:
            broken.write("{not json")
        with open(os.path.join(folder, "aaa-list.json"), "w", encoding="utf-8") as listed:
            listed.write("[1, 2]")
    with then("INSTA's band shows its own question first, then one waiting row per job, oldest first"):
        rows = band_rows(home, insta)
        assert [state for _, state in rows] == ["needs_you", "needs_you", "needs_you"]
        assert "deck order" in rows[0][0]
        assert row_line("Daily unfollower read") in rows[1][0] and " · INSTA · waits on you" in rows[1][0]
        assert row_line("Weekly report") in rows[2][0]
    with and_("/hub board and /hub board tasks list both jobs, and board tasks counts them as waiting"):
        shown = home.step("board", "--plain").stdout
        assert row_line("Daily unfollower read") in shown and row_line("Weekly report") in shown
        listed = home.step("board", "tasks", "--plain").stdout
        assert "needs you 3\n" in listed
        assert row_line("Weekly report") in listed
    with and_("board --json, which the coordinator's status reads, carries them as read-only rows from the schedule"):
        waiting = waiting_column(home)
        jobs = [task for task in waiting if task["from"] == "schedule"]
        assert [(task["job"], task["chat"], task["text"]) for task in jobs] == [
            (daily, "INSTA", row_line("Daily unfollower read")), (weekly, "INSTA", row_line("Weekly report"))]
        assert [row["job"] for row in board_json(home)["schedule"]] == [daily, weekly]
    with and_("the coordinator's instructions say only the Add or Skip click ends such a row"):
        with open(os.path.join(PLUGIN, "parts", "coordinator", "skill", "SKILL.md"), encoding="utf-8") as handle:
            skill = handle.read()
        assert "Add or Skip" in skill and "alarms_blocked" in skill

    with when("the coordinator tries to answer, drop, reopen and put off the daily job by its name"):
        tries = [("answer", "Daily unfollower read", "yes"), ("drop", "daily unfollower read"),
                 ("reopen", "Daily unfollower read"), ("defer", "Daily unfollower read", "--until", "2026-12-09"),
                 ("answer", "Daily unfollower read", "yes", "--chat", "INSTA")]
        results = [in_chat(home, hub, "board", "task", *words, check=False) for words in tries]
    with then("each call is refused with the way to end it, and the job and the ledgers did not change"):
        for code, out, err in results:
            assert code == 1 and out == ""
            assert err.strip() == REFUSED.format(name="Daily unfollower read")
        assert [job(home, daily)["proposed"], job(home, weekly)["proposed"]] == [True, True]
        assert len(waiting_column(home)) == 3
    with and_("INSTA's own question is still answered by its name"):
        forward = in_chat(home, hub, "board", "task", "answer", "deck order", "swap it")
        assert "deck order" in forward
        assert [line for line, _ in band_rows(home, insta)] == [line for line, _ in rows[1:]]

    with when("the band is open and the owner clicks Add on the daily job in the coordinator's dialog"):
        assert take(home, hub.session)["dialog"]["id"] == daily
        home.step_from_mod("schedule", "pick", daily, "Add")
    with then("the next band read drops the daily row and keeps the weekly one"):
        rows = band_rows(home, insta)
        assert len(rows) == 1 and row_line("Weekly report") in rows[0][0]
        assert [task["job"] for task in waiting_column(home) if task["from"] == "schedule"] == [weekly]
    with and_("a call on the added job now finds no row of that name"):
        code, _, err = in_chat(home, hub, "board", "task", "answer", "Daily unfollower read", "yes", check=False)
        assert code == 1 and "scheduled job" not in err

    with when("the schedule part is switched off"):
        home.step("off", "coordinator.schedule")
    with then("the weekly job leaves the band and the board, since no dialog could end it, and is no longer refused"):
        assert band_rows(home, insta) == []
        assert board_json(home)["schedule"] == []
        code, _, err = in_chat(home, hub, "board", "task", "drop", "Weekly report", check=False)
        assert code == 1 and "scheduled job" not in err
    with when("the schedule part is on again and the owner clicks Skip on the weekly job"):
        home.step("on", "coordinator.schedule")
        assert row_line("Weekly report") in band_rows(home, insta)[0][0]
        home.step_from_mod("schedule", "pick", weekly, "Do not add")
    with then("no job waits, so the band, the board and the waiting column are empty"):
        assert band_rows(home, insta) == []
        assert board_json(home)["schedule"] == []
        assert waiting_column(home) == []
        assert "scheduled job" not in home.step("board", "--plain").stdout


def test_blocked_alarms_stay_on_the_alarm_row_and_the_board_adds_one_count_line(home, chats):
    with given("HUB and INSTA run, and no alarm is open"):
        hub, insta = set_up(home, chats)
    with then("the board has no count line, and board --json counts no blocked alarm"):
        assert "blocked alarms" not in home.step("board", "--plain").stdout
        assert "blocked alarms" not in home.step("board", "tasks", "--plain").stdout
        assert board_json(home)["alarms_blocked"] == 0
    with when("the coordinator raises two blocked alarms and one error"):
        for name in ("first", "second"):
            raise_alarm(home, alarm_id=f"coordinator:{name}-blocked", source="coordinator", kind="waits",
                        level="blocked", text=f"The {name} blocked alarm")
        raise_alarm(home, alarm_id="coordinator:an-error", source="coordinator", kind="broke", level="error",
                    text="An error alarm")
    with then("both blocked alarms stay on the band's alarm row, and none becomes a task row"):
        assert [row["level"] for row in block(home)["rows"]] == ["blocked", "blocked", "error"]
        assert not any("alarm" in line for line, _ in band_rows(home, insta))
    with and_("/hub board, /hub board tasks and board --json count the two blocked alarms only"):
        assert COUNT_LINE.format(count=2) in home.step("board", "--plain").stdout.splitlines()
        assert COUNT_LINE.format(count=2) in home.step("board", "tasks", "--plain").stdout.splitlines()
        assert board_json(home)["alarms_blocked"] == 2
        assert json.loads(home.step("board", "tasks", "--json").stdout)["alarms_blocked"] == 2
    with when("the owner puts the first one off with Later"):
        home.step_from_mod("alarm", "act", "coordinator:first-blocked", "later")
    with then("the count drops to one"):
        assert COUNT_LINE.format(count=1) in home.step("board", "--plain").stdout.splitlines()
        assert board_json(home)["alarms_blocked"] == 1
    with when("the alarm file breaks"):
        with open(os.path.join(home.state, "alarms", "alarms.json"), "w", encoding="utf-8") as broken:
            broken.write("{not json")
    with then("the board still loads, counts no blocked alarm and shows no count line"):
        assert board_json(home)["alarms_blocked"] == 0
        assert "blocked alarms" not in home.step("board", "--plain").stdout

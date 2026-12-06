"""The board's 7-day close (chat_board.tasks.auto_close).

A board task that does not change for 7 days closes on its own. It stays in
its chat's ledger and shows as closed, not done. A working task also waits
until its chat has been quiet for 7 days: its card is idle or offline, or it
has no card and its ledger has not changed. The close runs at most once an
hour, on a chat's start or prompt and before the coordinator's sweep. The
owning chat is told once, and the sweep names each closed task once. Chats
are real stand-in processes, and the clock is HUB_NOW.
"""
import json
import os
import sys

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN
from steps import and_, given, then, when

T = 1_800_000_000
HOUR = 3600
DAY = 86400
AUTO_CLOSE = "chat_board.tasks.auto_close"
NOT_DONE = "(closed, not done)"
RULE = "A task that does not change for 7 days closes on its own, and the board then shows it as closed, not done."
SKILL_SENTENCE = "Never count a task as done when the chat board shows it as closed, not done."


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def text(home, part, name, **values):
    template = read(os.path.join(home.plugin, "parts", part, "text", name)).strip()
    return template.replace("{{step}}", "python3 -I " + os.path.join(home.plugin, "lib", "hub_switch.py")) \
        .format(**values)


def at(home, moment):
    home.env["HUB_NOW"] = str(moment)


def in_chat(home, chat, *args):
    """Run a hub step as the chat's own child, at the clock in HUB_NOW, the way `board task` runs in a chat."""
    code, out, err = chat.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), *args])
    assert code == 0, out + err
    return out


def ledger_path(home, name):
    return os.path.join(home.state, "board", "tasks", SESSIONS[name] + ".json")


def tasks_of(home, name):
    return json.loads(read(ledger_path(home, name)))["tasks"]


def task(home, name, words):
    """The chat's open task of that text, else its last row of that text."""
    rows = [row for row in tasks_of(home, name) if row["text"] == words]
    return next((row for row in rows if row["state"] != "done"), rows[-1])


def start_text(home):
    folder = os.path.join(home.state, "slots", "claude_code")
    return "\n".join(read(os.path.join(folder, f"{number}.md")) for number in range(1, 9)
                     if os.path.exists(os.path.join(folder, f"{number}.md")))


def coordinator_on(home):
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    home.step("on", "chat_board")


def test_a_task_nobody_touched_for_a_week_closes_stays_on_record_and_its_chat_hears_it_once(home, chats):
    with given("the coordinator and the chat board are on, LOBBY is the coordinator, and WEB and DOCS run"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY")
        chats.start("WEB", title="WEB")
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
    with and_("DOCS queues \"check the export\", starts \"rerun the sync\" an hour later, and then closes"):
        in_chat(home, docs, "board", "task", "add", "check the export")
        at(home, T + HOUR)
        in_chat(home, docs, "board", "task", "now", "rerun the sync")
        chats.send("DOCS", "SessionEnd", reason="exit")
    with then("the coordinator skill says a closed task never counts as done"):
        skill = read(os.path.join(home.root, ".claude", "skills", "hub-coordinator", "SKILL.md"))
        assert SKILL_SENTENCE in skill
    with when("7 days and 30 minutes after the queue, WEB sends a prompt"):
        at(home, T + 7 * DAY + 30 * 60)
        chats.send("WEB", "UserPromptSubmit", prompt="carry on")
    with then("\"check the export\" is done, marked closed and not told, with its text and from kept"):
        assert task(home, "DOCS", "check the export") == {
            "text": "check the export", "state": "done", "time": T + 7 * DAY + 30 * 60, "from": "hub",
            "closed": "unchanged 7 days", "told": False}
    with and_("\"rerun the sync\" is still working, since DOCS's ledger changed under 7 days ago"):
        assert task(home, "DOCS", "rerun the sync")["state"] == "working"
    with when("the user types in LOBBY"):
        first = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
    with then("the sweep names the closed task of the ended chat, which has no name left, as closed on its own, the due task with when it closes, and the rule"):
        assert text(home, "coordinator", "task_sweep_closed.md", days=7, tasks='a chat "check the export"') in first
        assert 'a chat "rerun the sync" (6d, closes in 30m)' in first
        assert RULE in first
    with when("the user types again, and again after LOBBY is compacted"):
        second = chats.send("LOBBY", "UserPromptSubmit", prompt="and now?").context
        chats.send("LOBBY", "SessionStart", source="compact")
        compacted = chats.send("LOBBY", "UserPromptSubmit", prompt="where were we?").context
    with then("the closed task is never named again, while the due task comes back after the compaction"):
        assert "check the export" not in second and "check the export" not in compacted
        assert 'a chat "rerun the sync"' in compacted
    with when("DOCS starts again"):
        restart = chats.start("DOCS", title="DOCS").context
    with then("its start names the closed task once, says how to start it again, and marks it told"):
        assert text(home, "chat_board", "auto_closed.md", count=1, days=7, tasks='"check the export"') in restart
        assert task(home, "DOCS", "check the export")["told"] is True
    with and_("a second start says nothing about it"):
        assert "check the export" not in chats.start("DOCS", title="DOCS").context
    with then("every board view shows it as closed, not done, and never as plain done"):
        columns = json.loads(home.step("board", "tasks", "--json").stdout)["columns"]
        assert columns[3]["tasks"] == [{"text": "check the export", "chat": "DOCS", "from": "hub",
                                        "closed": "unchanged 7 days"}]
        for view in (("board", "tasks", "--plain"), ("board", "--plain"), ("board", "show", "DOCS", "--plain")):
            shown = home.step(*view).stdout
            assert f"check the export {NOT_DONE}" in shown, view
            assert shown.count("check the export") == shown.count(f"check the export {NOT_DONE}"), view
        listed = in_chat(home, docs, "board", "task", "list", "--session", SESSIONS["DOCS"])
        assert f"check the export {NOT_DONE}" in listed
    with when("25 hours pass"):
        at(home, T + 8 * DAY + 2 * HOUR)
    with then("the done column hides it, and the ledger keeps it"):
        columns = json.loads(home.step("board", "tasks", "--json").stdout)["columns"]
        assert columns[3]["tasks"] == []
        assert task(home, "DOCS", "check the export")["closed"] == "unchanged 7 days"
    with when("DOCS starts \"check the export\" again"):
        in_chat(home, docs, "board", "task", "now", "check the export", "--session", SESSIONS["DOCS"])
    with then("a new working row appears, and the closed row stays as the record"):
        rows = [(row["state"], row.get("closed")) for row in tasks_of(home, "DOCS") if row["text"] == "check the export"]
        assert rows == [("done", "unchanged 7 days"), ("working", None)]


def test_a_working_task_stays_open_while_its_chat_works_or_waits_and_closes_after_7_quiet_days(home, chats):
    with given("the chat board is on, WEB starts \"ship the export\" and is busy"):
        home.install()
        home.step("on", "chat_board")
        at(home, T)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, web, "board", "task", "now", "ship the export")
        chats.send("WEB", "UserPromptSubmit", prompt="ship it")
    with when("8 days later, still busy, DOCS sends a prompt"):
        at(home, T + 8 * DAY)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
    with then("WEB's task stays working"):
        assert task(home, "WEB", "ship the export")["state"] == "working"
    with when("WEB then waits on the user for 8 more days, and DOCS sends a prompt"):
        chats.send("WEB", "PermissionRequest", tool_name="Bash", tool_input={"command": "make"})
        at(home, T + 16 * DAY)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
    with then("WEB's task still stays working"):
        assert task(home, "WEB", "ship the export")["state"] == "working"
    with when("WEB goes idle, and DOCS sends a prompt 6 days and 23 hours later"):
        chats.send("WEB", "Stop")
        at(home, T + 22 * DAY + 23 * HOUR)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
    with then("WEB's task stays working, since WEB has been quiet under 7 days"):
        assert task(home, "WEB", "ship the export")["state"] == "working"
    with when("two hours later DOCS sends another prompt"):
        at(home, T + 23 * DAY + HOUR)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
    with then("WEB's task closes"):
        assert task(home, "WEB", "ship the export")["closed"] == "unchanged 7 days"


def test_a_chat_with_no_card_closes_by_its_ledgers_time_and_a_task_changed_on_day_6_stays_open(home, chats):
    with given("the chat board is on, and API queues \"check the export\", starts \"rerun the sync\" and closes"):
        home.install()
        home.step("on", "chat_board")
        at(home, T)
        api = chats.start("API", title="API", live=True, commands=True)
        in_chat(home, api, "board", "task", "add", "check the export")
        in_chat(home, api, "board", "task", "now", "rerun the sync")
        chats.send("API", "SessionEnd", reason="exit")
    with and_("on day 6 API's ledger gets \"write the notes\", and a row with no time"):
        at(home, T + 6 * DAY)
        in_chat(home, api, "board", "task", "add", "write the notes", "--session", SESSIONS["API"])
        data = json.loads(read(ledger_path(home, "API")))
        data["tasks"].append({"text": "old row", "state": "queued"})
        with open(ledger_path(home, "API"), "w", encoding="utf-8") as handle:
            json.dump(data, handle)
    with when("DOCS sends a prompt 10 minutes before the week is up, and another 20 minutes later"):
        at(home, T + 7 * DAY - 10 * 60)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
        at(home, T + 7 * DAY + 10 * 60)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
    with then("nothing has closed yet, since the close runs at most once an hour"):
        assert all(row["state"] != "done" for row in tasks_of(home, "API"))
    with when("an hour after the first run DOCS sends a prompt"):
        at(home, T + 7 * DAY + 55 * 60)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
    with then("only \"check the export\" closes"):
        assert task(home, "API", "check the export")["state"] == "done"
    with and_("the working task waits for the ledger to be 7 days old, and the day-6 rows stay open"):
        assert [task(home, "API", words)["state"] for words in ("rerun the sync", "write the notes", "old row")] == \
            ["working", "queued", "queued"]
    with when("on day 13 and an hour, DOCS sends a prompt"):
        at(home, T + 13 * DAY + HOUR)
        chats.send("DOCS", "UserPromptSubmit", prompt="hello")
    with then("the rest close, because the close's own write did not count as a change"):
        assert all(row.get("closed") == "unchanged 7 days" for row in tasks_of(home, "API"))
    with when("6 days later the board is read"):
        at(home, T + 19 * DAY)
        home.step("board", "--json")
    with then("the closed chat's all-done ledger stays"):
        assert os.path.exists(ledger_path(home, "API"))
    with when("more than 7 days after the last write, the board is read"):
        at(home, T + 20 * DAY + 2 * HOUR)
        home.step("board", "--json")
    with then("the ledger is gone"):
        assert not os.path.exists(ledger_path(home, "API"))


def test_with_the_close_off_nothing_closes_the_rule_lines_leave_and_an_open_ledger_is_kept(home, chats):
    with given("the coordinator and the chat board are on, with the close on by default"):
        coordinator_on(home)
        keep = text(home, "chat_board", "keep_task_line.md")
    with then("the start text holds the close rule right after the task line instruction"):
        assert start_text(home).count(RULE) == 1
        assert start_text(home).index(keep) < start_text(home).index(RULE)
    with when("the user turns off the close"):
        home.step("off", AUTO_CLOSE)
    with then("the rule leaves the start text, and the task line instruction stays"):
        assert RULE not in start_text(home) and keep in start_text(home)
    with given("LOBBY runs, and API queues \"check the export\" and closes"):
        at(home, T)
        chats.start("LOBBY", title="LOBBY")
        api = chats.start("API", title="API", live=True, commands=True)
        in_chat(home, api, "board", "task", "add", "check the export")
        chats.send("API", "SessionEnd", reason="exit")
    with when("8 days later the user types in LOBBY, and the board is read"):
        at(home, T + 8 * DAY)
        line = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
        home.step("board", "--json")
    with then("the task is still queued, and its ledger is kept although API left more than 7 days ago"):
        assert task(home, "API", "check the export")["state"] == "queued"
    with and_("the sweep names it with no close time and no rule"):
        assert 'a chat "check the export"' in line
        assert "closes in" not in line and RULE not in line and "closed on their own" not in line
    with when("the user turns the close on again, and types in LOBBY"):
        home.step("on", AUTO_CLOSE)
        line = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
    with then("the task closes, and the sweep names it as closed"):
        assert task(home, "API", "check the export")["closed"] == "unchanged 7 days"
        assert text(home, "coordinator", "task_sweep_closed.md", days=7, tasks='a chat "check the export"') in line


def test_the_band_never_counts_a_closed_task_as_done():
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import board

    with given("a busy chat with one done task and one task that closed on its own"):
        tasks = [{"text": "fix login", "state": "done", "time": T},
                 {"text": "check the export", "state": "done", "time": T, "closed": "unchanged 7 days", "told": False},
                 {"text": "rerun the sync", "state": "working", "time": T}]
        card = {"session": "a", "name": "SETUP", "state": "busy", "shown_tasks": tasks, "tasks": tasks}
    with then("the band's count leaves the closed task out of done"):
        zone = board.band_zone({"cards": [card]}, viewer="other")
        assert zone["entries"][0]["text"].endswith("SETUP 1/3")
    with and_("its task line shows it as closed, not done, with no done word"):
        line = board.band_task_line(tasks[1], card, board.icons())
        assert line.endswith(f"check the export {NOT_DONE} · SETUP")
        assert board.band_task_line(tasks[0], card, board.icons()).endswith("fix login · SETUP · done")

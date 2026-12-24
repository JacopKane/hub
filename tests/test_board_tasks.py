"""Slice 13: a chat's tasks on the chat board.

A chat keeps its task line with `hub board task`, which finds the chat by
walking up its own parent processes to the chat's process. The ledger holds
queued, working and done tasks. Chats are real stand-in processes that run
the commands as their own children, and the clock is HUB_NOW.
"""
import importlib.util
import json
import os
import socket
import sys

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN
from steps import and_, given, then, when

T = 1_800_000_000


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def step_args(home, *args):
    return ["env", f"HUB_NOW={home.env['HUB_NOW']}", "python3", os.path.join(home.plugin, "lib", "hub_switch.py"), *args]


def in_chat(home, chat, *args):
    code, out, err = chat.run(step_args(home, *args))
    assert code == 0, out + err
    return out


def test_a_chats_tasks_come_from_the_ledger_and_land_in_the_right_columns(home, chats):
    with given("chat_board is on, and WEB and DOCS run"):
        home.install()
        home.step("on", "chat_board")
        home.env["HUB_NOW"] = str(T)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
        chats.send("WEB", "UserPromptSubmit", prompt="Fix it.")
        chats.send("DOCS", "UserPromptSubmit", prompt="Write it.")
    with when("WEB runs hub board task add \"PR\" and hub board task now \"fix\", "
              "and DOCS runs hub board task done \"README\""):
        in_chat(home, web, "board", "task", "add", "PR")
        in_chat(home, web, "board", "task", "now", "fix")
        in_chat(home, docs, "board", "task", "done", "README")
    with then("WEB's task row reads \"● fix  ○ PR\""):
        lines = home.step("board").stdout.splitlines()
        title = next(index for index, line in enumerate(lines) if line.startswith("● WEB"))
        assert lines[title + 2].strip() == "● fix  ○ PR"
    with and_("hub board tasks shows fix under working, PR under queued and README under done"):
        columns = json.loads(home.step("board", "tasks", "--json").stdout)["columns"]
        assert {column["state"]: [(task["text"], task["chat"]) for task in column["tasks"]] for column in columns} == {
            "needs_you": [], "working": [("fix", "WEB")], "queued": [("PR", "WEB")], "later": [], "done": [("README", "DOCS")],
            "closed": []}
    with and_("each command found its chat through its parent process"):
        listed = in_chat(home, web, "board", "task", "list", "--json")
        assert [task["text"] for task in json.loads(listed)["tasks"]] == ["fix", "PR"]
    with when("WEB needs the user"):
        chats.send("WEB", "PermissionRequest", tool_name="Bash", tool_input={"command": "make"})
    with then("fix moves to the needs-you column"):
        columns = json.loads(home.step("board", "tasks", "--json").stdout)["columns"]
        assert [task["text"] for task in columns[0]["tasks"]] == ["fix"] and columns[1]["tasks"] == []
    with and_("back to working when WEB is busy again"):
        chats.tool("WEB", "Bash", {"command": "make"})
        columns = json.loads(home.step("board", "tasks", "--json").stdout)["columns"]
        assert [task["text"] for task in columns[1]["tasks"]] == ["fix"]
    with when("the fixed clock moves 25 hours on"):
        home.env["HUB_NOW"] = str(T + 25 * 3600)
    with then("README leaves the done column and stays in hub board show DOCS"):
        columns = json.loads(home.step("board", "tasks", "--json").stdout)["columns"]
        assert columns[3]["tasks"] == []
        assert "README" in home.step("board", "show", "DOCS").stdout
    with and_("a task command outside any chat says how to name the chat"):
        process = home.step("board", "task", "add", "x", check=False)
        assert process.returncode != 0 and "--session" in process.stderr
    with when("the user turns off chat_board.tasks, and a chat still tries to add a task"):
        home.step("off", "chat_board.tasks")
        process = home.step("board", "task", "add", "x", "--session", "00000000-0000-4000-8000-0000000000a2",
                              check=False)
    with then("nothing is written, and the chat is told the user can turn it on in words"):
        assert process.returncode != 0
        assert 'turn on chat_board.tasks' in process.stderr and "hubctl" not in process.stderr
        assert "x" not in home.step("board", "show", "WEB").stdout.split()


def test_add_queues_a_row_kept_for_later_and_leaves_a_running_or_waiting_row_as_it_is(home, chats):
    def add(words, *more):
        in_chat(home, web, "board", "task", "add", words, *more)

    with given("WEB keeps a row for later, runs a second one and asks a third"):
        home.install()
        home.step("on", "chat_board")
        home.env["HUB_NOW"] = str(T)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, web, "board", "task", "later", "tidy the notes")
        in_chat(home, web, "board", "task", "now", "fix the login")
        in_chat(home, web, "board", "task", "ask", "deck order", "--question", "Which order?",
                "--option", "swap it", "B comes first")
    with when("WEB adds all three names again, and a later row that waits for the running one"):
        for words in ("tidy the notes", "fix the login", "deck order"):
            add(words)
        in_chat(home, web, "board", "task", "later", "ship it")
        add("ship it", "--after", "WEB: fix the login")
    with then("the later rows are queued once each, and the running and the waiting row stay"):
        columns = json.loads(home.step("board", "tasks", "--json").stdout)["columns"]
        shown = {column["state"]: sorted(task["text"] for task in column["tasks"]) for column in columns}
        assert {state: names for state, names in shown.items() if names} == {
            "needs_you": ["deck order"], "working": ["fix the login"], "queued": ["ship it", "tidy the notes"]}


def test_a_checked_row_keeps_its_time_until_it_moves_and_a_check_needs_a_reason_and_an_open_row(home, chats):
    def stored(words):
        with open(os.path.join(home.state, "board", "tasks", SESSIONS["WEB"] + ".json"), encoding="utf-8") as handle:
            return next(task for task in json.load(handle)["tasks"] if task["text"] == words)

    def show():
        return in_chat(home, web, "board", "show", "WEB", "--plain")

    with given("WEB runs a row, which then stands still for an hour"):
        home.install()
        home.step("on", "chat_board")
        home.env["HUB_NOW"] = str(T)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, web, "board", "task", "now", "fix the login")
        home.env["HUB_NOW"] = str(T + 3600)
    with when("WEB marks it checked, spelled in other case, with the reason"):
        in_chat(home, web, "board", "task", "checked", "Fix the Login", "--why", "CI still runs")
    with then("the row keeps its state and the time it last moved, and stores when and why it was checked"):
        row = stored("fix the login")
        assert (row["state"], row["time"], row["checked"]) == ("working", T, {"at": T + 3600, "why": "CI still runs"})
        assert "fix the login (checked, not moved: CI still runs)" in show()
    with when("WEB checks with no reason, checks a row it does not have, or gives --why to another verb"):
        no_reason = web.run(step_args(home, "board", "task", "checked", "fix the login"))
        no_row = web.run(step_args(home, "board", "task", "checked", "paint the gate", "--why", "later"))
        other_verb = web.run(step_args(home, "board", "task", "now", "fix the login", "--why", "CI"))
    with then("each is refused and the row is as it was"):
        assert no_reason[0] == 2 and "--why" in no_reason[2]
        assert no_row[0] == 1 and "paint the gate" in no_row[2] and "fix the login" in no_row[2]
        assert other_verb[0] == 2 and "only with checked" in other_verb[2]
        assert stored("fix the login")["checked"]["at"] == T + 3600
    with when("the row moves to the queue when WEB starts another one"):
        home.env["HUB_NOW"] = str(T + 7200)
        in_chat(home, web, "board", "task", "now", "write the notes")
    with then("the move ends the check, so the board no longer says checked"):
        row = stored("fix the login")
        assert (row["state"], row["time"]) == ("queued", T + 7200) and "checked" not in row
        assert "checked" not in show()
    with when("WEB checks the new running row, and later gives it a wait for CI"):
        in_chat(home, web, "board", "task", "checked", "write the notes", "--why", "half done")
        home.env["HUB_NOW"] = str(T + 10800)
        in_chat(home, web, "board", "task", "add", "write the notes", "--waits-for", "CI on the notes")
    with then("the wait moves the row to the queue, and that move ends its check too"):
        row = stored("write the notes")
        assert (row["state"], row["time"]) == ("queued", T + 10800) and "checked" not in row
        assert "checked" not in show()


def test_now_with_an_outside_wait_queues_that_row_and_leaves_the_other_working_row_running(home, chats):
    with given("WEB runs one row"):
        home.install()
        home.step("on", "chat_board")
        home.env["HUB_NOW"] = str(T)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, web, "board", "task", "now", "fix the login")
    with when("WEB starts a second row that says it waits for CI"):
        said = in_chat(home, web, "board", "task", "now", "ship the fix", "--waits-for", "CI on the fix")
    with then("that row waits in the queue for CI, and the first still runs"):
        assert dict(ledger_rows(home, "WEB")) == {"fix the login": "working", "ship the fix": "queued"}
        assert "CI on the fix" in said
    with when("WEB names a row before it with now, which only add, later and ask take"):
        refused = web.run(step_args(home, "board", "task", "now", "fix the login", "--after", "WEB: ship the fix"))
    with then("it is refused and nothing changed"):
        assert refused[0] == 2 and "--after works with add, later and ask" in refused[2]
        assert dict(ledger_rows(home, "WEB")) == {"fix the login": "working", "ship the fix": "queued"}


def ledger_rows(home, name):
    with open(os.path.join(home.state, "board", "tasks", SESSIONS[name] + ".json"), encoding="utf-8") as handle:
        return [(task["text"], task["state"]) for task in json.load(handle)["tasks"]]


def approval_row(home):
    with open(os.path.join(home.state, "board", "tasks", SESSIONS["WEB"] + ".json"), encoding="utf-8") as handle:
        return next(task for task in json.load(handle)["tasks"] if task.get("question"))


def test_one_name_is_one_open_row_however_the_chat_spells_it(home, chats):
    with given("WEB works on a row, and a second row waits for it"):
        home.install()
        home.step("on", "chat_board")
        home.env["HUB_NOW"] = str(T)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, web, "board", "task", "now", "fix the login test")
        in_chat(home, web, "board", "task", "add", "ship it", "--after", "WEB: fix the login test")
    with when("WEB sets and clears a wait on its row and then ends it, each time in another spelling"):
        in_chat(home, web, "board", "task", "add", "Fix the login test.", "--waits-for", "the key")
        in_chat(home, web, "board", "task", "add", "FIX the login test", "--waits-for", "none")
        printed = in_chat(home, web, "board", "task", "done", "Fix the login test")
    with then("the one row is done, and the step after it is free"):
        assert ledger_rows(home, "WEB") == [("fix the login test", "done"), ("ship it", "queued")]
        assert '"ship it" (WEB)' in printed and "no open row" not in printed
    with when("WEB ends a row it never had, while another one is open"):
        printed = in_chat(home, web, "board", "task", "done", "ship them")
    with then("it is added as done, as before, and one line names the open row"):
        assert ledger_rows(home, "WEB")[-1] == ("ship them", "done")
        assert 'no open row named "ship them"' in printed and '"ship it" (WEB)' in printed
    with when("WEB adds the ended name once more, and then reopens the ended row too"):
        in_chat(home, web, "board", "task", "add", "fix the login test")
        before = ledger_rows(home, "WEB")
        code, _, err = web.run(step_args(home, "board", "task", "reopen", "Fix the login test"))
    with then("the reopen is refused, so the chat never has two open rows of one name"):
        assert code == 1 and "already has an open row" in err and ledger_rows(home, "WEB") == before
    with when("that row ends"):
        in_chat(home, web, "board", "task", "done", "fix the login test")
    with then("no open row of that name is left"):
        assert ("fix the login test", "queued") not in ledger_rows(home, "WEB")
    with given("WEB waits for a yes on publish notes, a wrong yes is recorded, and WEB starts work of that name"):
        in_chat(home, web, "board", "task", "ask", "publish notes", "--question", "Publish them?", "--approval",
                "--option", "yes", "they go out", "--option", "no", "they stay")
        in_chat(home, web, "board", "task", "answer", "publish notes", "yes")
        in_chat(home, web, "board", "task", "now", "publish notes")
    with when("the yes is undone, and WEB sets a wait on its work and ends it"):
        in_chat(home, web, "board", "task", "reopen", "publish notes")
        in_chat(home, web, "board", "task", "add", "publish notes", "--waits-for", "the painter")
        in_chat(home, web, "board", "task", "done", "publish notes")
    with then("the work is done, and the approval waits on the user again, without that wait"):
        assert ledger_rows(home, "WEB")[-2:] == [("publish notes", "needs_you"), ("publish notes", "done")]
        assert "waits" not in approval_row(home)
    for verb, state, *wait in (("now", "working"), ("later", "later"), ("now", "working"), ("done", "done"),
                               ("add", "queued", "--waits-for", "the painter"), ("add", "queued", "--waits-for", "none")):
        with when(f"WEB runs {verb} on its own work, spelled Publish notes"):
            in_chat(home, web, "board", "task", verb, "Publish notes", *wait)
        with then("only the work row changes, and the approval still waits on the user"):
            assert ledger_rows(home, "WEB")[-1] == ("Publish notes", state)
            assert approval_row(home)["state"] == "needs_you" and "waits" not in approval_row(home)
    with when("a wrong yes is recorded later and undone, after work of that name ended"):
        home.env["HUB_NOW"] = str(T + 60)
        in_chat(home, web, "board", "task", "answer", "publish notes", "yes")
        in_chat(home, web, "board", "task", "reopen", "publish notes")
    with then("the approval waits on the user again"):
        assert approval_row(home)["state"] == "needs_you" and home.errors() == ""


def test_a_row_for_a_chat_by_name_goes_to_the_chat_that_runs_and_not_to_a_dead_one(home, chats):
    with given("WEB died, its card still shows as offline, and a new chat named WEB runs"):
        home.install()
        home.step("on", "chat_board")
        home.env["HUB_NOW"] = str(T)
        dead = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, dead, "board", "task", "add", "old row")
        dead.end()
        home.step("board")
        chats.start("API", title="WEB", live=True, commands=True)
    with when("a row is added for the chat named WEB"):
        home.step("board", "task", "add", "write the post", "--chat", "WEB")
    with then("the running chat has it, and the dead chat keeps only its own row"):
        assert ledger_rows(home, "API") == [("write the post", "queued")]
        assert ledger_rows(home, "WEB") == [("old row", "queued")]


def chat_board_handler():
    """The chat_board hook's own module, run in this process so a test can set the machine's name."""
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    spec = importlib.util.spec_from_file_location(
        "chat_board_handler", os.path.join(PLUGIN, "parts", "chat_board", "handler.py"))
    handler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(handler)
    return handler


def test_a_machine_with_a_name_longer_than_the_name_column_still_shows_its_own_tasks(home, monkeypatch):
    # GitHub's macOS runners have names this long. A DNS label holds at most 63 characters.
    long_name = "runner-" + "a" * 56
    session = "00000000-0000-4000-8000-0000000000a1"
    with given(f"a machine named {long_name}.local, longer than the 40-cell name column, and chat_board on"):
        home.install()
        home.step("on", "chat_board")
        for name, value in home.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("HUB_NOW", str(T))
        monkeypatch.setattr(socket, "gethostname", lambda: long_name + ".local")
        handler = chat_board_handler()
        board = handler.board
        board.keep_listing([])
    with when("the chat_board hook marks WEB busy on this machine, and WEB's ledger holds the working task fix"):
        handler.set_state({"session_id": session, "session_title": "WEB", "cwd": home.work}, "busy")
        board.write_ledger(session, [{"text": "fix", "state": "working", "time": T}])
        data = board.load(at=T, notice=False)
    with then("the board counts WEB as a chat of this machine and shows its task"):
        card = next(card for card in data["cards"] if card["session"] == session)
        assert card["machine"] == data["machine"]
        assert [task["text"] for task in card["tasks"]] == ["fix"]
    with and_("hub board prints WEB's task row, not the note for chats on another machine"):
        lines = board.render(data).splitlines()
        title = next(index for index, line in enumerate(lines) if line.startswith("● WEB"))
        assert " · " not in lines[title]
        assert lines[title + 2].strip() == "● fix"


@pytest.mark.parametrize("broken", ['{"tasks": [{"text": "fix the login"', "[]"])
def test_a_task_list_hub_cannot_read_is_kept_under_another_name_before_a_new_one_begins(home, chats, broken):
    with given("WEB's task list was edited by hand and is no longer valid"):
        home.install()
        home.step("on", "chat_board")
        home.env["HUB_NOW"] = str(T)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, web, "board", "task", "add", "fix the login")
        folder = os.path.join(home.state, "board", "tasks")
        path = os.path.join(folder, SESSIONS["WEB"] + ".json")
        with open(path, "w") as handle:
            handle.write(broken)
    with and_("five older copies of it, from 5 to 50 days ago"):
        for days in (50, 40, 20, 10, 5):
            with open(f"{path}.broken-{T - days * 86400}", "w") as handle:
                handle.write("[")
    with when("WEB adds two rows"):
        first, second = (in_chat(home, web, "board", "task", "add", words) for words in ("PR", "README"))
    with then("the first says where the old file went, and the new list holds both rows"):
        aside = f"{path}.broken-{T}"
        assert aside in first and "broken" not in second
        with open(aside) as handle:
            assert handle.read() == broken
        with open(path) as handle:
            assert [task["text"] for task in json.load(handle)["tasks"]] == ["PR", "README"]
    with and_("the copies older than 30 days are gone, and the others stay"):
        copies = sorted(name.rpartition("-")[2] for name in os.listdir(folder) if ".broken-" in name)
        assert copies == [str(T - days * 86400) for days in (20, 10, 5, 0)]


def test_a_new_host_name_hides_no_waiting_row_of_a_chat_of_this_machine(home, monkeypatch):
    session = "00000000-0000-4000-8000-0000000000a1"
    with given("WEB is idle on the machine laptop, with a question open, and its card names that machine"):
        home.install()
        home.step("on", "chat_board")
        for name, value in home.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("HUB_NOW", str(T))
        monkeypatch.setattr(socket, "gethostname", lambda: "laptop.example")
        handler = chat_board_handler()
        board = handler.board
        board.keep_listing([])
        record = {"session": session, "title": "WEB", "pid": os.getpid(),
                  "start": board.sessions.process_info(os.getpid())["start"]}
        home.write_json(os.path.join(home.state, "sessions", session + ".json"), record)
        handler.set_state({"session_id": session, "session_title": "WEB", "cwd": home.work}, "idle")
        board.write_ledger(session, [board.needs_you.waiting_row(
            "deck order", "Which order?", [board.needs_you.option_of("swap it", "B comes first")], T)])
    with when("the machine joins a network that gives it another name"):
        monkeypatch.setattr(socket, "gethostname", lambda: "guest-12.example")
        data = board.load(at=T, notice=False)
    with then("the band and the board still show the question"):
        assert [line["state"] for line in board.band_tasks(data)["rows"]] == ["needs_you"]
        assert "tasks show only" not in board.render(data) and "deck order" in board.render(data)
    with when("the chat dies, and the board is read again"):
        home.write_json(os.path.join(home.state, "sessions", session + ".json"), dict(record, start="another"))
        data = board.load(at=T, notice=False)
    with then("the question of the offline chat shows too"):
        assert data["cards"][0]["state"] == "offline" and "deck order" in board.render(data)

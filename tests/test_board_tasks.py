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

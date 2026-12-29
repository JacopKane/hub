"""The board as one short table for the coordinator's replies (`board table`).

The coordinator ends each reply to the user's own message with a table of two columns. `board table` prints it from
the same rows the band reads. The first column stays empty for the topic's badge, which the coordinator adds. The
topics that wait on the user come first, and each question gets its name, what it asks and what its recommended
answer does, so the last message alone is enough to answer. Chats are real stand-in processes, and the clock is
HUB_NOW, because real days cannot pass in a test.
"""
import json
import os
import re
import time

import pytest

from chats import Chats
from conftest import DASH
from steps import and_, given, then, when
from test_schedule import ZONE, tool_call

T = 1_800_000_000  # Friday 15 January 2027
MINUTE = 60
DAY = 86400
FRIDAY = "2027-01-22"
PORCH = "00000000-0000-4000-8000-0000000000c1"  # a chat that ended, with a row that still waits on the user
BROKEN = "00000000-0000-4000-8000-0000000000c2"
SHED_DONE = "00000000-0000-4000-8000-0000000000c3"  # an ended chat whose rows were all answered or dropped
TASKS_OFF = "The task list is off. The user can turn it on by saying \"turn on chat_board.tasks\"."
LONG_LEADS = "fills a deep tray with the spring soil mix, then sets it by the window so the seeds get the morning " \
             "sun, and waters it twice a day"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(home, moment):
    home.env["HUB_NOW"] = str(moment)


def in_chat(home, chat, *args):
    """Run a hub step as the chat's own child, at the clock in HUB_NOW, the way `board task` runs in a chat."""
    code, out, err = chat.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), *args])
    assert code == 0, out + err
    return out


def table(home, *extra):
    return home.step("board", "table", *extra).stdout


def cells_of(text):
    """The second cell of each table line, before the text under the table."""
    lines = text.split("\n\n")[0].splitlines()
    assert lines[:2] == ["| | Now |", "|---|---|"], text
    for line in lines[2:]:
        assert line.startswith("| | ") and line.endswith(" |"), line
    return [line[len("| | "):-len(" |")] for line in lines[2:]]


def write_ledger(home, session, name, tasks):
    folder = os.path.join(home.state, "board", "tasks")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, session + ".json"), "w", encoding="utf-8") as handle:
        json.dump({"session": session, "name": name, "time": T, "tasks": tasks}, handle)


def waiting(name, question, label, leads, asked=T):
    return {"text": name, "state": "needs_you", "time": asked, "from": "hub", "question": question,
            "options": [{"label": label, "leads": leads}], "kind": "decision", "asked": asked}


def test_a_busy_evening_reads_from_one_table_with_waiting_topics_first_and_nothing_cut(home, chats):
    with given("the coordinator LOBBY, its schedule and the chat board are on, and GARDEN, SHED and a chat with a "
               "long name run"):
        home.env.update(TZ=ZONE, HUB_TEST_NOW=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(T)))
        home.install()
        home.step("on", "coordinator")
        home.step("set", "coordinator.name", "LOBBY")
        home.step("on", "coordinator.schedule")
        home.step("on", "chat_board")
        at(home, T)
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        garden = chats.start("GARDEN", title="GARDEN", live=True, commands=True)
        shed = chats.start("SHED", title="SHED", live=True, commands=True)
        pump = chats.start("GARDEN-SENSOR-PUMP", title="GARDEN-SENSOR-PUMP", live=True, commands=True)
        chats.set_listing([chats.row(chat.name, pid=chat.pid) for chat in (lobby, garden, shed, pump)])
    with and_("GARDEN asks four questions, oldest first, and the second one is due Friday and holds up a step"):
        in_chat(home, garden, "board", "task", "ask", "water plan", "--question", "How often to water the beds?",
                "--option", "two days", "waters every two days, can be undone",
                "--option", "daily", "waters every day, can be undone")
        at(home, T + MINUTE)
        in_chat(home, garden, "board", "task", "ask", "seed order", "--question", "Which seeds to buy for spring?",
                "--option", "spring", "buys the spring mix, 12 EUR", "--option", "autumn", "waits for the autumn mix",
                "--due", FRIDAY)
        in_chat(home, garden, "board", "task", "add", "order seeds", "--after", "YOU: seed order")
        at(home, T + 2 * MINUTE)
        in_chat(home, garden, "board", "task", "ask", "seed tray for the spring beds", "--question",
                "Which tray for the spring beds?", "--option", "deep", LONG_LEADS, "--option", "flat", "a flat tray")
        at(home, T + 3 * MINUTE)
        in_chat(home, garden, "board", "task", "ask", "pot size", "--question", "Which pot | size for the herbs?",
                "--option", "small", "a small pot, small | 3 EUR", "--option", "big (recommended)",
                r"a big pot, 5 EUR \| or 9 EUR for two")
    with and_("GARDEN also has a question put off until tomorrow and a later row"):
        in_chat(home, garden, "board", "task", "ask", "soil test", "--question", "Test the soil now?",
                "--option", "yes", "sends a sample")
        in_chat(home, garden, "board", "task", "defer", "soil test", "--until",
                time.strftime("%Y-%m-%d", time.localtime(T + DAY)))
        in_chat(home, garden, "board", "task", "later", "tidy the tools")
    with and_("SHED sands the door and offers a two-line text for sam, and proposes a weekly job"):
        in_chat(home, shed, "board", "task", "now", "sand the door")
        in_chat(home, shed, "board", "task", "ask", "reply to sam", "--approval", "--question",
                "Send sam the text below, in your name?", "--option", "yes", "sends it once and says where",
                "--preview", "Saturday works.\nSee you at the shop.", "--option", "no", "sends nothing")
        tool_call(home, "schedule", "add", "--title", "weekly seed check", "--target", "SHED", "--cron",
                  "30 8 * * 1", "--work", "Check the seed trays.")
    with and_("the long-named chat reads the soil, and PORCH ended with a question still open"):
        in_chat(home, pump, "board", "task", "now", "read the soil")
        write_ledger(home, PORCH, "PORCH", [waiting("porch light", "Which bulb for the porch?", "warm",
                                                    "buys a warm bulb, 4 EUR")])

    with when("the coordinator prints the board table"):
        shown = table(home)
        cells = cells_of(shown)
    with then("GARDEN comes first, its held-up question with the due day first, then the oldest, each with what it "
              "asks and what its recommended answer does"):
        garden_end = cells.index("**SHED**")
        assert cells[:garden_end] == [
            "**GARDEN**",
            "**seed order** (Fri)",
            "↳ Which seeds to buy for spring?",
            '↳ "spring" buys the spring mix, 12 EUR, then "order seeds" runs',
            "**water plan**",
            "↳ How often to water the beds?",
            '↳ "two days" waters every two days, can be undone',
            "**seed tray for the spring beds**",
            "↳ Which tray for the spring beds?",
            f'↳ "deep" {LONG_LEADS[:119]}…',
            "**pot size**",
            "↳ Which pot \\| size for the herbs?",
            r'↳ "big (recommended)" a big pot, 5 EUR \\\| or 9 EUR for two',
        ]
    with and_("a backslash before a pipe is doubled, so a renderer that counts backslashes keeps the cell whole"):
        assert all(re.search(r"(?<!\\)(\\\\)*\|", cell) is None for cell in cells)
    with and_("the board's own cut of 120 characters stays, and the table adds no shorter one"):
        assert len(LONG_LEADS) > 120 and len(cells[9]) == len('↳ "deep" ') + 120
    with and_("the row put off and the later row never show"):
        assert "soil test" not in shown and "tidy the tools" not in shown
    with and_("SHED follows with its approval's yes, the job that waits for Add, and its running task"):
        shed_end = cells.index("**PORCH**")
        assert cells[garden_end:shed_end] == [
            "**SHED**",
            "**reply to sam**",
            "↳ Send sam the text below, in your name?",
            '↳ "yes" sends it once and says where',
            "add the scheduled job weekly seed check (Add or Skip in its dialog)",
            "running: sand the door",
        ]
    with and_("PORCH's open question shows under its name with chat ended, and the long name stands whole on its "
              "own line after the waiting topics"):
        assert cells[shed_end:] == [
            "**PORCH**", "chat ended", "**porch light**", "↳ Which bulb for the porch?",
            '↳ "warm" buys a warm bulb, 4 EUR',
            "**GARDEN-SENSOR-PUMP**", "running: read the soil",
        ]
        assert "…" not in "".join(cell for cell in cells if cell != cells[9])
    with and_("sam's text stands under the table whole, both lines, word for word"):
        assert shown.split("\n\n", 1)[1] == "SHED's text for reply to sam, word for word:\n\n" \
                                            "```\nSaturday works.\nSee you at the shop.\n```\n"
    with and_("from this message alone no answer word stands without what it does, and nothing has an em dash"):
        answers = [cell for cell in cells if cell.startswith('↳ "')]
        assert len(answers) == 6 and all(re.fullmatch(r'↳ "[^"]+" \w.+', cell) for cell in answers)
        assert DASH not in shown
    with and_("--plain prints the same rows with no glyphs"):
        assert table(home, "--plain") == shown.replace("↳ ", "-> ")

    with when("the user types the name and a word in LOBBY"):
        result = chats.send("LOBBY", "UserPromptSubmit", prompt="seed order spring")
        assert result.output.get("decision") != "block"
    with then("the answer is recorded and the next table no longer lists it, while GARDEN's other questions stay"):
        ledger = os.path.join(home.state, "board", "tasks", "GARDEN.json")
        with open(ledger, encoding="utf-8") as handle:
            answered = next(task for task in json.load(handle)["tasks"] if task["text"] == "seed order")
        assert (answered["state"], answered["pick"]) == ("answered", "spring")
        after = cells_of(table(home))
        assert "**seed order** (Fri)" not in after and "**water plan**" in after and "**GARDEN**" in after
        assert home.errors() == ""


def test_an_empty_board_a_broken_ledger_thirty_topics_and_the_tasks_switch_off(home):
    with given("only the chat board is on, with no coordinator, and no chat has a row"):
        home.install()
        home.step("on", "chat_board")
        at(home, T)
    with then("the table is one line"):
        assert table(home) == "Nothing waits on you\n"
    with when("thirty chats ended, every other one with a question, and one more ledger is broken"):
        for number in range(1, 31):
            session = f"00000000-0000-4000-8000-0000000001{number:02d}"
            name = f"PLOT {number:02d}"
            row = waiting(f"plot {number:02d} seeds", "Which seeds?", "beans", "plants beans, 2 EUR") \
                if number % 2 else {"text": f"dig plot {number:02d}", "state": "queued", "time": T, "from": "hub"}
            write_ledger(home, session, name, [row])
        folder = os.path.join(home.state, "board", "tasks")
        with open(os.path.join(folder, BROKEN + ".json"), "w", encoding="utf-8") as handle:
            handle.write("{not a ledger")
    with and_("SHED ended an hour ago with every row answered or dropped, so the board still shows its rows"):
        write_ledger(home, SHED_DONE, "SHED", [
            dict(waiting("paint colour", "Which colour?", "green", "paints it green", asked=T - 2 * 3600),
                 state="answered", pick="green", time=T - 3600),
            {"text": "sweep the floor", "state": "dropped", "time": T - 3600, "from": "hub"}])
        assert "SHED" in [chat["name"] for chat in json.loads(home.step("board", "--json").stdout)["ended"]]
        shown = table(home)
        cells = cells_of(shown)
    with then("all thirty topics show, the fifteen that wait on the user first, and the broken one costs only "
              "its own line"):
        names = [cell[2:-2] for cell in cells if cell.startswith("**PLOT")]
        assert sorted(names) == [f"PLOT {number:02d}" for number in range(1, 31)]
        assert names[:15] == [f"PLOT {number:02d}" for number in range(1, 31, 2)]
        assert names[15:] == [f"PLOT {number:02d}" for number in range(2, 31, 2)]
        assert "queued: dig plot 02" in cells and '↳ "beans" plants beans, 2 EUR' in cells
        assert BROKEN not in shown
    with and_("SHED, with nothing open and no state to show, gets no bare name line"):
        assert "SHED" not in shown and "paint colour" not in shown
    with when("the user turns the task list off"):
        home.step("off", "chat_board.tasks")
        result = home.step("board", "table", check=False)
    with then("board table says so, as board task does"):
        assert (result.returncode, result.stdout, result.stderr.strip()) == (1, "", TASKS_OFF)

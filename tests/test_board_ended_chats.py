"""Rows of ended chats (one board for everything).

A chat that exits, or whose offline card leaves after a day, keeps its rows. They show under "chat ended" on
/hub board, in `board --json` and in the coordinator's status until someone ends them, and the coordinator drops one
by the chat's name. Only an ended chat's waiting rows reach the band. Chats are real stand-in processes, and the
clock is HUB_NOW, because real days cannot pass in a test.
"""
import json
import os
import subprocess
import sys

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

T = 1_800_000_000
HOUR = 3600
DAY = 86400
OLD = "00000000-0000-4000-8000-0000000000b1"  # a ledger an older hub wrote, with no name in it
NAMELESS = "00000000-0000-4000-8000-0000000000b2"  # no name in its ledger and no transcript
NOTES = "00000000-0000-4000-8000-0000000000b3"  # only done rows
STUDIO = "00000000-0000-4000-8000-0000000000b4"  # a chat on another machine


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


def board_json(home):
    return json.loads(home.step("board", "--json").stdout)


def ended(home):
    """{chat name: [(row, state)]} of the chats under "chat ended"."""
    return {chat["name"]: [(task["text"], task["state"]) for task in chat["shown_tasks"]]
            for chat in board_json(home)["ended"]}


def write_ledger(home, session, tasks, **extra):
    folder = os.path.join(home.state, "board", "tasks")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, session + ".json"), "w", encoding="utf-8") as handle:
        json.dump({"session": session, "time": T, "tasks": tasks, **extra}, handle)


def write_raw(home, name, text):
    with open(os.path.join(home.state, "board", "tasks", name), "w", encoding="utf-8") as handle:
        handle.write(text)


def write_transcript(home, session, title):
    folder = os.path.join(home.root, ".claude", "projects", "demo")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, session + ".jsonl"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"type": "user", "cwd": home.work, "sessionId": session}) + "\n")
        handle.write(json.dumps({"type": "custom-title", "customTitle": title, "sessionId": session}) + "\n")


def coordinator_on(home):
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    home.step("on", "chat_board")


def screen_in(home, chat):
    """The screen model as the band of `chat` reads it."""
    return json.loads(in_chat(home, chat, "screen", "--json"))


def test_rows_of_a_chat_that_ended_stay_under_chat_ended_until_someone_ends_them(home, chats):
    with given("the coordinator and the chat board are on, LOBBY is the coordinator, and DOCS runs"):
        coordinator_on(home)
        at(home, T)
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
    with and_("DOCS has a working, a queued, a later and a waiting row, and then exits"):
        in_chat(home, docs, "board", "task", "now", "rerun the sync")
        in_chat(home, docs, "board", "task", "add", "check the export")
        in_chat(home, docs, "board", "task", "later", "tidy the notes")
        in_chat(home, docs, "board", "task", "ask", "deck order", "--question", "Which deck goes first?",
                "--option", "swap it", "the new deck opens", "--option", "keep it", "no change")
        chats.send("DOCS", "SessionEnd", reason="exit")
    with when("the board is read 30 days later"):
        at(home, T + 30 * DAY)
        data = board_json(home)
    with then("DOCS has no card, and its four rows show under chat ended in board --json"):
        assert "DOCS" not in [card["name"] for card in data["cards"]]
        assert ended(home) == {"DOCS": [("rerun the sync", "working"), ("deck order", "needs_you"),
                                        ("check the export", "queued"), ("tidy the notes", "later")]}
        assert data["ended"][0]["session"] == SESSIONS["DOCS"]
    with and_("the waiting row keeps its question and options, so the coordinator can still bring it"):
        waiting = next(task for task in data["ended"][0]["shown_tasks"] if task["text"] == "deck order")
        assert waiting["question"] == "Which deck goes first?"
        assert [option["label"] for option in waiting["options"]] == ["swap it", "keep it"]
    with and_("/hub board, /hub board tasks and /hub board show DOCS each have a chat ended part"):
        shown = home.step("board", "--plain").stdout
        assert "chat ended - 1 chats\nDOCS\n" in shown
        assert "  busy rerun the sync  needs you deck order  idle check the export  for tidy the notes" in shown
        listed = home.step("board", "tasks", "--plain").stdout
        assert "offline chat ended 4\n" in listed
        assert "  for tidy the notes" in listed and listed.rstrip().endswith("DOCS")
        assert json.loads(home.step("board", "tasks", "--json").stdout)["ended"][0]["name"] == "DOCS"
        show = home.step("board", "show", "DOCS", "--plain").stdout
        assert show.splitlines()[0] == "offline DOCS  chat ended"
        assert "  for tidy the notes" in show.splitlines()
    with and_("the coordinator's instructions put these rows under chat ended and drop them only on the user's word"):
        with open(os.path.join(home.plugin, "parts", "coordinator", "skill", "SKILL.md"), encoding="utf-8") as handle:
            skill = handle.read()
        assert '"chat ended"' in skill and "--chat" in skill
    with when("the coordinator drops the later row by the chat's name, on the user's word"):
        in_chat(home, lobby, "board", "task", "drop", "tidy the notes", "--chat", "DOCS")
    with then("the row ended as dropped, and shows as dropped for a day"):
        assert ("tidy the notes", "dropped") in ended(home)["DOCS"]
    with when("a day and an hour pass"):
        at(home, T + 31 * DAY + HOUR)
    with then("the dropped row left the board, and the three open rows are still under chat ended"):
        assert ended(home) == {"DOCS": [("rerun the sync", "working"), ("deck order", "needs_you"),
                                        ("check the export", "queued")]}
    with when("DOCS comes back"):
        chats.start("DOCS", title="DOCS")
        data = board_json(home)
    with then("its rows are on its card again, and chat ended is empty"):
        assert data["ended"] == []
        card = next(card for card in data["cards"] if card["name"] == "DOCS")
        assert [task["text"] for task in card["shown_tasks"]] == ["rerun the sync", "deck order", "check the export"]


def test_every_kind_of_ended_chat_gets_a_name_and_a_broken_ledger_breaks_nothing(home, chats):
    with given("the chat board is on, and API and WEB run"):
        coordinator_on(home)
        at(home, T)
        api = chats.start("API", title="API", live=True, commands=True)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
    with and_("API works on a row and its process dies without a SessionEnd, so its card goes offline"):
        in_chat(home, api, "board", "task", "now", "fix the login")
        api.end()
        at(home, T + HOUR)
        data = board_json(home)
        assert next(card for card in data["cards"] if card["name"] == "API")["state"] == "offline"
        assert data["ended"] == []
    with and_("WEB adds a row, is renamed SHOP, adds another row, and exits"):
        in_chat(home, web, "board", "task", "add", "draft the page")
        chats.send("WEB", "UserPromptSubmit", prompt="carry on", session_title="SHOP")
        in_chat(home, web, "board", "task", "add", "price the page")
        chats.send("WEB", "SessionEnd", reason="exit")
    with and_("an older hub's ledger with no name but a titled transcript, one with neither, and one with only a "
              "done row"):
        write_ledger(home, OLD, [{"text": "sort the photos", "state": "queued", "time": T}])
        write_transcript(home, OLD, "PHOTOS")
        write_ledger(home, NAMELESS, [{"text": "read the logs", "state": "later", "time": T}])
        write_ledger(home, NOTES, [{"text": "file the notes", "state": "done", "time": T + 20 * HOUR}], name="NOTES")
    with and_("a broken ledger, an odd one, and a chat on another machine with a ledger here"):
        write_raw(home, "broken.json", "{not json")
        write_raw(home, "odd.json", json.dumps({"tasks": "x", "name": 7}))
        write_ledger(home, STUDIO, [{"text": "render the clip", "state": "working", "time": T}], name="STUDIO")
        studio_row = chats.row("STUDIO", pid=123, session=STUDIO)
        studio_row["machine"] = "studio"
        chats.set_listing([studio_row])
    with when("the board is read 27 hours after the start, after API's card left"):
        at(home, T + 27 * HOUR)
        data = board_json(home)
    with then("each ended chat shows by its best name: the ledger's, the transcript title, else 8 id characters"):
        assert ended(home) == {"00000000": [("read the logs", "later")],
                               "API": [("fix the login", "working")],
                               "NOTES": [("file the notes", "done")],
                               "PHOTOS": [("sort the photos", "queued")],
                               "SHOP": [("draft the page", "queued"), ("price the page", "queued")]}
        assert "API" not in [card["name"] for card in data["cards"]]
    with and_("the chat on another machine keeps its own card, which shows no rows here"):
        studio = next(card for card in data["cards"] if card["name"] == "STUDIO")
        assert studio["machine"] == "studio" and studio["tasks"] == []
    with and_("the renamed chat is found by its new name"):
        assert "  idle price the page" in home.step("board", "show", "SHOP", "--plain").stdout.splitlines()
    with when("a day after the done row ended, with the PHOTOS transcript gone"):
        at(home, T + 45 * HOUR)
        os.remove(os.path.join(home.root, ".claude", "projects", "demo", OLD + ".jsonl"))
    with then("NOTES left the board, the chats with open rows are still there, and PHOTOS keeps the title found "
              "before, so a load reads each transcript once"):
        assert sorted(ended(home)) == ["00000000", "API", "PHOTOS", "SHOP"]
        assert home.errors() == ""


def test_a_waiting_row_of_an_ended_chat_reaches_the_band_first_while_its_work_and_later_rows_stay_off(home, chats):
    with given("the chat board is on, and LOBBY, WEB, API and HUB each work on one row"):
        coordinator_on(home)
        at(home, T)
        running = {name: chats.start(name, title=name, live=True, commands=True)
                   for name in ("LOBBY", "WEB", "API", "HUB")}
        for name, chat in running.items():
            in_chat(home, chat, "board", "task", "now", f"build {name.lower()}")
    with and_("DOCS has a working, a later and a waiting row, and exits"):
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
        in_chat(home, docs, "board", "task", "now", "rerun the sync")
        in_chat(home, docs, "board", "task", "later", "tidy the notes")
        in_chat(home, docs, "board", "task", "ask", "deck order", "--question", "Which deck goes first?",
                "--option", "swap it", "the new deck opens", "--option", "keep it", "no change")
        chats.send("DOCS", "SessionEnd", reason="exit")
    with when("WEB's band reads the screen"):
        tasks = screen_in(home, running["WEB"])["board"]["tasks"]
    with then("the first band row is DOCS's waiting row, and the rest are the live chats' work"):
        assert tasks["rows"][0]["line"] == "! deck order · DOCS · waits on you"
        assert [row["state"] for row in tasks["rows"]] == ["needs_you", "working", "working", "working"]
        assert all("DOCS" not in row["line"] for row in tasks["rows"][1:])
    with and_("+1 more counts only the live work that did not fit, never DOCS's work or later row"):
        assert tasks["more"] == 1


HOLD_LOCK = """import sys
sys.path.insert(0, sys.argv[1])
from hub import board
with board.tasks_locked():
    print("held", flush=True)
    sys.stdin.readline()
"""
# A board load split where another chat can write. It reads every ledger as load does, prints a line, waits for
# one, then prunes from that first read.
SPLIT_LOAD = """import sys
sys.path.insert(0, sys.argv[1])
from hub import board
ledgers = board.task_ledgers()
print("read", flush=True)
sys.stdin.readline()
board.prune_ledgers({}, board.now(), ledgers)
"""


def paused(home, code):
    """Run a python step of hub's library under the test HOME, and stop it after its first printed line until go() is
    called."""
    process = subprocess.Popen([sys.executable, "-I", "-c", code, os.path.join(home.plugin, "lib")], cwd=home.work,
                               env=home.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True)
    process.stdout.readline()
    return process


def go(process):
    """Let a paused step go on. If it hangs, kill it, so the test fails instead of leaving the step running."""
    try:
        _, err = process.communicate("\n", timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise
    assert process.returncode == 0, err


def ledger_file(home, name):
    return os.path.join(home.state, "board", "tasks", SESSIONS.get(name, name) + ".json")


def test_a_ledger_is_never_pruned_while_another_writer_holds_the_lock_and_a_busy_lock_only_delays_the_prune(
        home, chats):
    with given("the coordinator and the chat board are on, and LOBBY, GARDEN and SHED run"):
        coordinator_on(home)
        at(home, T)
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        garden = chats.start("GARDEN", title="GARDEN", live=True, commands=True)
        shed = chats.start("SHED", title="SHED", live=True, commands=True)
    with and_("GARDEN ends its seed order row and SHED its water plan row, and both exit"):
        in_chat(home, garden, "board", "task", "add", "seed order")
        in_chat(home, garden, "board", "task", "done", "seed order")
        in_chat(home, shed, "board", "task", "add", "water plan")
        in_chat(home, shed, "board", "task", "done", "water plan")
        chats.send("GARDEN", "SessionEnd", reason="exit")
        chats.send("SHED", "SessionEnd", reason="exit")
    with when("8 days later another writer holds the ledgers' lock while the board loads"):
        at(home, T + 8 * DAY)
        holder = paused(home, HOLD_LOCK)
        try:
            board = home.step("board", "--json", check=False)
        finally:
            go(holder)
    with then("the board still loads, and neither ledger is pruned under the writer"):
        assert board.returncode == 0, board.stderr
        assert os.path.exists(ledger_file(home, "GARDEN")) and os.path.exists(ledger_file(home, "SHED"))
    with when("the lock is free, LOBBY reopens GARDEN's seed order row, and the board loads again"):
        in_chat(home, lobby, "board", "task", "reopen", "seed order", "--chat", "GARDEN")
        board_json(home)
    with then("GARDEN keeps its reopened row, and SHED's ledger, which nothing changed, is pruned at last"):
        assert ended(home)["GARDEN"] == [("seed order", "queued")]
        assert not os.path.exists(ledger_file(home, "SHED"))
        assert home.errors() == ""


def test_a_wait_that_comes_back_while_the_board_loads_keeps_the_ledger_it_points_at(home, chats):
    with given("the coordinator and the chat board are on, and LOBBY, GARDEN and SHED run"):
        coordinator_on(home)
        at(home, T)
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        garden = chats.start("GARDEN", title="GARDEN", live=True, commands=True)
        shed = chats.start("SHED", title="SHED", live=True, commands=True)
    with and_("SHED's water plan row waits for GARDEN's seed order row, both rows end, and both chats exit"):
        in_chat(home, garden, "board", "task", "add", "seed order")
        in_chat(home, shed, "board", "task", "add", "water plan", "--after", "GARDEN: seed order")
        in_chat(home, garden, "board", "task", "done", "seed order")
        in_chat(home, shed, "board", "task", "done", "water plan")
        chats.send("GARDEN", "SessionEnd", reason="exit")
        chats.send("SHED", "SessionEnd", reason="exit")
    with when("8 days later a board load reads every ledger, when no open row waits for GARDEN"):
        at(home, T + 8 * DAY)
        load = paused(home, SPLIT_LOAD)
    with and_("LOBBY reopens SHED's water plan row, so it waits for GARDEN again, before that load prunes"):
        try:
            in_chat(home, lobby, "board", "task", "reopen", "water plan", "--chat", "SHED")
        finally:
            go(load)
    with then("GARDEN's ledger is still there, so the reopened row still finds the row it waits for"):
        assert os.path.exists(ledger_file(home, "GARDEN"))
        assert "a step before it is gone" not in home.step("board", "roadmap").stdout
        assert home.errors() == ""

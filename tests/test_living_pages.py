"""hub renders the user's four private pages from its own stores, as local files.

The orders agent marks each question and each piece of feedback in the pass it already makes over every message, and
gives each open row the line a page shows for it. `board page render` turns the orders store, the board and the
installed parts into "Questions and answers", "Feedback", "Where things stand" and "hub features inventory", one HTML
file each under the board's pages folder. The chats are made up: LOBBY is the coordinator, GARDEN and SHED work. Their
saved chats are written in the shape Claude Code writes them.
"""
import datetime
import hashlib
import html
import json
import os
import re
import stat
import sys

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN
from steps import and_, given, then, when
from test_board_kinds import ask, at, coordinator_on, in_chat
from test_lost_orders import said, typed, write_records

T = 1_800_000_000
HOUR = 3600
DAY = 86400
KINDS = ("questions", "feedback", "orders", "features")
FOLDER = "-home-sam"


@pytest.fixture
def chats(home):
    started = Chats(home)
    yield started
    started.close()


def page_file(home, kind, local=False):
    return os.path.join(home.state, "board", "pages", kind + (".local.html" if local else ".html"))


def page(home, kind):
    with open(page_file(home, kind), encoding="utf-8") as handle:
        return handle.read()


def plain(markup):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def part_of(markup, part):
    """The plain text of one section of a page, or None when the page has no such section."""
    found = re.search(rf'<section id="{part}">(.*?)</section>', markup, re.S)
    return plain(found.group(1)) if found else None


def parts_in(markup):
    return re.findall(r'<section id="([a-z_]+)">', markup)


def rendered(home):
    home.step("board", "page", "render")


def listed(home):
    return json.loads(home.step("orders", "list", "--json").stdout)


def message(listing, message_id):
    return next(found for found in listing["slice"] if found["id"] == message_id)


def a_relay(uuid, moment, words, session):
    """A prompt hub's coordinator sends into the chat: a user record, not the user's own words."""
    return dict(typed(uuid, moment, words, session), origin={"kind": "peer"}, turnOrigin="peer")


def fake_openers(home):
    """open and xdg-open first on PATH, each writing the file it was asked to open."""
    folder = os.path.join(home.root, "fake-open")
    os.makedirs(folder, exist_ok=True)
    for name in ("open", "xdg-open"):
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nprintf '%s\\n' \"$@\" >> \"$HOME/opened.txt\"\n")
        os.chmod(path, 0o755)
    home.env["PATH"] = folder + os.pathsep + home.env["PATH"]
    return os.path.join(home.root, "opened.txt")


def state_files(home):
    """Every state file outside the pages folder, with its bytes, so a render can be shown to change none."""
    found = {}
    for folder, _, names in os.walk(home.state):
        if os.path.join("board", "pages") in folder:
            continue
        for name in names:
            path = os.path.join(folder, name)
            if not name.endswith(".lock"):
                with open(path, "rb") as handle:
                    found[path] = handle.read()
    return found


def test_the_users_questions_reach_the_page_with_their_answers_and_what_still_waits(home, chats):
    with given("the coordinator and the board are on, LOBBY is the coordinator, and GARDEN runs"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        chats.start("GARDEN", title="GARDEN", live=True, commands=True)
        lobby = SESSIONS.get("LOBBY", "LOBBY")
        home.step("orders", "read", "--from", str(T - HOUR))

    with when("sam asks why the Seed Planner skipped Tuesday, and a read keeps it before LOBBY replies"):
        write_records(home, FOLDER, lobby, [typed("m-why", T + 60, "why did the Seed Planner skip Tuesday?", lobby)])
        at(home, T + 120)
        home.step("orders", "read")
    with and_("LOBBY's reply lands after that read, and the next read notes it"):
        write_records(home, FOLDER, lobby, [
            said("s-why", T + 180, "The watering job was parked, so the planner skipped Tuesday.", lobby)])
        home.step("orders", "read")
    with then("orders list prints the question with the reply"):
        assert "watering job was parked" in message(listed(home), "m-why")["reply"]
        plain_list = home.step("orders", "list").stdout
        assert "reply: The watering job was parked" in plain_list
    with and_("the agent's result saves the question in its own words"):
        home.step("orders", "result", "m-why", "none", "--asks", "Why the Seed Planner skipped Tuesday",
                  "--answer", "The watering job was parked")

    with when("sam's next message is no question, and LOBBY says more after it"):
        write_records(home, FOLDER, lobby, [typed("m-thanks", T + 300, "thanks, that helps", lobby),
                                            said("s-thanks", T + 360, "Glad it helps.", lobby)])
        home.step("orders", "read")
    with then("that later text is not taken as the reply to the question"):
        home.step("orders", "result", "m-thanks", "none")
        saved = json.loads(open(os.path.join(home.state, "coordinator_orders.json"), encoding="utf-8").read())
        assert saved["results"]["m-why"]["reply"] is not None
        listing = home.step("orders", "words", "m-why").stdout
        assert "watering job was parked" in listing and "Glad it helps" not in listing

    with when("sam asks about the shed door, LOBBY replies, and the question waits on GARDEN"):
        write_records(home, FOLDER, lobby, [typed("m-door", T + 400, "is the shed door painted yet?", lobby),
                                            said("s-door", T + 420, "I asked GARDEN and will tell you.", lobby)])
        home.step("orders", "read")
        home.step("orders", "result", "m-door", "none", "--asks", "Whether the shed door is painted",
                  "--waits-on", "GARDEN", "--due", "2027-01-20", "--due-text", "before the frost")
    with then("orders list shows it under the questions still waiting, with no news yet"):
        waiting = listed(home)["questions_waiting"]
        assert [(found["id"], found["title"], found["waits_on"], found["news"]) for found in waiting] == [
            ("m-door", "Whether the shed door is painted", "GARDEN", "")]
        assert "Questions still waiting:" in home.step("orders", "list").stdout

    with when("a hub relay lands in LOBBY as a prompt, and LOBBY then names GARDEN"):
        write_records(home, FOLDER, lobby, [a_relay("r-paint", T + 500, "From GARDEN: the paint dries tomorrow", lobby),
                                            said("s-paint", T + 520, "GARDEN says the paint dries tomorrow.", lobby)])
        home.step("orders", "read")
    with then("the relay ended the reply, and LOBBY's text is the question's news"):
        words = home.step("orders", "words", "m-door").stdout
        assert "I asked GARDEN" in words and "paint dries" not in words
        assert listed(home)["questions_waiting"][0]["news"] == "GARDEN says the paint dries tomorrow."

    with when("a question's title holds markup"):
        write_records(home, FOLDER, lobby, [typed("m-bold", T + 600, "what does <b> do on the page?", lobby)])
        home.step("orders", "read")
        home.step("orders", "result", "m-bold", "none", "--asks", "What <b>bold</b> does", "--answer", "It shows as text")
    with and_("the pages are rendered, into a pages folder that does not exist yet"):
        assert not os.path.exists(os.path.join(home.state, "board", "pages"))
        rendered(home)
        questions = page(home, "questions")
    with then("the first question is answered and the second waits on GARDEN with its due day"):
        assert "Why the Seed Planner skipped Tuesday" in part_of(questions, "answered")
        assert "The watering job was parked" in part_of(questions, "answered")
        waits = part_of(questions, "waiting")
        assert "Whether the shed door is painted" in waits and "GARDEN" in waits
        assert "2027-01-20" in waits and "before the frost" in waits
    with and_("the markup shows as text, and the page ends with the leave-out section"):
        assert "What &lt;b&gt;bold&lt;/b&gt; does" in questions and "<b>bold" not in questions
        assert parts_in(questions)[-1] == "left_out"
        assert "Left out on purpose" in part_of(questions, "left_out")

    with when("a later result gives the answer, and a done result after it names no question"):
        home.step("orders", "result", "m-door", "none", "--answer", "Painted, it dries tomorrow")
        home.step("orders", "result", "m-door", "done", "--proof", "https://example.com/door-photo")
        rendered(home)
        questions = page(home, "questions")
    with then("the question moved to answered and kept its title"):
        assert "Whether the shed door is painted" in part_of(questions, "answered")
        assert "Painted, it dries tomorrow" in part_of(questions, "answered")
        assert "Whether the shed door is painted" not in (part_of(questions, "waiting") or "")
        assert listed(home)["questions_waiting"] == []

    with when("a made-up hand-made page of 300 questions is imported"):
        made = {"questions": [{"title": f"Old question {number}", "answer": f"Old answer {number}",
                               "day": "2026-12-01"} for number in range(1, 301)]}
        made["questions"][0] = {"title": "Old question 1", "waits_on": "SHED", "day": "2026-12-01",
                                "links": [{"label": "notes", "url": "https://example.com/notes"}]}
        path = os.path.join(home.root, "questions-import.json")
        home.write_json(path, made)
        home.step("board", "page", "import", "questions", path)
    with then("each becomes a result with no order, and the page shows all 300"):
        saved = json.loads(open(os.path.join(home.state, "coordinator_orders.json"), encoding="utf-8").read())
        imported = {key: value for key, value in saved["results"].items() if key.startswith("imported-")}
        assert len(imported) == 300 and {value["result"] for value in imported.values()} == {"none"}
        assert not any(found["id"].startswith("imported-") for found in listed(home)["open"])
        rendered(home)
        questions = page(home, "questions")
        assert all(f"Old question {number}" in questions for number in range(1, 301))
        assert "Old question 1" in part_of(questions, "waiting") and "SHED" in part_of(questions, "waiting")
        assert "https://example.com/notes" in questions
    with and_("a second import adds none"):
        home.step("board", "page", "import", "questions", path)
        saved = json.loads(open(os.path.join(home.state, "coordinator_orders.json"), encoding="utf-8").read())
        assert len([key for key in saved["results"] if key.startswith("imported-")]) == 300
    with and_("an unknown field stops an import with a clear line and saves nothing"):
        home.write_json(path, {"questions": [{"title": "Odd", "colour": "red"}]})
        refused = home.step("board", "page", "import", "questions", path, check=False)
        assert refused.returncode != 0 and "colour" in refused.stderr


def write_ledger(home, lines):
    path = os.path.join(home.root, ".claude", "projects", FOLDER, "ledger.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


def test_feedback_from_all_time_groups_by_kind_counts_repeats_and_shows_each_lessons_fix_state(home, chats):
    with given("the coordinator is on, LOBBY runs, and a lesson water-plan came back once since it was learned"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        lobby = SESSIONS.get("LOBBY", "LOBBY")
        rules = os.path.join(home.root, ".claude", "CLAUDE.md")
        os.makedirs(os.path.dirname(rules), exist_ok=True)
        with open(rules, "w", encoding="utf-8") as handle:
            handle.write("Water the beans before the planner runs.\n")
        ledger = write_ledger(home, [
            "## LOBBY",
            "### What the user wants",
            "- Struggle 2027-01-02 the planner forgets the beans",
            '- Learned 2027-01-01 [water-plan] file "~/.claude/CLAUDE.md" rule "Water the beans" when "planning" '
            'proof "m-f1"',
            "- Correction again 2027-01-10 [water-plan] the beans were dry again"])
        home.step("orders", "read", "--from", str(T - HOUR))
    with when("the pages are rendered before any feedback"):
        rendered(home)
    with then("the feedback page says it has nothing yet and still ends with the leave-out section"):
        empty = page(home, "feedback")
        assert "Nothing here yet" in plain(empty)
        assert parts_in(empty)[-1] == "left_out"

    with when("the store gets three Struggles in one group, one in another, a Praise and a Wish"):
        words = {"m-f1": "the planner forgot the beans", "m-f2": "beans dry again", "m-f3": "no water for the beans",
                 "m-f4": "the night alarm woke me", "m-f5": "love the clear tables", "m-f6": "I want a phone view"}
        write_records(home, FOLDER, lobby, [typed(key, T + 60 * number, value, lobby)
                                            for number, (key, value) in enumerate(words.items(), 1)])
        at(home, T + HOUR)
        home.step("orders", "read")
        for key in ("m-f1", "m-f2", "m-f3"):
            home.step("orders", "result", key, "none", "--feedback", "struggle", "--group", "watering plan",
                      "--quote", "the beans went dry", "--lesson", "water-plan")
        home.step("orders", "result", "m-f4", "none", "--feedback", "struggle", "--group", "night alarms",
                  "--quote", "an alarm woke me")
        home.step("orders", "result", "m-f5", "none", "--feedback", "praise", "--group", "clear tables",
                  "--quote", "the tables are clear")
        home.step("orders", "result", "m-f6", "none", "--feedback", "wish", "--group", "phone view",
                  "--quote", "a page for the phone")
    with then("orders list prints the feedback groups, so a repeat reuses its group"):
        groups = {found["group"]: (found["kind"], found["count"]) for found in listed(home)["feedback_groups"]}
        assert groups == {"watering plan": ("struggle", 3), "night alarms": ("struggle", 1),
                          "clear tables": ("praise", 1), "phone view": ("wish", 1)}
        assert "Feedback groups:" in home.step("orders", "list").stdout

    with when("the pages are rendered again"):
        before = state_files(home)
        with open(ledger, encoding="utf-8") as handle:
            ledger_before = handle.read()
        rendered(home)
        feedback = page(home, "feedback")
    with then("the Struggle group shows as said 3 times with its lesson's fix state, above the smaller group"):
        struggles = part_of(feedback, "struggle")
        assert "watering plan" in struggles and "said 3 times" in struggles and "came back" in struggles
        assert struggles.index("watering plan") < struggles.index("night alarms")
    with and_("the page groups by kind and ends with the leave-out section"):
        assert "clear tables" in part_of(feedback, "praise") and "phone view" in part_of(feedback, "wish")
        assert parts_in(feedback)[-1] == "left_out"
    with and_("the render changed no store and left LOBBY's What the user wants list as it was"):
        assert state_files(home) == before
        with open(ledger, encoding="utf-8") as handle:
            assert handle.read() == ledger_before

    with when("a made-up file of hand-made groups is imported"):
        path = os.path.join(home.root, "feedback-import.json")
        home.write_json(path, {"groups": [
            {"kind": "goal", "group": "calm mornings", "quote": "I want calm mornings", "count": 4, "day": "2026-11-02"},
            {"kind": "struggle", "group": "watering plan", "quote": "the beans again", "count": 2, "day": "2026-11-05"}]})
        home.step("board", "page", "import", "feedback", path)
        home.step("board", "page", "import", "feedback", path)
    with then("it wrote one result per group, once, and the counts add up on the page"):
        saved = json.loads(open(os.path.join(home.state, "coordinator_orders.json"), encoding="utf-8").read())
        assert len([key for key in saved["results"] if key.startswith("imported-")]) == 2
        rendered(home)
        feedback = page(home, "feedback")
        assert "said 4 times" in part_of(feedback, "goal")
        assert "said 5 times" in part_of(feedback, "struggle")
    with and_("an unknown kind stops it with a clear line"):
        home.write_json(path, {"groups": [{"kind": "rant", "group": "x", "quote": "y", "count": 1, "day": "2026-11-02"}]})
        refused = home.step("board", "page", "import", "feedback", path, check=False)
        assert refused.returncode != 0 and "rant" in refused.stderr


def garden_and_shed(home, chats):
    """GARDEN has a working row and a row that needs the user, SHED a parked row that waits on a delivery, the
    store one open order with its row, two messages with no result and one question that waits on SHED."""
    coordinator_on(home)
    at(home, T)
    chats.start("LOBBY", title="LOBBY", live=True, commands=True)
    garden = chats.start("GARDEN", title="GARDEN", live=True, commands=True)
    shed = chats.start("SHED", title="SHED", live=True, commands=True)
    lobby = SESSIONS.get("LOBBY", "LOBBY")
    in_chat(home, garden, "board", "task", "now", "sow the carrots")
    ask(home, garden, "seed brand")
    in_chat(home, shed, "board", "task", "later", "fix the gate", "--waits-for", "the hinge delivery")
    home.step("orders", "read", "--from", str(T - HOUR))
    write_records(home, FOLDER, lobby, [typed("m-beans", T + 60, "water the beans every morning", lobby),
                                        typed("m-a", T + 120, "the fence looks fine", lobby),
                                        typed("m-b", T + 180, "nice weather today", lobby),
                                        typed("m-ask", T + 240, "did the gate parts ship?", lobby)])
    at(home, T + HOUR)
    home.step("orders", "read")
    home.step("orders", "result", "m-beans", "open", "--row", "water the beans", "--chat", "GARDEN")
    home.step("orders", "result", "m-ask", "none", "--asks", "Whether the gate parts shipped", "--waits-on", "SHED")
    return garden, shed


def own_claude_folder(home):
    """One own skill, one broken skill, one hook and one other plugin, in the fake Claude folder."""
    claude = os.path.join(home.root, ".claude")
    skill = os.path.join(claude, "skills", "seed-notes", "SKILL.md")
    os.makedirs(os.path.dirname(skill), exist_ok=True)
    with open(skill, "w", encoding="utf-8") as handle:
        handle.write("---\nname: seed-notes\ndescription: Notes about the seeds sam keeps.\n---\n\nBody.\n")
    os.makedirs(os.path.join(claude, "skills", "broken-skill", "SKILL.md"), exist_ok=True)
    settings_path = os.path.join(claude, "settings.json")
    settings = json.load(open(settings_path, encoding="utf-8")) if os.path.exists(settings_path) else {}
    settings.setdefault("hooks", {}).setdefault("PreToolUse", []).append(
        {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/garden-guard.py"}]})
    settings.setdefault("enabledPlugins", {})["star-pilot@example"] = True
    home.write_json(settings_path, settings)
    plugin = os.path.join(home.root, "star-pilot-plugin")
    home.write_json(os.path.join(plugin, ".claude-plugin", "plugin.json"),
                    {"name": "star-pilot", "description": "Plots the stars for Star Pilot."})
    installed = os.path.join(claude, "plugins", "installed_plugins.json")
    data = json.load(open(installed, encoding="utf-8")) if os.path.exists(installed) else {"version": 2, "plugins": {}}
    data.setdefault("plugins", {})["star-pilot@example"] = [{"scope": "user", "installPath": plugin}]
    home.write_json(installed, data)


def test_where_things_stand_shows_rows_only_by_their_lines_and_the_features_list_shows_hub_and_own_items(home, chats):
    with given("GARDEN and SHED have rows, the store has an open order and two messages with no result"):
        garden, _ = garden_and_shed(home, chats)
        own_claude_folder(home)
        home.step("off", "demo_gate")
    with when("orders list is read"):
        rows = {(found["chat"], found["row"]) for found in listed(home)["rows_not_read"]}
    with then("it names every open row with no line yet"):
        assert {("GARDEN", "sow the carrots"), ("GARDEN", "seed brand"), ("GARDEN", "water the beans"),
                ("SHED", "fix the gate")} <= rows
        assert "Rows not read yet:" in home.step("orders", "list").stdout
    with when("orders row gives GARDEN's rows their names and SHED's row a neutral line"):
        home.step("orders", "row", "GARDEN: sow the carrots", "sow the carrots", "GARDEN: seed brand", "seed brand",
                  "GARDEN: water the beans", "water the beans", "SHED: fix the gate", "a repair waits on a delivery")
        rendered(home)
        orders = page(home, "orders")
    with then("the page shows the four state sections with owner chats, and SHED's row only by its line"):
        assert "seed brand" in part_of(orders, "needs_you") and "GARDEN" in part_of(orders, "needs_you")
        assert "sow the carrots" in part_of(orders, "working")
        assert "water the beans" in part_of(orders, "next")
        assert "a repair waits on a delivery" in part_of(orders, "parked") and "SHED" in part_of(orders, "parked")
        assert "fix the gate" not in orders and "hinge" not in orders
    with and_("it counts the messages not sorted yet and the open orders"):
        assert "2 messages not sorted yet" in plain(orders)
        assert listed(home)["rows_not_read"] == []
    with and_("an item from an order carries that order's time"):
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        from hub import pages
        ledgers = {"session-garden": (T, [{"text": "water the beans", "state": "queued", "time": T + 60}])}
        made = pages.order_items(ledgers, {}, lambda session, row: row, lambda session: "GARDEN", 0,
                                 lambda key, **values: key)
        assert [found["time"] for found in made] == [T + 60]
    with when("GARDEN adds a row no agent has read yet"):
        in_chat(home, garden, "board", "task", "add", "rake the leaves")
        rendered(home)
        orders = page(home, "orders")
    with then("it shows as a row not read yet, never by its name"):
        assert "a row not read yet" in part_of(orders, "next") and "rake the leaves" not in orders

    with when("the features page is read"):
        features = page(home, "features")
    with then("it lists each hub part with what it does and whether it is on"):
        hub_parts = part_of(features, "hub_parts")
        assert "chat_board on Shows every Claude Code chat as busy" in hub_parts
        assert "demo_gate off A made-up guard for the tests" in hub_parts
    with and_("the user's own skill, hook and plugin, each by what it says on disk, and the broken skill left out"):
        assert "seed-notes" in part_of(features, "own_skills")
        assert "Notes about the seeds sam keeps." in part_of(features, "own_skills")
        assert "broken-skill" not in part_of(features, "own_skills")
        assert "PreToolUse" in part_of(features, "own_hooks") and "garden-guard.py" in part_of(features, "own_hooks")
        assert "Plots the stars for Star Pilot." in part_of(features, "own_plugins")

    with when("board page open is asked for the Where things stand page"):
        opened = fake_openers(home)
        home.step("board", "page", "open", "orders")
    with then("the local copy, which refreshes itself, was opened"):
        assert open(opened, encoding="utf-8").read().strip() == page_file(home, "orders", local=True)
        with open(page_file(home, "orders", local=True), encoding="utf-8") as handle:
            assert 'http-equiv="refresh"' in handle.read()
        assert 'http-equiv="refresh"' not in page(home, "orders")

    with when("the switch chat_board.pages.orders is turned off and the pages render again"):
        home.step("off", "chat_board.pages.orders")
        os.unlink(page_file(home, "orders"))
        os.unlink(page_file(home, "questions"))
        rendered(home)
    with then("only that page stops"):
        assert not os.path.exists(page_file(home, "orders"))
        assert os.path.exists(page_file(home, "questions"))


def test_the_same_data_gives_the_same_page_byte_for_byte_a_day_later(home, chats):
    with given("the stores of the Where things stand scenario, with a question that waits on SHED"):
        garden_and_shed(home, chats)
        home.step("orders", "row", "SHED: fix the gate", "a repair waits on a delivery")
    with when("the pages render, the clock moves a day and an hour, and they render again"):
        rendered(home)
        first = {kind: open(page_file(home, kind), "rb").read() for kind in KINDS}
        at(home, T + 2 * HOUR + DAY)
        rendered(home)
        second = {kind: open(page_file(home, kind), "rb").read() for kind in KINDS}
        today = datetime.date.fromtimestamp(T + 2 * HOUR + DAY).isoformat()
    with then("each of the four files is the same byte for byte and gives one hash"):
        assert first == second
        assert {kind: hashlib.sha256(data).hexdigest() for kind, data in first.items()} == \
            {kind: hashlib.sha256(data).hexdigest() for kind, data in second.items()}
        assert "Whether the gate parts shipped" in part_of(first["questions"].decode(), "waiting")
    with and_("no page holds the render time or an age, and only the owner can read each file"):
        for kind, data in second.items():
            text = data.decode()
            assert not re.search(r"\bago\b", plain(text)) and today not in text, kind
            if kind != "features":  # the parts' own texts may name a time of day
                assert not re.search(r"\d{2}:\d{2}", plain(text)), kind
            assert stat.S_IMODE(os.stat(page_file(home, kind)).st_mode) == 0o600

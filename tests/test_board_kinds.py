"""Board rows with kinds, and no timer (one board for everything).

A row is work, needs you (a question the user answers by its short name) or later (never on the band). Nothing
ends a row on its own. Only its chat (done or drop), the user's answer or the coordinator's drop on the user's
word ends it. An ended row shows a day and then leaves the board, and its ledger goes 7 days after its last row
ended. Chats are real stand-in processes, and the clock is HUB_NOW, because real days cannot pass in a test.
"""
import json
import os
import sys
import time

import pytest

from chats import SESSIONS, Chats
from conftest import DASH, PLUGIN
from steps import and_, given, then, when

T = 1_800_000_000
HOUR = 3600
DAY = 86400
NOT_DONE = "(closed, not done)"
OLD_FLAGS = ("chat_board.tasks.auto_close", "chat_board.instructions.auto_close_rule")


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


def in_chat(home, chat, *args, check=True):
    """Run a hub step as the chat's own child, at the clock in HUB_NOW, the way `board task` runs in a chat."""
    code, out, err = chat.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), *args])
    if check:
        assert code == 0, out + err
    return out if check else (code, out, err)


def ledger_path(home, name):
    return os.path.join(home.state, "board", "tasks", SESSIONS.get(name, name) + ".json")


def tasks_of(home, name):
    return json.loads(read(ledger_path(home, name)))["tasks"]


def row(home, name, words):
    """The chat's open row of that text, else its last row of that text."""
    rows = [task for task in tasks_of(home, name) if task["text"] == words]
    return next((task for task in rows if task["state"] not in ("done", "dropped", "answered")), rows[-1])


def columns(home):
    return {column["state"]: column["tasks"]
            for column in json.loads(home.step("board", "tasks", "--json").stdout)["columns"]}


def coordinator_on(home):
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    home.step("on", "chat_board")


def ask(home, chat, name, *extra, check=True):
    return in_chat(home, chat, "board", "task", "ask", name, "--question", f"Which way for {name}?",
                   "--option", "go on", "the work goes on", "--option", "stop", "nothing changes", *extra, check=check)


def round_for(home, name):
    """The message of stalled work that one check hands to that chat, or None (rounds_for)."""
    return rounds_for(home, name)[0]


def rounds_for(home, *names):
    """The message of stalled work that one check, as the mod runs it in a busy LOBBY at the clock in HUB_NOW, hands
    to each named chat, or None, in the order named. Every message it hands out is reported delivered, as the mod
    does."""
    before = home.env.pop("HUB_TEST_NOW", None)
    home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(home.env["HUB_NOW"])))
    try:
        found = json.loads(home.step_from_mod("check", "--session", SESSIONS["LOBBY"], "--json", "--busy").stdout)
        for send in found.get("sends", []):
            home.step_from_mod("check", "sent", send["id"], str(send["attempt"]), "delivered")
    finally:
        home.env.pop("HUB_TEST_NOW")
        if before is not None:
            home.env["HUB_TEST_NOW"] = before
    texts = {send["session"]: send["text"] for send in found.get("sends", [])}
    return [texts.get(SESSIONS.get(name, name)) for name in names]


def test_rows_of_every_kind_stay_open_30_days_and_only_done_drop_and_an_answer_end_them(home, chats):
    with given("the coordinator and the chat board are on, LOBBY is the coordinator, and DOCS runs"):
        coordinator_on(home)
        at(home, T)
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
    with and_("DOCS has a queued, a working, a later and a waiting row, and then exits, so its card leaves"):
        in_chat(home, docs, "board", "task", "add", "check the export")
        in_chat(home, docs, "board", "task", "now", "rerun the sync")
        in_chat(home, docs, "board", "task", "later", "tidy the notes")
        in_chat(home, docs, "board", "task", "ask", "deck order", "--question", "Which deck goes first?",
                "--option", "swap it", "the new deck opens", "--option", "keep it", "no change")
        chats.send("DOCS", "SessionEnd", reason="exit")
    with when("30 days pass, with starts, prompts and the coordinator's check on days around each old deadline"):
        for day in (1, 6, 7, 8, 13, 14, 15, 30):
            at(home, T + day * DAY)
            chats.start("WEB", title="WEB")
            chats.send("WEB", "UserPromptSubmit", prompt="carry on")
            chats.send("LOBBY", "UserPromptSubmit", prompt="status")
            home.step("board", "--json")
    with then("every row keeps its state and time, and none is marked closed"):
        assert [(task["text"], task["state"], task["time"]) for task in tasks_of(home, "DOCS")] == [
            ("check the export", "queued", T), ("rerun the sync", "working", T), ("tidy the notes", "later", T),
            ("deck order", "needs_you", T)]
        assert not any("closed" in task for task in tasks_of(home, "DOCS"))
    with when("DOCS comes back, so its card is on the board again"):
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
        shown = columns(home)
    with then("each row shows under its own kind, and the waiting row carries its question and options"):
        assert list(shown) == ["needs_you", "working", "queued", "later", "done", "closed"]
        assert shown["needs_you"] == [{
            "text": "deck order", "chat": "DOCS", "from": "hub", "question": "Which deck goes first?",
            "options": [{"label": "swap it", "leads": "the new deck opens"}, {"label": "keep it", "leads": "no change"}],
            "kind": "decision", "asked": T}]
        assert [task["text"] for task in shown["working"]] == ["rerun the sync"]
        assert [task["text"] for task in shown["queued"]] == ["check the export"]
        assert [task["text"] for task in shown["later"]] == ["tidy the notes"]
    with when("DOCS finishes one row and drops another, and LOBBY records the user's answer to the waiting row"):
        in_chat(home, docs, "board", "task", "done", "rerun the sync", "--session", SESSIONS["DOCS"])
        in_chat(home, docs, "board", "task", "drop", "check the export", "--session", SESSIONS["DOCS"])
        forward = in_chat(home, lobby, "board", "task", "answer", "deck order", "swap it", "--pick", "swap it")
    with then("each ended row keeps the state it had before, and the answer keeps the words, the pick and LOBBY"):
        ended = T + 30 * DAY
        assert row(home, "DOCS", "rerun the sync") == {
            "text": "rerun the sync", "state": "done", "time": ended, "from": "hub", "was": "working"}
        assert row(home, "DOCS", "check the export")["state"] == "dropped"
        assert row(home, "DOCS", "check the export")["was"] == "queued"
        answered = row(home, "DOCS", "deck order")
        assert (answered["state"], answered["was"], answered["answer"], answered["pick"], answered["by"]) == \
            ("answered", "needs_you", "swap it", "swap it", "LOBBY")
    with and_("the step prints where to send the answer, in the user's words, with the undo"):
        assert 'The waiting row "deck order" of DOCS is answered, and LOBBY recorded it.' in forward
        assert 'needs you "deck order"): swap it".' in forward
        assert 'board task reopen \'deck order\' --chat=DOCS' in forward
    with and_("the later row stays open, and the three ended rows show under done for a day"):
        shown = columns(home)
        assert [task["text"] for task in shown["later"]] == ["tidy the notes"]
        assert sorted((task["text"], task.get("state", "done")) for task in shown["done"]) == [
            ("check the export", "dropped"), ("deck order", "answered"), ("rerun the sync", "done")]
    with when("25 hours pass"):
        at(home, T + 31 * DAY + HOUR)
        shown = columns(home)
    with then("the ended rows leave the board, and the later row is still there"):
        assert shown["done"] == [] and [task["text"] for task in shown["later"]] == ["tidy the notes"]


def test_a_gone_chats_file_stays_while_any_row_is_open_and_goes_7_days_after_its_last_row_ended(home, chats):
    with given("the chat board is on, and the settings still switch the old close off"):
        home.install()
        home.step("on", "chat_board")
        data = home.settings()
        data.setdefault("flags", {}).update({name: {"by": "user", "value": "off"} for name in OLD_FLAGS})
        home.write_json(home.user_file, data)
        at(home, T)
    with and_("API has one queued row and WEB only a waiting row, and both exit"):
        api = chats.start("API", title="API", live=True, commands=True)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, api, "board", "task", "add", "check the export")
        ask(home, web, "deploy window")
        chats.send("API", "SessionEnd", reason="exit")
        chats.send("WEB", "SessionEnd", reason="exit")
    with and_("a gone chat's ledger holds only rows the old timer closed, and another file is broken"):
        folder = os.path.join(home.state, "board", "tasks")
        home.write_json(os.path.join(folder, "old.json"), {"session": "old", "time": T, "tasks": [
            {"text": "write the notes", "state": "done", "time": T, "closed": "unchanged 7 days", "told": True}]})
        with open(os.path.join(folder, "half.json"), "w", encoding="utf-8") as handle:
            handle.write('{"tasks": [{"text": "cut')
    with when("8 days later the board is read"):
        at(home, T + 8 * DAY)
        board = home.step("board", "--json", check=False)
    with then("the board reads with no error, the open ledgers stay, and the ended one is gone"):
        assert board.returncode == 0, board.stderr
        assert os.path.exists(ledger_path(home, "API")) and os.path.exists(ledger_path(home, "WEB"))
        assert not os.path.exists(os.path.join(folder, "old.json"))
        assert os.path.exists(os.path.join(folder, "half.json"))
    with when("API comes back, finishes its row on day 8 and exits, and the board is read on day 15"):
        api = chats.start("API", title="API", live=True, commands=True)
        in_chat(home, api, "board", "task", "done", "check the export", "--session", SESSIONS["API"])
        chats.send("API", "SessionEnd", reason="exit")
        at(home, T + 15 * DAY)
        home.step("board", "--json")
    with then("API's ledger stays, since its last row ended under 7 days ago"):
        assert row(home, "API", "check the export")["state"] == "done"
    with when("the board is read on day 15 and two hours"):
        at(home, T + 15 * DAY + 2 * HOUR)
        home.step("board", "--json")
    with then("API's ledger is gone, and WEB's waiting row is still kept"):
        assert not os.path.exists(ledger_path(home, "API"))
        assert row(home, "WEB", "deploy window")["state"] == "needs_you"
    with when("WEB comes back 30 days after it left"):
        at(home, T + 30 * DAY)
        chats.start("WEB", title="WEB")
    with then("its waiting row is on the board again"):
        assert [task["text"] for task in columns(home)["needs_you"]] == ["deploy window"]


def test_a_chat_asks_by_name_the_coordinator_answers_drops_or_reopens_it_and_bad_names_are_refused(home, chats):
    with given("the coordinator and the chat board are on, and LOBBY, WEB and DOCS run"):
        coordinator_on(home)
        at(home, T)
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
    with when("WEB asks \"deck order\" with a header, a preview, quotes and braces"):
        in_chat(home, web, "board", "task", "ask", "deck order", "--question", 'Which "deck" {first}?',
                "--option", "swap it", "the new deck opens", "--preview", "new, old", "--option", "keep it", "no change",
                "--header", "Deck order")
    with then("the row waits on the user with its question, header and options, the preview on its option"):
        asked = row(home, "WEB", "deck order")
        assert asked["state"] == "needs_you" and asked["question"] == 'Which "deck" {first}?'
        assert asked["header"] == "Deck order" and asked["kind"] == "decision" and asked["asked"] == T
        assert asked["options"] == [{"label": "swap it", "leads": "the new deck opens", "preview": "new, old"},
                                    {"label": "keep it", "leads": "no change"}]
    with when("DOCS asks an approval for DOCS's own row, asked two hours before"):
        in_chat(home, docs, "board", "task", "ask", "release notes", "--question", "May I publish the notes?",
                "--option", "Yes, publish", "the notes go out", "--approval", "--asked-at",
                time.strftime("%Y-%m-%d %H:%M", time.localtime(T - 2 * HOUR)))
    with then("the row is an approval with the earlier asked time"):
        approval = row(home, "DOCS", "release notes")
        assert approval["kind"] == "approval" and approval["asked"] == T - 2 * HOUR
    bad = {"yes": ("--question", "Go?", "--option", "go", "it goes"),
           "42": ("--question", "Go?", "--option", "go", "it goes"),
           "one two three four five six seven": ("--question", "Go?", "--option", "go", "it goes"),
           "deck": ("--question", "Go?", "--option", "go", "it goes"),
           "Deck Order": ("--question", "Go?", "--option", "go", "it goes"),
           "font choice": ("--option", "go", "it goes"),
           "font size": ("--question", "Go?")}
    for name, extra in bad.items():
        with when(f"WEB asks \"{name}\", which is a bare reply, digits, too long, inside or equal to another name, "
                  "or lacks a question or an option"):
            code, out, err = in_chat(home, web, "board", "task", "ask", name, *extra, check=False)
        with then("it is refused with every name rule, the open names, and no row is added"):
            assert code == 1, out
            assert f'hub did not add the waiting row "{name}".' in err
            assert '"deck order"' in err and '"release notes"' in err
            assert sum(1 for task in tasks_of(home, "WEB") if task["state"] == "needs_you") == 1
    with when("WEB asks with a header over 12 characters"):
        code, _, err = in_chat(home, web, "board", "task", "ask", "font choice", "--question", "Which font?",
                               "--option", "serif", "a serif font", "--header", "A very long header", check=False)
    with then("it is refused and names the limit"):
        assert code == 1 and "12 characters" in err
    with when("LOBBY answers an unknown name, and drops and reopens names WEB has no row for"):
        missing = [in_chat(home, lobby, "board", "task", verb, "deck ordr", *rest, check=False)
                   for verb, rest in (("answer", ("swap it",)), ("drop", ("--chat", "WEB")),
                                      ("reopen", ("--chat", "WEB")))]
    with then("each is refused with the row-not-found line, and nothing changes"):
        assert [code for code, _, _ in missing] == [1, 1, 1]
        assert all('found no row named "deck ordr"' in err for _, _, err in missing)
        assert row(home, "WEB", "deck order")["state"] == "needs_you"
    with when("LOBBY answers \"deck order\" by name in other case, and DOCS records the answer to its approval"):
        forward = in_chat(home, lobby, "board", "task", "answer", "Deck Order", "swap", "it")
        own = in_chat(home, docs, "board", "task", "answer", "release notes", "yes, publish", "--chat", "DOCS")
    with then("each answer keeps who recorded it, and the forward line names that chat"):
        assert row(home, "WEB", "deck order")["by"] == "LOBBY" and row(home, "WEB", "deck order")["answer"] == "swap it"
        assert row(home, "DOCS", "release notes")["by"] == "DOCS"
        assert "of WEB is answered, and LOBBY recorded it." in forward
        assert "of DOCS is answered, and DOCS recorded it." in own
    with when("LOBBY reopens the answered row with --chat WEB"):
        in_chat(home, lobby, "board", "task", "reopen", "deck order", "--chat", "WEB")
    with then("it waits on the user again with its question and options, and the answer is gone"):
        reopened = row(home, "WEB", "deck order")
        assert reopened["state"] == "needs_you" and "answer" not in reopened and "by" not in reopened
        assert reopened["question"] == 'Which "deck" {first}?' and len(reopened["options"]) == 2
    with when("LOBBY drops it with --chat WEB, and reopens it as later"):
        in_chat(home, lobby, "board", "task", "drop", "deck order", "--chat", "WEB")
        dropped = row(home, "WEB", "deck order")["state"]
        in_chat(home, lobby, "board", "task", "reopen", "deck order", "--chat", "WEB", "--as", "later")
    with then("the drop ended it, and the reopen brought it back as later"):
        assert dropped == "dropped" and row(home, "WEB", "deck order")["state"] == "later"
    with given("WEB's ledger also holds a row the old timer closed"):
        data = json.loads(read(ledger_path(home, "WEB")))
        data["tasks"].append({"text": "old check", "state": "done", "time": T, "closed": "unchanged 7 days",
                              "told": True})
        home.write_json(ledger_path(home, "WEB"), data)
    with when("LOBBY reopens it"):
        in_chat(home, lobby, "board", "task", "reopen", "old check", "--chat", "WEB")
    with then("it comes back as later, with no closed mark"):
        reopened = row(home, "WEB", "old check")
        assert reopened["state"] == "later" and "closed" not in reopened and "told" not in reopened
    with when("WEB names a chat that is not on the board"):
        code, _, err = in_chat(home, web, "board", "task", "add", "x", "--chat", "NOPE", check=False)
    with then("it is refused and points at the board"):
        assert code == 1 and "NOPE" in err


def test_the_band_shows_waiting_rows_first_later_rows_never_and_counts_the_open_rows_that_did_not_fit_by_kind():
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import board

    def rows(state, count, prefix):
        return [{"text": f"{prefix} {number}", "state": state, "time": T} for number in range(count)]

    with given("a busy chat with 2 waiting, 6 working, 3 done and 4 later rows"):
        tasks = rows("needs_you", 2, "ask") + rows("working", 6, "run") + rows("done", 3, "old") + \
            rows("later", 4, "someday")
        card = {"session": "a", "name": "SETUP", "state": "busy", "shown_tasks": tasks, "tasks": tasks}
    with when("the band's task rows are built"):
        band = board.band_tasks({"cards": [card]})
    with then("it shows the 2 waiting rows and 2 working rows, and the count line names the 4 running rows left"):
        assert [row["state"] for row in band["rows"]] == ["needs_you", "needs_you", "working", "working"]
        assert band["more"] == 4 and band["more_line"] == "+4 running · /hub board tasks"
        assert not any("someday" in row["line"] for row in band["rows"])
    with when("the chat has 200 working rows and 50 later rows"):
        crowded = rows("working", 200, "run") + rows("later", 50, "someday")
        band = board.band_tasks({"cards": [dict(card, shown_tasks=crowded, tasks=crowded)]})
    with then("the band shows 4 and counts the 196 running rows left"):
        assert len(band["rows"]) == 4 and band["more"] == 196
        assert band["more_line"] == "+196 running · /hub board tasks"
    with when("a chat has only later and done rows"):
        quiet = rows("later", 3, "someday") + rows("done", 2, "old")
        band = board.band_tasks({"cards": [dict(card, shown_tasks=quiet, tasks=quiet)]})
    with then("the band shows the done rows and counts nothing more"):
        assert [row["state"] for row in band["rows"]] == ["done", "done"] and band["more_line"] is None


def test_an_older_install_upgrades_cleanly_and_rows_the_old_timer_closed_still_read_closed_not_done(home, chats):
    home.install()
    home.step("on", "chat_board")
    for value in ("on", "off"):
        with given(f"an install whose settings switch the old close and its rule {value}"):
            data = home.settings()
            data.setdefault("flags", {}).update({name: {"by": "user", "value": value} for name in OLD_FLAGS})
            home.write_json(home.user_file, data)
        with when("hub applies"):
            applied = home.step("apply", check=False)
        with then("apply works, logs no error, and no list, screen or doctor names either switch"):
            assert applied.returncode == 0, applied.stderr
            assert home.errors() == ""
            listed = json.dumps(home.show("--all")["flags"])
            doctor = home.step("doctor", check=False)
            assert not [name for name in OLD_FLAGS if name in listed + doctor.stdout + doctor.stderr]
    with given("DOCS runs, and its ledger holds a done row and a row the old timer closed and told"):
        at(home, T)
        chats.start("DOCS", title="DOCS")
        home.write_json(ledger_path(home, "DOCS"), {"session": SESSIONS["DOCS"], "time": T, "tasks": [
            {"text": "fix login", "state": "done", "time": T},
            {"text": "check the export", "state": "done", "time": T, "closed": "unchanged 7 days", "told": True}]})
    with then("every view shows the closed row as closed, not done, and never as plain done"):
        marker = text(home, "chat_board", "closed_marker.md", task="check the export")
        assert marker == f"check the export {NOT_DONE}"
        for view in (("board", "tasks", "--plain"), ("board", "--plain"), ("board", "show", "DOCS", "--plain")):
            shown = home.step(*view).stdout
            assert shown.count("check the export") == shown.count(marker), view
        assert columns(home)["closed"] == [{"text": "check the export", "chat": "DOCS", "from": "hub",
                                            "closed": "unchanged 7 days"}]
    with when("the user changes another value, so hub writes the settings file"):
        home.step("set", "tuner.tune.every_hours", "48")
    with then("the file no longer holds either switch"):
        assert not [name for name in OLD_FLAGS if name in home.settings()["flags"]]


def test_the_coordinator_names_stale_work_never_later_rows_and_lists_each_waiting_row_once(home, chats):
    with given("the coordinator and the chat board are on, LOBBY is the coordinator, and WEB runs"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY")
        web = chats.start("WEB", title="WEB", live=True, commands=True)
    with and_("WEB works on one row, keeps one for later, and asks five rows"):
        in_chat(home, web, "board", "task", "now", "ship the export")
        in_chat(home, web, "board", "task", "later", "tidy the notes")
        names = ["deck order", "deploy window", "retry limit", "font choice", "launch date"]
        for name in names:
            ask(home, web, name)
    with when("the user types in LOBBY"):
        first = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
    with then("the new-rows line shows each waiting row once in full, with its chat, question and options"):
        assert "New rows wait on the user, and each shows here only once." in first
        for name in names:
            assert f'"{name}" from WEB' in first and f"Which way for {name}?" in first
        assert '"go on" (the work goes on)' in first and '"stop" (nothing changes)' in first
    with and_("no row holds up work, so no line asks for a dialog"):
        assert "Open a question dialog now" not in first
    with when("the user types again, and eleven times more when the rows are 4 hours old"):
        later = [chats.send("LOBBY", "UserPromptSubmit", prompt="and now?").context]
        at(home, T + 4 * HOUR)
        later += [chats.send("LOBBY", "UserPromptSubmit", prompt=f"round {number}").context for number in range(11)]
    with then("no row is shown again, for the list or for a dialog"):
        assert not any(f'"{name}" from WEB' in context for context in later for name in names)
        assert not any("New rows wait on the user" in context or "Open a question dialog now" in context
                       for context in later)
    with when("the clock goes back an hour before the rows, WEB asks a sixth row, and the user types"):
        at(home, T - HOUR)
        ask(home, web, "budget cap")
        sixth = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
    with then("the sixth row alone shows for the list, and six open rows bring no dialog line"):
        assert '"budget cap" from WEB' in sixth and '"deck order" from WEB' not in sixth
        assert "New rows wait on the user" in sixth and "Open a question dialog now" not in sixth
    with when("two days later the check runs"):
        at(home, T + 2 * DAY)
        stale = round_for(home, "WEB")
    with then("WEB's own round names the stale working row, and never the later row or a waiting row as stale work"):
        assert '"ship the export" (2d)' in stale
        assert "tidy the notes" not in stale and '"deck order" (' not in stale
        assert "closes in" not in stale
    with and_("the user's prompt in LOBBY names none of them as stale work"):
        in_lobby = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
        assert "ship the export" not in in_lobby and "tidy the notes" not in in_lobby
    with when("a ledger breaks, WEB asks a seventh row, and the user types again"):
        with open(os.path.join(home.state, "board", "tasks", "half.json"), "w", encoding="utf-8") as handle:
            handle.write('{"tasks": [{"text": "cut')
        ask(home, web, "sign color")
        broken = chats.send("LOBBY", "UserPromptSubmit", prompt="again").context
    with then("the new row still shows, with no error and no em dash"):
        assert '"sign color" from WEB' in broken and '"deck order" from WEB' not in broken
        assert home.errors() == "" and DASH not in broken + first


def dialog(chats, question):
    """A question dialog in LOBBY that the user answered."""
    chats.send("LOBBY", "PostToolUse", "AskUserQuestion", {"questions": [{"question": question}]},
               tool_response={"answers": {question: "go on"}})


def test_a_question_that_holds_up_work_is_named_so_it_goes_to_a_dialog_at_once_and_one_that_holds_nothing_may_wait(
        home, chats):
    with given("LOBBY is the coordinator, and WEB and DOCS run"):
        coordinator_on(home)
        at(home, T)
        chats.start("LOBBY", title="LOBBY")
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        docs = chats.start("DOCS", title="DOCS", live=True, commands=True)
    with and_("WEB asks two rows, and its morning check and a DOCS row wait for the first, one running already"):
        ask(home, web, "unfollow ok")
        ask(home, web, "font choice")
        in_chat(home, web, "board", "task", "add", "morning check", "--after", "YOU: unfollow ok")
        in_chat(home, docs, "board", "task", "add", "post the notes", "--after", "WEB: unfollow ok")
        in_chat(home, docs, "board", "task", "add", "draft the notes", "--after", "WEB: unfollow ok")
        in_chat(home, docs, "board", "task", "now", "draft the notes")
    with and_("a later row and a second question wait for it too, which hold up no work now"):
        in_chat(home, docs, "board", "task", "later", "tidy the index", "--after", "WEB: unfollow ok")
        ask(home, docs, "post time", "--after", "WEB: unfollow ok")
    with when("the user types in LOBBY"):
        first = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
    with then("the dialog line names the first row alone, with the steps it holds up, the waiting ones only, chat first"):
        assert "Open a question dialog now, in this same turn" in first
        unfollow = first.split("rows that wait on the user: ")[1].split(". Each one holds up work")[0]
        assert unfollow.startswith('"unfollow ok" from WEB') and unfollow.count('" from ') == 1, unfollow
        assert unfollow.endswith(', and it holds up DOCS "post the notes", WEB "morning check"'), unfollow
        assert not any(step in unfollow for step in ("draft the notes", "tidy the index", "post time"))
    with and_("the row that holds up nothing goes on the list, with no such mark"):
        listed = first.split("The rows are ")[1].split(". Their names")[0]
        assert '"font choice" from WEB' in listed
        assert "holds up" not in listed and "unfollow ok" not in listed
    with when("a dialog asks the first row, the user types again, and WEB gives a new step a row after the other"):
        dialog(chats, "May I unfollow? (unfollow ok)")
        again = chats.send("LOBBY", "UserPromptSubmit", prompt="and now?").context
        in_chat(home, web, "board", "task", "add", "set the font", "--after", "YOU: font choice")
        held_later = chats.send("LOBBY", "UserPromptSubmit", prompt="and now?").context
        dialog(chats, "Which font choice?")
        after_that = chats.send("LOBBY", "UserPromptSubmit", prompt="and now?").context
    with then("no row shows again until the second one holds up work, then it is named for a dialog until one asks it"):
        assert not any(line in again + after_that for line in ("New rows wait on the user", "Open a question dialog now"))
        assert "Open a question dialog now" in held_later and "New rows wait on the user" not in held_later
        assert '"font choice" from WEB' in held_later and 'and it holds up WEB "set the font"' in held_later
        assert '"unfollow ok" from WEB' not in held_later
    with when("DOCS finishes its waiting row anyway, and the user is back after being away"):
        in_chat(home, docs, "board", "task", "done", "post the notes")
        home.step("away", "set", "lunch")
        home.step("away", "clear")
        back = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
    with then("the dialog line names both rows, each with only the steps that still wait"):
        rows = back.split("rows that wait on the user: ")[1].split(". Each one holds up work")[0].split("; ")
        unfollow, font = (next(row for row in rows if row.startswith(f'"{name}" from WEB'))
                          for name in ("unfollow ok", "font choice"))
        assert unfollow.endswith(', and it holds up WEB "morning check"'), unfollow
        assert font.endswith(', and it holds up WEB "set the font"'), font
        assert home.errors() == "" and DASH not in back + first


def test_the_user_sets_when_unchanged_rows_are_named_and_a_bad_value_keeps_the_default(home, chats):
    unchanged, outside_hours = "coordinator.task_sweep.unchanged_hours", "coordinator.task_sweep.outside_hours"

    def round_after(start, hours):
        at(home, start + hours * HOUR)
        return round_for(home, "WEB")

    def ended(row):
        """WEB ends the row, and the next check settles its round, so the next row gets a round of its own."""
        in_chat(home, web, "board", "task", "done", row)
        assert round_for(home, "WEB") is None

    def set_in_file(flag, value):
        data = home.settings()
        data["flags"][flag] = {"by": "user", "value": value}
        home.write_json(home.user_file, data)
    with given("LOBBY is the coordinator, and WEB works on one row"):
        coordinator_on(home)
        nudge = read(os.path.join(home.plugin, "parts", "coordinator", "text", "start_nudge.md")).strip()
        nudge = nudge.format(name="LOBBY")
        at(home, T)
        chats.start("LOBBY", title="LOBBY")
        web = chats.start("WEB", title="WEB", live=True, commands=True)
        in_chat(home, web, "board", "task", "now", "ship the export")
    with when("the check runs 3 hours later, with the time at its default of 4 hours"):
        early = round_after(T, 3)
    with then("WEB gets no round for the row"):
        assert early is None
    with when("the user sets the time to 2 hours"):
        home.step("set", unchanged, "2")
        lowered = round_after(T, 3)
    with then("WEB's round names the row with how long it stood still"):
        assert '"ship the export" (3h)' in lowered
    with when("WEB ends it and works on a new row, and the user raises the time to 48 hours"):
        ended("ship the export")
        start = T + 4 * HOUR
        at(home, start)
        in_chat(home, web, "board", "task", "now", "ship the import")
        home.step("set", unchanged, "48")
    with then("the row gets no round after 30 hours, and one after 49"):
        assert round_after(start, 30) is None
        assert '"ship the import" (2d)' in round_after(start, 49)
        ended("ship the import")
    for number, bad in enumerate(("soon", 0, -2, True, None, [5])):
        with when(f"the settings file holds {bad!r} for the time, and WEB works on a new row"):
            set_in_file(unchanged, bad)
            start, row = T + (3 + number) * DAY, f"ship part {number}"
            at(home, start)
            in_chat(home, web, "board", "task", "now", row)
            quiet, due = round_after(start, 3), round_after(start, 5)
        with then("the round comes at the default, 4 hours, and the other lines of a prompt stay"):
            assert quiet is None, bad
            assert f'"{row}" (5h)' in due, bad
            prompt = chats.send("LOBBY", "UserPromptSubmit", prompt="status").context
            assert nudge in prompt and row not in prompt, bad
            assert home.errors() == "", bad
            ended(row)
    with when("the unchanged time is 2 hours, and WEB adds a row that waits for something outside the board"):
        home.step("set", unchanged, "2")
        start = T + 10 * DAY
        at(home, start)
        in_chat(home, web, "board", "task", "add", "print the sign", "--waits-for", "the printer")
    with then("the row follows the time for outside waits, 8 hours by default, and not the one the user set"):
        assert round_after(start, 3) is None
    with when("the user sets the time for outside waits to 2 hours"):
        home.step("set", outside_hours, "2")
        outside = round_after(start, 3)
    with then("WEB's round names the row with its wait, at the time the user set"):
        assert '"print the sign" (3h, waits for the printer)' in outside
        ended("print the sign")
    with when("the settings file holds an endless time, and WEB works on a new row"):
        set_in_file(unchanged, float("inf"))
        start = T + 11 * DAY
        at(home, start)
        in_chat(home, web, "board", "task", "now", "ship the sign")
        month, later = round_after(start, 719), round_after(start, 721)
    with then("the row still gets its round after 720 hours, the most a user can set"):
        assert month is None
        assert '"ship the sign" (' in later
        assert home.errors() == ""

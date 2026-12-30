"""A miss the daily orders check finds, or a correction, becomes one Learn row, and its recorded lesson is the signal.

`orders result <id> none --first asked` or `--correction` adds one row named "Learn the rule behind message <id> with
hub-learn" to the chat the message was typed in. `orders words <id>` prints the message's words, read again from its
chat file. `orders list` then judges each row by the ledger in its chat's project folder: followed once a Learned or
"Correction again" line quotes the message, not followed once the row is dropped, gone, done with no such line or
open for 7 days. The tuner offers turning the rows off in their own words. The chats are made up: LOBBY is the
coordinator, PORCH and SHED work, and each keeps its saved chat in its own project folder.
"""
import fcntl
import json
import os
import sys
import time

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when
from test_board_kinds import coordinator_on, tasks_of
from test_lost_orders import saved_store, typed, write_records
from test_setup_and_tuner import seed_outcomes, session_start, tuner_ask, turn_off_offers

T = 1_800_000_000
HOUR = 3600
DAY = 86400
FLAG = "coordinator.lost_orders.learn_rows"
FOLDERS = {"LOBBY": "-home-sam", "PORCH": "-home-sam-porch", "SHED": "-home-sam-shed"}
MOSS = "why did you not tell me Moss Market is hiring a gardener in my town?"
TOOL = "remember this, say which search tool you used"
RULE = "Join used products, city and open roles"


@pytest.fixture
def chats(home):
    started = Chats(home)
    yield started
    started.close()


def at(home, moment):
    """Both clocks: the board's and the one the ledger, the signal log and the tuner read."""
    home.env["HUB_NOW"] = str(moment)
    home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def in_chat(home, chat, *args, check=True):
    """A hub step run as the chat's own child, at the test's clock, as hub-learn runs it in that chat."""
    code, out, err = chat.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", f"HUB_TEST_NOW={home.env['HUB_TEST_NOW']}",
                               "python3", os.path.join(home.plugin, "lib", "hub_switch.py"), *args])
    if check:
        assert code == 0, out + err
    return code, out, err


def session(name):
    return SESSIONS.get(name, name)


def say(home, name, message_id, moment, words):
    write_records(home, FOLDERS[name], session(name), [typed(message_id, moment, words, session(name))])


def ledger_file(home, name):
    return os.path.join(home.root, ".claude", "projects", FOLDERS[name], "ledger.md")


def ledger_text(home, name):
    path = ledger_file(home, name)
    return open(path, encoding="utf-8").read() if os.path.exists(path) else ""


def rules_file(home, *rules):
    path = os.path.join(home.root, ".claude", "rules", "links.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("# Links\n" + "".join(f"- {rule}\n" for rule in rules))
    return "~/.claude/rules/links.md"


def learned(home, chat, name, rule, words, check=True):
    return in_chat(home, chat, "ledger", "learned", ledger_file(home, chat.name), chat.name, name,
                   "--file", "~/.claude/rules/links.md", "--rule", rule, "--when", "facts of two sources meet",
                   "--proof", words, check=check)


def found_at_source(home, name, row, said, moment):
    """The reply watch's own step when it finds an answer at the row's source. The row loses its wait outside the
    board and stays open. Prints how many answers named no row."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from hub import board; "
            "print(len(board.settle_at_source([{'chat': sys.argv[2], 'row': sys.argv[3], 'said': sys.argv[4]}], "
            "float(sys.argv[5]))[0]))")
    found = home.run([sys.executable, "-I", "-c", code, os.path.join(home.plugin, "lib"), name, row, said,
                      str(moment)])
    assert found.stdout.strip() == "0", found.stdout + found.stderr


def plugin_text(home, part, name, text):
    """Replace a text file of the test home's copy of the plugin."""
    with open(os.path.join(home.plugin, "parts", part, "text", name), "w", encoding="utf-8") as handle:
        handle.write(text)


def learn_row(message_id):
    return f"Learn the rule behind message {message_id} with hub-learn"


def rows_in(home, name):
    """The chat's rows, or none before its first row."""
    path = os.path.join(home.state, "board", "tasks", session(name) + ".json")
    return tasks_of(home, name) if os.path.exists(path) else []


def rows_named(home, name, text):
    return [task for task in rows_in(home, name) if task["text"] == text]


def signals(home):
    path = os.path.join(home.state, "signals.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line)["signal"] for line in handle if line.strip() and json.loads(line)["flag"] == FLAG]


def result(home, message_id, *extra, check=True):
    return home.step("orders", "result", message_id, "none", *extra, check=check)


def started(home, chats, *names):
    """The coordinator and the board are on, LOBBY is the coordinator, and the cutoff is set before T."""
    coordinator_on(home)
    at(home, T)
    lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
    found = {name: chats.start(name, title=name, live=True, commands=True) for name in names}
    write_records(home, FOLDERS["LOBBY"], session("LOBBY"), [typed("m-hello", T - 60, "hello", session("LOBBY"))])
    home.step("orders", "read", "--from", str(T - HOUR))
    return lobby, found


def test_a_miss_found_by_the_daily_check_adds_one_learn_row_in_its_chat_and_the_store_keeps_none_of_the_words(
        home, chats):
    with given("PORCH runs, and sam asks there why hub did not say Moss Market is hiring"):
        started(home, chats, "PORCH")
        say(home, "PORCH", "m-moss", T + HOUR, MOSS)
    with and_("sam types in a private chat too, which hub never reads"):
        home.write_json(os.path.join(home.state, "private_chats", "porch-private.json"),
                        {"id": "porch-private", "state": "running"})
        write_records(home, FOLDERS["PORCH"], "porch-private",
                      [typed("m-secret", T + HOUR, "why did you not say the shed key moved?", "porch-private")])
    with when("the daily orders agent reads and saves `none --first asked` for the Moss Market message"):
        at(home, T + 2 * HOUR)
        home.step("orders", "read")
        result(home, "m-moss", "--first", "asked")
    with then("one Learn row that names hub-learn lands in PORCH's chat"):
        [row] = rows_named(home, "PORCH", learn_row("m-moss"))
        assert row["state"] not in ("done", "dropped", "answered")
    with when("the same call runs again"):
        result(home, "m-moss", "--first", "asked")
    with then("there is still one row"):
        assert len(rows_named(home, "PORCH", learn_row("m-moss"))) == 1
    with and_("`orders words` prints the words read again from the chat file"):
        assert MOSS in home.step("orders", "words", "m-moss").stdout
    with and_("the store holds the id, the result, the first judgement and the row's name, and none of the words"):
        stored = saved_store(home)
        assert {key: stored["results"]["m-moss"][key] for key in ("result", "first", "learn_row")} == \
            {"result": "none", "first": "asked", "learn_row": learn_row("m-moss")}
        assert "Moss Market" not in json.dumps(stored)
    with and_("the private chat's message was never read, so it has no words and gets no row"):
        assert home.step("orders", "words", "m-secret", check=False).returncode == 1
        assert result(home, "m-secret", "--first", "asked", check=False).returncode == 1
        assert "m-secret" not in json.dumps(saved_store(home))
        assert not any("m-secret" in task["text"] for task in rows_in(home, "PORCH"))


def test_a_correction_gets_the_same_row_unless_hub_learn_recorded_its_lesson_that_day_and_a_short_quote_is_not_it(
        home, chats):
    with given("PORCH and SHED run, and sam types the same correction in each"):
        _, found = started(home, chats, "PORCH", "SHED")
        say(home, "PORCH", "m-tool", T + HOUR, TOOL)
        say(home, "SHED", "m-tool-shed", T + HOUR + 60, TOOL)
    with and_("SHED ran hub-learn, which wrote the rule and recorded its lesson in SHED's ledger"):
        at(home, T + 2 * HOUR)
        rules_file(home, "Say which search tool you used", "Name each tool in full")
        learned(home, found["SHED"], "search-tool", "Say which search tool you used", TOOL)
        shed_ledger = ledger_text(home, "SHED")
    with and_("PORCH's ledger has a Learned line for another lesson, whose proof is a few words inside the message"):
        learned(home, found["PORCH"], "tool-names", "Name each tool in full", "which search tool")
    with when("the daily orders agent saves `none --correction` for both, while PORCH followed the user's own skill"):
        home.step("orders", "read")
        result(home, "m-tool", "--correction")
        result(home, "m-tool-shed", "--correction")
    with then("PORCH gets one Learn row, since a quote from the middle of the message is not its lesson, and its "
              "result keeps the correction and no first judgement"):
        assert len(rows_named(home, "PORCH", learn_row("m-tool"))) == 1
        stored = saved_store(home)["results"]
        assert stored["m-tool"]["correction"] is True and stored["m-tool"].get("first") is None
    with and_("SHED's row is marked done in the store, with no board row, no new ledger line and no signal"):
        assert stored["m-tool-shed"]["learn_done"] is True
        assert rows_named(home, "SHED", learn_row("m-tool-shed")) == []
        home.step("orders", "list")
        assert ledger_text(home, "SHED") == shed_ledger and signals(home) == []
    with when("sam starts hub-learn in SHED with a correction behind it, and SHED records the lesson in the words "
              "after the skill's tags"):
        skill_words = "remember this, link each source you used"
        say(home, "SHED", "m-skill", T + 2 * HOUR + 60,
            f"<command-message>hub-learn</command-message>\n<command-name>/hub-learn</command-name>\n"
            f"<command-args>{skill_words}</command-args>")
        at(home, T + 3 * HOUR)
        rules_file(home, "Say which search tool you used", "Name each tool in full", "Link each source you used")
        learned(home, found["SHED"], "source-links", "Link each source you used", skill_words)
        home.step("orders", "read")
        result(home, "m-skill", "--correction")
    with then("its lesson counts as recorded, so SHED gets no row"):
        assert saved_store(home)["results"]["m-skill"]["learn_done"] is True
        assert rows_named(home, "SHED", learn_row("m-skill")) == []
    with when('sam quotes words in a correction in PORCH, and PORCH writes a "Correction again" line that quotes '
              "the whole message"):
        quoting = 'never say "great question" to me'
        say(home, "PORCH", "m-quote", T + 3 * HOUR + 60, quoting)
        at(home, T + 4 * HOUR)
        day = time.strftime("%Y-%m-%d", time.localtime(T + 4 * HOUR))
        in_chat(home, found["PORCH"], "ledger", "append", ledger_file(home, "PORCH"), "PORCH",
                f'- Correction again {day} [tool-names] praise words "{quoting}"')
        home.step("orders", "read")
        result(home, "m-quote", "--correction")
    with then("the line counts as its lesson, so PORCH gets no row"):
        assert saved_store(home)["results"]["m-quote"]["learn_done"] is True
        assert rows_named(home, "PORCH", learn_row("m-quote")) == []


def test_a_row_that_waits_for_a_merge_counts_once_its_lesson_lands_a_dropped_row_a_cleared_wait_and_an_ended_step(
        home, chats):
    with given("PORCH and SHED run, and the Moss Market miss got its Learn row in PORCH"):
        _, found = started(home, chats, "PORCH", "SHED")
        porch = found["PORCH"]
        say(home, "PORCH", "m-moss", T + HOUR, MOSS)
        at(home, T + 2 * HOUR)
        home.step("orders", "read")
        result(home, "m-moss", "--first", "asked")
    with when("PORCH works the row with hub-learn and records the lesson before the rule is in its file"):
        assert MOSS in in_chat(home, porch, "orders", "words", "m-moss")[1]
        code, _, err = learned(home, porch, "moss-hiring", RULE, MOSS, check=False)
    with then("`ledger learned` refuses it"):
        assert code == 1 and "moss-hiring" not in ledger_text(home, "PORCH")
    with when("the rule waits for a merge, so the row becomes a later row with its wait and source"):
        in_chat(home, porch, "board", "task", "later", learn_row("m-moss"), "--waits-for", "the shop repo merge",
                "--source", "https://example.com/shop/pull/12")
        at(home, T + 9 * DAY)
        home.step("orders", "list")
    with then("`orders list` logs nothing while it waits, even past 7 days"):
        assert signals(home) == []
    with when("the rule is written to its file and the same call records the lesson"):
        rules_file(home, RULE)
        learned(home, porch, "moss-hiring", RULE, MOSS)
        home.step("orders", "list")
        home.step("orders", "list")
    with then("one lesson is in PORCH's ledger, and the lists log one followed"):
        assert ledger_text(home, "PORCH").count("[moss-hiring]") == 1
        assert signals(home) == ["followed"]
    with when("a second miss of the same kind gets its own row, closed with a Correction again line that quotes sam"):
        again = "why did you not tell me the seed shop is hiring?"
        say(home, "PORCH", "m-seed", T + 9 * DAY + HOUR, again)
        at(home, T + 9 * DAY + 2 * HOUR)
        home.step("orders", "read")
        result(home, "m-seed", "--first", "asked")
        day = time.strftime("%Y-%m-%d", time.localtime(T + 9 * DAY + 2 * HOUR))
        in_chat(home, porch, "ledger", "append", ledger_file(home, "PORCH"), "PORCH",
                f'- Correction again {day} [moss-hiring] the seed shop job "{again}"')
        in_chat(home, porch, "board", "task", "done", learn_row("m-seed"))
        home.step("orders", "list")
    with then("it logs followed, and `ledger lessons` says the lesson had no effect"):
        assert signals(home) == ["followed", "followed"]
        assert "no effect" in home.step("ledger", "lessons", ledger_file(home, "PORCH")).stdout
    with when("a third miss gets a row in SHED, and SHED drops it"):
        say(home, "SHED", "m-third", T + 9 * DAY + 3 * HOUR, "why did you not say the tool shop is hiring?")
        at(home, T + 9 * DAY + 4 * HOUR)
        home.step("orders", "read")
        result(home, "m-third", "--first", "asked")
        in_chat(home, found["SHED"], "board", "task", "drop", learn_row("m-third"))
        home.step("orders", "list")
        home.step("orders", "list")
    with then("it logs one not followed"):
        assert signals(home) == ["followed", "followed", "not_followed"]
    with when("a fourth miss gets a later row in PORCH that waits for a merge, and 9 days on the reply watch finds "
              "the merge at its source"):
        say(home, "PORCH", "m-bulb", T + 9 * DAY + 5 * HOUR, "why did you not say the bulb shop is hiring?")
        at(home, T + 9 * DAY + 6 * HOUR)
        home.step("orders", "read")
        result(home, "m-bulb", "--first", "asked")
        in_chat(home, porch, "board", "task", "later", learn_row("m-bulb"), "--waits-for", "the bulb repo merge",
                "--source", "https://example.com/shop/pull/13")
        at(home, T + 18 * DAY)
        found_at_source(home, "PORCH", learn_row("m-bulb"), "the bulb repo merge landed", T + 18 * DAY)
        home.step("orders", "list")
    with then("the row stays a later row with no wait, and the list logs nothing on the day of the clear"):
        [row] = rows_named(home, "PORCH", learn_row("m-bulb"))
        assert row["state"] == "later" and "outside" not in row["after"] and row["after"]["cleared"]
        assert signals(home) == ["followed", "followed", "not_followed"]
    with when("7 days pass after the clear with no lesson, and the daily lists run"):
        at(home, T + 25 * DAY + HOUR)
        home.step("orders", "list")
        home.step("orders", "list")
    with then("it logs one not followed"):
        assert signals(home) == ["followed", "followed", "not_followed", "not_followed"]
    with when("a fifth miss gets a later row in PORCH that waits for a SHED row, and 8 days pass while that row is "
              "open"):
        say(home, "PORCH", "m-pots", T + 25 * DAY + 2 * HOUR, "why did you not say the pot shop is hiring?")
        at(home, T + 25 * DAY + 3 * HOUR)
        home.step("orders", "read")
        result(home, "m-pots", "--first", "asked")
        in_chat(home, found["SHED"], "board", "task", "add", "ship the pot shop fix")
        in_chat(home, porch, "board", "task", "later", learn_row("m-pots"), "--after", "SHED: ship the pot shop fix")
        at(home, T + 33 * DAY + 3 * HOUR)
        home.step("orders", "list")
    with then("the list logs nothing while the SHED row is open"):
        assert signals(home) == ["followed", "followed", "not_followed", "not_followed"]
    with when("SHED finishes its row, and 7 days later the daily lists run with no lesson"):
        in_chat(home, found["SHED"], "board", "task", "done", "ship the pot shop fix")
        home.step("orders", "list")
        at(home, T + 40 * DAY + 4 * HOUR)
        home.step("orders", "list")
        home.step("orders", "list")
    with then("it logs nothing on the day SHED finished, and one not followed 7 days later"):
        [row] = rows_named(home, "PORCH", learn_row("m-pots"))
        assert row["state"] == "later" and row["after"]["steps"]
        assert signals(home) == ["followed", "followed", "not_followed", "not_followed", "not_followed"]


def test_a_raised_first_message_gets_no_row_and_every_call_the_brief_asks_for_passes_the_parser(home, chats):
    with given("PORCH runs, and sam answers a date line hub raised"):
        started(home, chats, "PORCH")
        for message_id in ("m-date", "m-a", "m-b", "m-c", "m-d"):
            say(home, "PORCH", message_id, T + HOUR, f"thanks for the seed swap date, {message_id}")
        at(home, T + 2 * HOUR)
        home.step("orders", "read")
    with when("the daily orders agent saves `none --first raised --link moss-1`"):
        result(home, "m-date", "--first", "raised", "--link", "moss-1")
    with then("no row is added, and the store keeps the judgement and its link"):
        assert not any("m-date" in task["text"] for task in rows_in(home, "PORCH"))
        stored = saved_store(home)["results"]["m-date"]
        assert (stored["first"], stored["link"]) == ("raised", "moss-1")
    with when("`orders list` prints the brief"):
        printed = home.step("orders", "list").stdout
    with then("it holds the judgements for raised first, asked and corrections"):
        for name in ("due_orders_first.md", "due_orders_correction.md"):
            with open(os.path.join(home.plugin, "parts", "coordinator", "text", name), encoding="utf-8") as handle:
                assert handle.read().strip() in printed
        assert "--first raised --link" in printed and "--first asked" in printed and "--correction" in printed
    with and_("each call it asks for passes the parser"):
        result(home, "m-a", "--first", "raised", "--link", "moss-2")
        result(home, "m-b", "--first", "asked")
        result(home, "m-c", "--correction")
        home.step("orders", "words", "m-a")
    with when("a `--first` of any other word is given"):
        before = saved_store(home)
        wrong = result(home, "m-d", "--first", "maybe", check=False)
    with then("it exits 2 and saves nothing"):
        assert wrong.returncode == 2 and saved_store(home) == before


def test_a_month_of_learn_rows_gives_the_tuner_an_offer_in_their_own_words_and_no_candidate(home, chats):
    with given("PORCH runs, and over a month 30 messages got `--first asked`"):
        _, found = started(home, chats, "PORCH")
        porch = found["PORCH"]
        words = {f"m-{number}": f"why did you not tell me about shop number {number}?" for number in range(30)}
        for number, (message_id, text) in enumerate(words.items()):
            say(home, "PORCH", message_id, T + HOUR + number * 60, text)
        at(home, T + 2 * HOUR)
        home.step("orders", "read")
        for message_id in words:
            result(home, message_id, "--first", "asked")
    with and_("8 got a Learned line that quotes their message, and 4 were dropped"):
        rules = [f"Join shop {number} with the user's city" for number in range(8)]
        rules_file(home, *rules)
        for number, rule in enumerate(rules):
            learned(home, porch, f"shop-{number}", rule, words[f"m-{number}"])
        for number in range(8, 12):
            in_chat(home, porch, "board", "task", "drop", learn_row(f"m-{number}"))
    with when("the rest stay open 7 days after they were added, and the daily lists run"):
        at(home, T + 9 * DAY)
        home.step("orders", "list")
        home.step("orders", "list")
    with then("the lists log 8 followed and 22 not followed, each once"):
        logged = signals(home)
        assert (logged.count("followed"), logged.count("not_followed")) == (8, 22)
    with when("the agents' reminder has its own outcomes, and the next session starts"):
        seed_outcomes(home, followed=10, not_followed=20)
        session_start(home)
    with then("the tuner offers turning the Learn rows off in their own words, and the reminder in agent words"):
        reasons = {line["text"]: line["reason"] for line in turn_off_offers(home)}
        assert reasons[f"hub could turn off {FLAG}"] == "only 8 of 30 Learn rows led to a recorded lesson"
        assert reasons["hub could turn off context_budget.agent_tokens"] == \
            "only 10 of 30 agents handed back within 10 replies"
    with when("the context budget's part has no offer words, and the Learn rows' words name a field the tuner does "
              "not fill"):
        os.remove(os.path.join(home.plugin, "parts", "context_budget", "text", "followed_offer.md"))
        plugin_text(home, "coordinator", "followed_offer.md", "learn_rows=Learn rows led to a lesson in {place}\n")
    with then("the reminder keeps the agent words, and the Learn rows get their words as written"):
        reasons = {line["text"]: line["reason"] for line in turn_off_offers(home)}
        assert reasons["hub could turn off context_budget.agent_tokens"] == \
            "only 10 of 30 agents handed back within 10 replies"
        assert reasons[f"hub could turn off {FLAG}"] == "Learn rows led to a lesson in {place}"
    with and_("no candidate is picked, with turn_off on and off, since nothing sends went_ahead"):
        assert tuner_ask(home)["candidates"] == []
        home.step("off", "tuner.tune.turn_off")
        assert tuner_ask(home)["candidates"] == []


def test_a_busy_lock_an_unwritable_log_a_part_turned_off_or_a_ledger_hub_can_not_decode_never_changes_the_list(
        home, chats):
    with given("PORCH and SHED run, and a miss got its Learn row in PORCH 8 days ago"):
        lobby, _ = started(home, chats, "PORCH", "SHED")
        say(home, "PORCH", "m-moss", T + HOUR, MOSS)
        at(home, T + 2 * HOUR)
        home.step("orders", "read")
        result(home, "m-moss", "--first", "asked")
        at(home, T + 10 * DAY)
        quiet = home.step("orders", "list", "--json").stdout
    with when("the test holds the store lock while `orders list` runs"):
        quiet_signals = signals(home)
        say(home, "PORCH", "m-next", T + 10 * DAY, MOSS + " again")
        at(home, T + 10 * DAY + HOUR)
        result(home, "m-next", "--first", "asked", check=False)  # m-next is not read yet, so this is refused
        with open(os.path.join(home.state, "coordinator_orders.lock"), "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            busy = home.step("orders", "list", "--json", check=False)
            fcntl.flock(lock, fcntl.LOCK_UN)
    with then("it prints the same list, exits 0 and logs nothing"):
        assert quiet_signals == ["not_followed"]
        assert busy.returncode == 0 and busy.stdout == quiet and signals(home) == ["not_followed"]
    with when("a second row is due while the signal log can not be written"):
        home.step("orders", "read")
        result(home, "m-next", "--first", "asked")
        at(home, T + 18 * DAY)
        log = os.path.join(home.state, "signals.jsonl")
        listed = home.step("orders", "list", "--json").stdout
        os.chmod(log, 0o444)
        unwritable = home.step("orders", "list", "--json", check=False)
        os.chmod(log, 0o644)
    with then("the list and its exit 0 stay as they are, and the row is logged once the log can be written"):
        assert unwritable.returncode == 0 and unwritable.stdout == listed
        home.step("orders", "list")
        home.step("orders", "list")
        assert signals(home) == ["not_followed", "not_followed"]
    with when("learn.lessons is off, or the Learn rows are turned off from the coordinator chat"):
        say(home, "PORCH", "m-off", T + 18 * DAY, "why did you not say the shop moved?")
        say(home, "PORCH", "m-off-2", T + 18 * DAY + 60, "remember this, name the shop")
        at(home, T + 18 * DAY + HOUR)
        home.step("orders", "read")
        home.step("off", "learn.lessons")
        result(home, "m-off", "--first", "asked")
        home.step("on", "learn.lessons")
        in_chat(home, lobby, "off", FLAG)
        result(home, "m-off-2", "--correction")
        at(home, T + 30 * DAY)
        home.step("orders", "list")
    with then("both results are saved, with no row and no signal"):
        stored = saved_store(home)["results"]
        assert stored["m-off"]["first"] == "asked" and stored["m-off-2"]["correction"] is True
        assert not any("m-off" in task["text"] for task in rows_in(home, "PORCH"))
        assert signals(home) == ["not_followed", "not_followed"]
    with when("the Learn rows are on again, PORCH's ledger holds bytes hub can not decode, and a miss in PORCH is "
              "saved as open with a row for SHED while a miss in SHED gets its Learn row"):
        home.step("on", FLAG)
        with open(ledger_file(home, "PORCH"), "wb") as handle:
            handle.write(b"## PORCH\n\xff\xfe\n")
        say(home, "PORCH", "m-fence", T + 30 * DAY, "why did you not say the fence shop is hiring?")
        say(home, "SHED", "m-gate", T + 30 * DAY + 60, "why did you not say the gate shop is hiring?")
        at(home, T + 30 * DAY + HOUR)
        home.step("orders", "read")
        fence = home.step("orders", "result", "m-fence", "open", "--row", "fix the fence", "--chat", "SHED",
                          "--first", "asked", check=False)
        result(home, "m-gate", "--first", "asked")
    with then("the result is saved, and SHED's row and PORCH's Learn row both land"):
        assert fence.returncode == 0, fence.stderr
        assert saved_store(home)["results"]["m-fence"]["row"] == "fix the fence"
        assert len(rows_named(home, "SHED", "fix the fence")) == 1
        assert len(rows_named(home, "PORCH", learn_row("m-fence"))) == 1
    with when("both Learn rows stay open 7 days, and the daily lists run"):
        at(home, T + 38 * DAY)
        home.step("orders", "list")
        home.step("orders", "list")
    with then("each logs one not followed, so the ledger hub can not decode stops neither"):
        assert signals(home) == ["not_followed"] * 4

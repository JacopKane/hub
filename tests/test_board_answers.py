"""Answers by name (one board for everything).

A chat asks the user with `board task ask "<name>"`. When the user types a message in the coordinator chat that
names a waiting row, hub records the answer and tells the coordinator where to send it, in the user's words, with
reopen as the undo. Loose words never pick a row, only the user's own typed words count, and a row put off with
`board task defer` leaves the band and the waiting lines until its date. Chats are real stand-in processes, and
the clock is HUB_NOW.
"""
import json
import os
import re
import sys
import time

import pytest

from chats import SESSIONS, Chats
from conftest import DASH, PLUGIN
from steps import and_, given, then, when

T = 1_800_000_000
HOUR = 3600
DAY = 86400
TYPED = "the user's typed message"
NOTHING = "names no waiting row, so hub recorded nothing"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(home, moment):
    home.env["HUB_NOW"] = str(moment)


def local(moment, shape="%Y-%m-%d %H:%M"):
    return time.strftime(shape, time.localtime(moment))


def in_chat(home, chat, *args, check=True):
    """Run a hub step as the chat's own child, at the clock in HUB_NOW, the way `board task` runs in a chat."""
    code, out, err = chat.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), *args])
    if check:
        assert code == 0, out + err
    return out if check else (code, out, err)


def tasks_of(home, name):
    with open(os.path.join(home.state, "board", "tasks", SESSIONS[name] + ".json"), encoding="utf-8") as handle:
        return json.load(handle)["tasks"]


def row(home, name, words):
    return next(task for task in reversed(tasks_of(home, name)) if task["text"] == words)


def states(home, name):
    return {task["text"]: task["state"] for task in tasks_of(home, name)}


def ask(home, chat, name, *options, approval=False):
    pairs = [part for label in options for part in ("--option", label, f"the work goes on with {label}")]
    return in_chat(home, chat, "board", "task", "ask", name, "--question", f"Which way for {name}?", *pairs,
                   *(["--approval"] if approval else []))


def typed(chats, words, chat="LOBBY", **extra):
    result = chats.send(chat, "UserPromptSubmit", prompt=words, **extra)
    assert result.output.get("decision") != "block"
    return result.context


def start(home, chats, web_name="WEB"):
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    home.step("on", "chat_board")
    at(home, T)
    lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
    web = chats.start("WEB", title=web_name, live=True, commands=True)
    return lobby, web


def test_a_chat_name_with_shell_signs_never_runs_when_the_coordinator_copies_the_undo(home, chats):
    odd_name = '-WEB"; touch owned; echo "$(touch owned)'
    with given("a chat whose name holds quotes, a semicolon and a command substitution asks a row"):
        lobby, web = start(home, chats, web_name=odd_name)
        ask(home, web, "user's deck", "swap it", "keep it")
    with when("the user answers it, and the coordinator runs the suggested undo in a shell as it stands"):
        context = typed(chats, "user's deck: swap it")
        assert states(home, "WEB")["user's deck"] == "answered"
        undo = re.search(r"undo it with `(.+?)`\.", context).group(1)
        code, out, err = lobby.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "bash", "-c", f"cd '{home.root}'; {undo}"])
    with then("the undo reopens that row, and nothing in the name ran"):
        assert code == 0, out + err
        assert states(home, "WEB")["user's deck"] == "needs_you"
        assert not os.path.exists(os.path.join(home.root, "owned"))


def test_the_user_answers_two_rows_by_name_in_one_message_and_the_third_stays_open(home, chats):
    with given("LOBBY is the coordinator, and WEB asks three rows"):
        lobby, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        ask(home, web, "retry limit", "three", "five")
        ask(home, web, "font choice", "serif", "sans")
    with when("the user types two answers by name, in other case and with punctuation, over three lines"):
        context = typed(chats, "Deck Order: swap it.\n  retry LIMIT - five\nand tell them today")
    with then("both rows are answered with the user's words, the picked label and who recorded them"):
        deck, retry = row(home, "WEB", "deck order"), row(home, "WEB", "retry limit")
        assert (deck["state"], deck["answer"], deck["pick"], deck["by"]) == ("answered", "swap it.", "swap it", TYPED)
        assert (retry["state"], retry["answer"], retry["by"]) == ("answered", "five and tell them today", TYPED)
        assert "pick" not in retry
    with and_("the coordinator gets one forward line each, in the user's words and lines, with reopen as the undo"):
        assert f'The waiting row "deck order" of WEB is answered, and {TYPED} recorded it.' in context
        assert f'"From the user ({local(T)}, needs you "deck order"): swap it."' in context
        assert 'needs you "retry limit"): five\nand tell them today"' in context
        assert 'board task reopen \'deck order\' --chat=WEB' in context
        assert 'board task reopen \'retry limit\' --chat=WEB' in context
    with and_("the third row stays open, the still-open line names it, and no typed time follows an answer"):
        assert states(home, "WEB")["font choice"] == "needs_you"
        assert 'The rows still waiting on the user are "font choice" (WEB).' in context
        assert "The user typed this message at" not in context
    with when("the match was wrong, and LOBBY runs the undo"):
        in_chat(home, lobby, "board", "task", "reopen", "retry limit", "--chat", "WEB")
    with then("the row waits on the user again with no answer"):
        reopened = row(home, "WEB", "retry limit")
        assert reopened["state"] == "needs_you" and "answer" not in reopened and "by" not in reopened
    with when("the user types only a label that one decision has"):
        context = typed(chats, "Sans")
    with then("that decision is answered with the label picked"):
        assert (row(home, "WEB", "font choice")["state"], row(home, "WEB", "font choice")["pick"]) == ("answered", "sans")
        assert 'needs you "font choice"): Sans"' in context
    with when("WEB asks two more, and the user's message names two open rows inside a sentence"):
        ask(home, web, "budget cap", "low", "high")
        ask(home, web, "launch date", "monday", "friday")
        several = typed(chats, "I am not sure yet about budget cap and launch date")
    with then("nothing is recorded, and the several line names both"):
        assert {name: states(home, "WEB")[name] for name in ("budget cap", "launch date")} == \
            {"budget cap": "needs_you", "launch date": "needs_you"}
        assert "names several waiting rows" in several and '"budget cap"' in several and '"launch date"' in several
        assert "is answered" not in several
    with when("the user types a message that names no row"):
        plain = typed(chats, "what is the weather like")
    with then("nothing is recorded, and the coordinator gets the typed time and every open row"):
        assert "is answered" not in plain and NOTHING not in plain
        assert f"The user typed this message at {local(T)}." in plain
        assert all(f'"{name}" (WEB)' in plain for name in ("retry limit", "budget cap", "launch date"))
        assert home.errors() == "" and DASH not in plain


def test_loose_words_never_pick_a_row(home, chats):
    with given("WEB asks two decisions and one approval"):
        _, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        ask(home, web, "retry limit", "three", "five")
        ask(home, web, "release day", "yes, ship friday", "wait a week", approval=True)
        before = states(home, "WEB")
    for words in ("yes", "ok", "2", "Approve.", "swap", "keep", "yes, ship friday", "the first one please"):
        with when(f'the user types "{words}"'):
            context = typed(chats, words)
        with then("every row stays open, and nothing is answered"):
            assert states(home, "WEB") == before
            assert "is answered" not in context
    with when("a bare reply comes"):
        bare = typed(chats, "yes")
    with then("the unclear line names the open rows and asks the coordinator to act only on its own last ask"):
        assert f'The user\'s reply "yes" {NOTHING}' in bare and '"release day" (WEB)' in bare
    with when("the approval's own label comes"):
        label = typed(chats, "yes, ship friday")
    with then("it is unclear too, since an approval counts only by its name"):
        assert NOTHING in label
    with when("only one decision is left open, and the user types words without its name"):
        in_chat(home, web, "board", "task", "drop", "retry limit")
        in_chat(home, web, "board", "task", "drop", "release day")
        lone = typed(chats, "go with the new deck")
    with then("the lone decision stays open"):
        assert states(home, "WEB")["deck order"] == "needs_you" and "is answered" not in lone


def test_only_the_users_own_typed_message_in_the_coordinator_answers_and_nothing_blocks_it(home, chats):
    with given("WEB asks two rows"):
        lobby, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        ask(home, web, "font choice", "serif", "sans")
    marked = [
        '<task-notification id="job-1">deck order: swap it</task-notification>',
        "<system-reminder>deck order: swap it</system-reminder>",
        "Another Claude session says deck order: swap it",
        '<agent-message from="worker">deck order: swap it</agent-message>',
        '<cross-session-message from="WEB">deck order: swap it</cross-session-message>',
        "[Cross-session idle notice] WEB is idle. deck order: swap it",
        "[Cross-session delivery notice] WEB did not get it. deck order: swap it",
    ]
    for words in marked:
        with when(f"LOBBY gets a prompt that starts {words[:24]!r}"):
            context = typed(chats, words)
        with then("nothing is answered"):
            assert states(home, "WEB")["deck order"] == "needs_you" and "is answered" not in context
    with when("the user types the answer in WEB, and an agent in LOBBY sends it"):
        typed(chats, "deck order: swap it", chat="WEB")
        typed(chats, "deck order: swap it", agent_id="agent-1", agent_type="worker")
    with then("nothing is answered"):
        assert states(home, "WEB")["deck order"] == "needs_you"
    with when("the switch is off, and the user types the answer in LOBBY"):
        home.step("off", "coordinator.answer_match")
        off = typed(chats, "deck order: swap it")
    with then("nothing is answered, and no line comes"):
        assert states(home, "WEB")["deck order"] == "needs_you" and "is answered" not in off
    with when("the switch is on again, a ledger is broken, and the user types the answer"):
        home.step("on", "coordinator.answer_match")
        with open(os.path.join(home.state, "board", "tasks", "half.json"), "w", encoding="utf-8") as handle:
            handle.write('{"tasks": [{"text": "cut')
        answered = typed(chats, "deck order: swap it")
    with then("the answer is recorded, with no error"):
        assert states(home, "WEB")["deck order"] == "answered" and "is answered" in answered
        assert home.errors() == ""
    with when("WEB records an answer by hand"):
        forward = in_chat(home, web, "board", "task", "answer", "font choice", "serif", "--pick", "serif")
    with then("the forward line names WEB as the one who recorded it"):
        assert 'The waiting row "font choice" of WEB is answered, and WEB recorded it.' in forward
        assert row(home, "WEB", "font choice")["by"] == "WEB"
    with when("the user types once more, with no row open"):
        quiet = typed(chats, "thanks")
    with then("only the typed time comes, with no answer or still-open line"):
        assert f"The user typed this message at {local(T)}." in quiet
        assert "still waiting" not in quiet and "is answered" not in quiet


def ledger_path(home, name):
    return os.path.join(home.state, "board", "tasks", SESSIONS[name] + ".json")


def test_an_answer_reaches_its_chat_whole_and_never_goes_to_the_wrong_row(home, chats):
    whole = "swap it" + ", and keep the old cover" * 30
    with given("LOBBY is the coordinator, and WEB asks two rows"):
        lobby, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        ask(home, web, "retry limit", "three", "five")
    with when("the user types an answer of more than 600 characters over two lines"):
        context = typed(chats, f"deck order: {whole}\nthen tell the team")
    with then("the row keeps a short copy, and the forward line carries every word, line break included"):
        kept = row(home, "WEB", "deck order")["answer"]
        assert len(kept) == 600 and kept.endswith("…")
        assert f'needs you "deck order"): {whole}\nthen tell the team"' in context
    with when("a step outside any chat, such as the user's own terminal, records a long answer"):
        forward = home.step("board", "task", "answer", "retry limit", "five" + ", then wait an hour" * 40).stdout
    with then("the forward line names an unknown chat as the one who recorded it, never a chat on the board"):
        assert 'The waiting row "retry limit" of WEB is answered, and an unknown chat recorded it.' in forward
        assert row(home, "WEB", "retry limit")["by"] == "an unknown chat"
    with and_("it carries every word too"):
        assert "five" + ", then wait an hour" * 40 + '"' in forward
    with given("WEB asks two more rows, and a line the coordinator gets fails after the match"):
        ask(home, web, "font choice", "serif", "sans")
        ask(home, web, "budget cap", "low", "high")
        still_open = os.path.join(home.plugin, "parts", "coordinator", "text", "answer_still_open.md")
        os.rename(still_open, still_open + ".gone")
    with when("the user answers one of them by name"):
        failed = typed(chats, "font choice: serif")
    with then("the row is not marked answered, since its chat would never get the words"):
        assert row(home, "WEB", "font choice")["state"] == "needs_you" and "is answered" not in failed
    with when("the line works again, and the user answers once more"):
        os.rename(still_open + ".gone", still_open)
        answered = typed(chats, "font choice: serif")
    with then("the row is answered, and its forward line comes"):
        assert row(home, "WEB", "font choice")["state"] == "answered" and "is answered" in answered
    with when("API asks a row of the same name, and LOBBY tries to reopen WEB's answered one"):
        api = chats.start("API", title="API", live=True, commands=True)
        ask(home, api, "font choice", "serif", "sans")
        code, _, err = in_chat(home, lobby, "board", "task", "reopen", "font choice", "--chat", "WEB", check=False)
    with then("the reopen is refused with its reason, so two waiting rows never share a name"):
        assert code == 1 and "did not reopen" in err and '"font choice" (API)' in err
        assert row(home, "WEB", "font choice")["state"] == "answered"
    with when("a ledger written by hand, as an older hub could, holds a second waiting row of that name"):
        twin = dict(row(home, "API", "font choice"), time=T)
        with open(ledger_path(home, "DOCS"), "w", encoding="utf-8") as handle:
            json.dump({"session": SESSIONS["DOCS"], "name": "DOCS", "tasks": [twin]}, handle)
        shared = typed(chats, "font choice: sans")
    with then("nothing is recorded, and the several line names both rows"):
        assert row(home, "API", "font choice")["state"] == "needs_you"
        assert row(home, "DOCS", "font choice")["state"] == "needs_you"
        assert "names several waiting rows" in shared and '"font choice" (API)' in shared
        assert '"font choice" (DOCS)' in shared and "is answered" not in shared
    with and_("the typed time comes, since nothing was answered"):
        assert f"The user typed this message at {local(T)}." in shared
    with when("every row is ended, and the user types a message"):
        in_chat(home, web, "board", "task", "drop", "budget cap")
        in_chat(home, api, "board", "task", "drop", "font choice")
        os.unlink(ledger_path(home, "DOCS"))
        quiet = typed(chats, "how is the deploy going")
    with then("the coordinator still gets the time the user typed it, and no still-open line"):
        assert f"The user typed this message at {local(T)}." in quiet and "still waiting" not in quiet
        assert home.errors() == "" and DASH not in quiet


def test_a_row_put_off_leaves_the_band_and_the_waiting_lines_until_then(home, chats):
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import board

    def band(moment):
        card = {"name": "WEB", "state": "needs_you", "shown_tasks": tasks_of(home, "WEB")}
        found = board.band_tasks({"cards": [card], "time": moment})
        return [line["line"] for line in (found or {"rows": []})["rows"]]

    with given("WEB asks two rows"):
        lobby, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        ask(home, web, "font choice", "serif", "sans")
        typed(chats, "status")
    with when("LOBBY puts a row off to a past date"):
        code, _, err = in_chat(home, lobby, "board", "task", "defer", "deck order", "--until", local(T - DAY, "%Y-%m-%d"),
                               check=False)
    with then("it is refused with one short line, and the row is not put off"):
        assert code == 1 and err.strip().count("\n") == 0 and "--until" in err and "nothing changed" in err
        assert "until" not in row(home, "WEB", "deck order")
    with when("LOBBY puts it off to tomorrow, and the user types"):
        tomorrow = local(T + DAY, "%Y-%m-%d")
        in_chat(home, lobby, "board", "task", "defer", "deck order", "--until", tomorrow)
        context = typed(chats, "status")
    with then("the row keeps waiting, but leaves the band and the still-open line"):
        assert row(home, "WEB", "deck order")["state"] == "needs_you"
        assert row(home, "WEB", "deck order")["until"] == time.mktime(time.strptime(tomorrow, "%Y-%m-%d"))
        assert not any("deck order" in line for line in band(T)) and any("font choice" in line for line in band(T))
        assert "deck order" not in context and '"font choice" (WEB)' in context
    with when("the user types only its label"):
        label = typed(chats, "swap it")
    with then("the put-off row is not picked"):
        assert row(home, "WEB", "deck order")["state"] == "needs_you" and "is answered" not in label
    with when("LOBBY puts the other row off to a time later today"):
        later = local(T + 2 * HOUR)
        in_chat(home, lobby, "board", "task", "defer", "font choice", "--until", later)
        hidden = typed(chats, "status")
    with then("neither row shows on the band or in the waiting lines"):
        assert band(T) == [] and "font choice" not in hidden and "deck order" not in hidden
    with when("that time comes, and at 4 hours the user types"):
        at(home, T + 4 * HOUR)
        back = typed(chats, "status")
    with then("the row is back on the band and in the still-open line, and its wait counts from that time"):
        assert any("font choice" in line for line in band(T + 4 * HOUR))
        assert '"font choice" (WEB)' in back and "deck order" not in back
        assert "rows wait on the user, the oldest for" not in back
    with when("the clock goes back to before the rows were asked, and the user types"):
        at(home, T - HOUR)
        behind = typed(chats, "status")
    with then("nothing shows a negative wait"):
        assert " -" not in behind and "for -" not in behind and home.errors() == ""
    with when("the next day comes, and the user answers the first row by its name"):
        at(home, T + DAY + HOUR)
        answered = typed(chats, "deck order: keep it")
    with then("it is answered, and reopen clears its date"):
        assert row(home, "WEB", "deck order")["state"] == "answered" and "is answered" in answered
        in_chat(home, lobby, "board", "task", "reopen", "deck order", "--chat", "WEB")
        assert "until" not in row(home, "WEB", "deck order")
    with when("LOBBY puts a row off while the user is away, and the user answers it by its name"):
        in_chat(home, lobby, "board", "task", "defer", "deck order", "--until", local(T + 3 * DAY))
        by_name = typed(chats, "deck order: swap it")
    with then("a put-off row is still answered by its name"):
        assert row(home, "WEB", "deck order")["state"] == "answered" and "is answered" in by_name


def test_later_puts_a_waiting_row_off_and_hub_brings_it_back_until_the_user_answers(home, chats):
    with given("WEB asks three rows, and one of them offers to wait as its own option"):
        lobby, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        ask(home, web, "font choice", "serif", "sans")
        ask(home, web, "site move", "today", "Later this month")
        typed(chats, "status")
    with when("the user types later for each row in one message"):
        context = typed(chats, "deck order: later\nfont choice: not now, thanks\nsite move: later")
    with then("the first two still wait, put off for 4 hours, and the third is answered, since later is its option"):
        assert states(home, "WEB") == {"deck order": "needs_you", "font choice": "needs_you", "site move": "answered"}
        assert [row(home, "WEB", name)["until"] for name in ("deck order", "font choice")] == [T + 4 * HOUR] * 2
        assert 'put off the waiting row "deck order" of WEB with the words "later"' in context
        assert f"hub brings it back at {local(T + 4 * HOUR)}" in context
        assert "board task defer 'deck order' --until '<time>' --chat WEB" in context
        assert "board task answer 'deck order' '<what the user chose>' --chat WEB`" in context
        assert "any single quote inside the words written as '\\''" in context
        assert context.count("is answered") == 1 and "rows still waiting on the user" not in context
    with when("the user types after 1 hour, and again after 5 hours"):
        at(home, T + HOUR)
        quiet = typed(chats, "status")
        at(home, T + 5 * HOUR)
        back = typed(chats, "status")
    with then("the rows are quiet at first, and then come back with their question"):
        assert "deck order" not in quiet and "font choice" not in quiet
        assert 'asking "Which way for deck order?"' in back and 'asking "Which way for font choice?"' in back
    with when("LOBBY records later for one row and a real answer for the other"):
        said = in_chat(home, lobby, "board", "task", "answer", "deck order", "Later.", "--chat", "WEB")
        in_chat(home, lobby, "board", "task", "answer", "font choice", "serif", "--chat", "WEB")
    with then("the first is put off once more, and the second is answered"):
        assert row(home, "WEB", "deck order")["until"] == T + 9 * HOUR and "put off the waiting row" in said
        assert states(home, "WEB")["deck order"] == "needs_you" and states(home, "WEB")["font choice"] == "answered"
        assert home.errors() == ""


def test_the_later_line_quotes_a_chat_name_that_holds_shell_signs(home, chats):
    with given("a chat with a command in its name asks a row"):
        start(home, chats)
        risky = chats.start("API", title='A"$(touch x)', live=True, commands=True)
        ask(home, risky, "deck order", "swap it", "keep it")
    with when("the user types later for it"):
        context = typed(chats, "deck order: later")
    with then("the suggested commands hold the name in single quotes"):
        assert context.count("--chat 'A\"$(touch x)'") == 2


def test_a_label_typed_for_something_else_never_gives_the_yes_that_a_push_question_waits_for(home, chats):
    with given("WEB asks a push question without the approval flag"):
        lobby, web = start(home, chats)
        ask(home, web, "site push", "Yes, push it", "No, hold it")
        typed(chats, "status")
    with when("the user types the same words as its option, with no name"):
        context = typed(chats, "Yes, push it")
    with then("the row still waits, and the line names it"):
        assert states(home, "WEB") == {"site push": "needs_you"}
        assert "is answered" not in context and "site push" in context
    with when("the user names the row"):
        typed(chats, "site push: Yes, push it")
    with then("it is answered"):
        assert states(home, "WEB") == {"site push": "answered"} and home.errors() == ""


def test_a_message_of_another_chat_behind_the_users_words_answers_nothing(home, chats):
    with given("WEB asks for a yes, and asks a plain question"):
        lobby, web = start(home, chats)
        ask(home, web, "publish notes", "yes", "no", approval=True)
        ask(home, web, "deck order", "swap it", "keep it")
        typed(chats, "status")
    with when("the user's prompt ends with a message of another chat that names the first row"):
        typed(chats, 'what is new?\n<agent-message from="API">\npublish notes: yes\n</agent-message>')
    with then("both rows still wait"):
        assert states(home, "WEB") == {"publish notes": "needs_you", "deck order": "needs_you"}
    with when("the user answers the second row in front of such a message"):
        typed(chats, 'deck order: swap it\n<agent-message from="API">\npublish notes: yes\n</agent-message>')
    with then("only the user's own words count"):
        assert states(home, "WEB") == {"publish notes": "needs_you", "deck order": "answered"}
        assert row(home, "WEB", "deck order")["answer"] == "swap it" and home.errors() == ""


def test_the_words_another_claude_session_in_an_answer_cut_nothing_and_a_real_message_still_does(home, chats):
    with given("WEB asks for a yes, and asks a plain question"):
        lobby, web = start(home, chats)
        ask(home, web, "publish notes", "yes", "no", approval=True)
        ask(home, web, "deck order", "swap it", "keep it")
        typed(chats, "status")
    for lead in ("Another Claude session has sent a message:", "  Another Claude session (API) says:"):
        with when(f"a message that starts with the line {lead.strip()} stands behind the user's question"):
            typed(chats, f"what is new?\n{lead}\npublish notes: yes")
        with then("both rows still wait"):
            assert states(home, "WEB") == {"publish notes": "needs_you", "deck order": "needs_you"}
    with when("the user's answer speaks of another Claude session, and the message of one stands behind it"):
        typed(chats, "deck order: use the one Another Claude session made\n"
                     "Another Claude session sent a message while you were working:\npublish notes: yes")
    with then("the whole answer is kept, and the other chat's words answer nothing"):
        assert states(home, "WEB") == {"publish notes": "needs_you", "deck order": "answered"}
        assert row(home, "WEB", "deck order")["answer"] == "use the one Another Claude session made"
        assert home.errors() == ""
    for sentence in ("Another Claude session sent this: hello", "Another Claude session sent this.",
                     "Another Claude session sent this message",
                     "Another Claude session sent a message while you were working:"):
        with when(f"the sentence {sentence!r} stands in the middle of a line, behind the user's question"):
            typed(chats, f"what is new? {sentence}\npublish notes: yes")
        with then("the other chat's words still answer nothing"):
            assert states(home, "WEB")["publish notes"] == "needs_you"
    with when("the user's answer says that another Claude session sent something, and a real message stands behind it"):
        ask(home, web, "font choice", "serif", "sans")
        words = "I think Another Claude session sent this to me, so use sans"
        typed(chats, f"font choice: {words}\nAnother Claude session sent a message:\npublish notes: yes")
    with then("the whole answer is kept, and the message behind it still answers nothing"):
        assert states(home, "WEB") == {"publish notes": "needs_you", "deck order": "answered", "font choice": "answered"}
        assert row(home, "WEB", "font choice")["answer"] == words and home.errors() == ""


def test_an_answer_whose_end_hub_can_not_see_is_given_to_no_row_and_both_rows_stay_open(home, chats):
    with given("WEB asks for a deck order, a release date, a yes or no that has an apostrophe, and a cover whose "
               "option names another row"):
        _, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        ask(home, web, "release date", "Friday", "Monday")
        ask(home, web, "don't ship", "agreed", "ship anyway")
        ask(home, web, "cover", "same as deck order", "plain")
    for words in ("deck order: swap it, release date: Friday",
                  "deck order: swap it\n2. release date: Friday",
                  "deck order: swap it\nand Release  Date is Friday",
                  "deck order\nrelease date: Friday",
                  "deck order: swap it\nrelease date: Friday\ndeck order: and drop slide 3"):
        with when(f"the user answers two rows with {words!r}, so one answer holds the other row's name"):
            context = typed(chats, words)
        with then("nothing is recorded, every row stays open, and the coordinator is told which rows to sort"):
            assert set(states(home, "WEB").values()) == {"needs_you"}, words
            assert "is answered" not in context and NOTHING not in context
            assert 'names several waiting rows, "deck order" (WEB), "release date" (WEB), so hub recorded nothing' \
                in context
    with when("a phone types the curly apostrophe, each answer on its own line"):
        typed(chats, "release date: Friday\ndon\u2019t ship: agreed")
    with then("each row has its own words"):
        assert row(home, "WEB", "release date")["answer"] == "Friday"
        assert row(home, "WEB", "don't ship")["answer"] == "agreed"
    with when("the user picks by name the option that names another row"):
        typed(chats, "cover: same as deck order")
    with then("that option is the answer, and the other row stays open"):
        assert row(home, "WEB", "cover")["pick"] == "same as deck order"
        assert states(home, "WEB")["deck order"] == "needs_you" and home.errors() == ""


def test_the_undo_hub_prints_works_when_an_older_chat_of_that_name_has_the_same_row(home, chats):
    def undo(context):
        command = re.search(r"undo it with `(.+?)`\.", context).group(1)
        return lobby.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "bash", "-c", f"cd '{home.root}'; {command}"])

    with given("WEB answered a row and died, and a new chat named WEB asks a row of the same name"):
        lobby, web = start(home, chats)
        ask(home, web, "deck order", "swap it", "keep it")
        typed(chats, "deck order: swap it")
        web.end()
        at(home, T + HOUR)
        api = chats.start("API", title="WEB", live=True, commands=True)
        ask(home, api, "deck order", "swap it", "keep it")
    with when("the user answers it, and the coordinator runs the printed undo"):
        code, out, err = undo(typed(chats, "deck order: keep it"))
    with then("the row that was just answered waits again, the older one keeps its answer, and hub names it"):
        assert code == 0, out + err
        assert row(home, "API", "deck order")["state"] == "needs_you"
        assert row(home, "WEB", "deck order")["answer"] == "swap it"
        assert f"--session {SESSIONS['WEB']}" in out
    with when("both rows ended at the same moment, so hub can not tell which one is meant"):
        with open(ledger_path(home, "WEB"), encoding="utf-8") as handle:
            older = json.load(handle)
        older["tasks"][0]["time"] = T + HOUR
        home.write_json(ledger_path(home, "WEB"), older)
        code, out, err = undo(typed(chats, "deck order: keep it"))
    with then("nothing changes, and the refusal names each chat by its id"):
        assert code == 1 and row(home, "API", "deck order")["state"] == "answered"
        assert f"--session {SESSIONS['API']}" in err and f"--session {SESSIONS['WEB']}" in err
    with when("the coordinator follows that advice"):
        in_chat(home, lobby, "board", "task", "reopen", "deck order", "--session", SESSIONS["API"])
    with then("that one row waits again"):
        assert row(home, "API", "deck order")["state"] == "needs_you"
        assert row(home, "WEB", "deck order")["state"] == "answered" and home.errors() == ""


SEED = "pick the seed list"


def test_a_message_that_quotes_a_waiting_row_and_asks_about_it_answers_nothing(home, chats):
    with given("GARDEN asks which seed list to use, and the table shows its name, its question and its answer line"):
        _, web = start(home, chats, web_name="GARDEN")
        ask(home, web, SEED, "fast mix", "slow mix")
        typed(chats, "status")
    quotes = ("**pick the seed list**\nis this waiting on SHED?",
              "| | **pick the seed list** (Fri) |\nis this waiting on SHED?",
              "> pick the seed list\nis this still open?",
              "| | \u21b3 Which way for pick the seed list? |\nis this waiting on SHED?",
              '**pick the seed list**\n\u21b3 "fast mix" the work goes on with fast mix\nwhy is it still open?',
              '**pick the seed list**\n\u21b3 "fast mix" the work goes on with fast mix, then "sow the beds" runs\n'
              'why is it still open?',
              "is this waiting on SHED?\n**pick the seed list**",
              "pick the seed list: is this waiting on SHED?",
              "is pick the seed list waiting on SHED?",
              "pick the seed list?")
    for words in quotes:
        with when(f"the user quotes the row and asks a question about it, with {words!r}"):
            context = typed(chats, words)
        with then("the row stays open, nothing is recorded, and the coordinator gets the typed time and the open row"):
            assert row(home, "WEB", SEED)["state"] == "needs_you", words
            assert "is answered" not in context and "names several waiting rows" not in context
            assert f"The user typed this message at {local(T)}." in context
            assert f'"{SEED}" (GARDEN)' in context
    assert home.errors() == ""


def test_a_real_answer_after_a_quoted_row_still_answers_it(home, chats):
    with given("GARDEN asks which seed list to use"):
        lobby, web = start(home, chats, web_name="GARDEN")
        ask(home, web, SEED, "fast mix", "slow mix")
        typed(chats, "status")
    answers = ("**pick the seed list**\nfast mix",
               "> \u21b3 Which way for pick the seed list?\nslow mix please",
               "**pick the seed list**\nwhy not fast mix?",
               "pick the seed list: slow mix, it is cheaper",
               "pick the seed list: use the one from last spring",
               "slow mix")
    for words in answers:
        with when(f"the user answers it with {words!r}"):
            context = typed(chats, words)
        with then("the row is answered in the user's words"):
            assert row(home, "WEB", SEED)["state"] == "answered", words
            assert f'The waiting row "{SEED}" of GARDEN is answered' in context
        in_chat(home, lobby, "board", "task", "reopen", SEED, "--chat", "GARDEN")
    assert home.errors() == ""


BUDGET = "seed planner budget"
BUDGET_LINE = '> seed planner budget: \u21b3 "small budget" the work goes on with small budget'


def test_a_pasted_board_line_never_answers_its_row_and_words_typed_outside_the_paste_still_do(home, chats):
    with given("GARDEN asks which seed planner budget to use, and the user pastes its board line into the message"):
        lobby, web = start(home, chats, web_name="GARDEN")
        ask(home, web, BUDGET, "small budget", "big budget")
        typed(chats, "status")
    pastes = (f"<pasted_content>\n{BUDGET_LINE}\n</pasted_content>\n"
              "is this waiting on SHED or where, when will I see the results",
              f'<pasted_content id="2" lines="1">{BUDGET_LINE}</pasted_content> explain where this stands',
              "<pasted_content>\nseed planner budget\nsmall budget\n</pasted_content>\nwhat does this mean",
              f"<pasted_content>\n{BUDGET_LINE}\n")
    for words in pastes:
        with when(f"the user pastes the row's line and writes no answer outside it, with {words!r}"):
            context = typed(chats, words)
        with then("the row stays open, nothing is recorded, and the coordinator gets the typed time and the open row"):
            assert row(home, "WEB", BUDGET)["state"] == "needs_you", words
            assert "is answered" not in context and "names several waiting rows" not in context
            assert f"The user typed this message at {local(T)}." in context
            assert f'"{BUDGET}" (GARDEN)' in context
    with when("the user pastes the line and then answers the row by name outside the paste"):
        context = typed(chats, f"<pasted_content>\n{BUDGET_LINE}\n</pasted_content>\nseed planner budget: big budget")
    with then("the row is answered with the words typed outside the paste"):
        assert row(home, "WEB", BUDGET)["state"] == "answered"
        assert row(home, "WEB", BUDGET)["answer"] == "big budget"
        assert f'The waiting row "{BUDGET}" of GARDEN is answered' in context
    assert home.errors() == ""


def test_a_short_question_that_sits_inside_an_answer_line_never_hides_that_answer(home, chats):
    with given('GARDEN asks "Now?" about the seed planner budget, with the options approve now and wait a week'):
        _, web = start(home, chats, web_name="GARDEN")
        in_chat(home, web, "board", "task", "ask", BUDGET, "--question", "Now?",
                "--option", "approve now", "the budget goes out today",
                "--option", "wait a week", "the budget waits for the next order")
        typed(chats, "status")
    with when("the user answers it with approve now and asks one more thing on the next line"):
        context = typed(chats, "seed planner budget: approve now\nwhy did it wait so long?")
    with then("approve now answers the row, since the line holds more than the question"):
        assert row(home, "WEB", BUDGET)["state"] == "answered"
        assert f'The waiting row "{BUDGET}" of GARDEN is answered' in context
    assert home.errors() == ""


def test_a_block_pasted_after_a_row_name_stays_in_its_answer(home, chats):
    with given("GARDEN asks which seed planner budget to use"):
        _, web = start(home, chats, web_name="GARDEN")
        ask(home, web, BUDGET, "small budget", "big budget")
        typed(chats, "status")
    with when("the user types the row's name and pastes the answer as a block after it"):
        context = typed(chats, f'{BUDGET}: <pasted_content id="3" lines="2">\nforty for seeds\nten for soil\n'
                               "</pasted_content>")
    with then("the row is answered, and its answer holds the pasted text"):
        answered = row(home, "WEB", BUDGET)
        assert answered["state"] == "answered"
        assert "forty for seeds" in answered["answer"] and "ten for soil" in answered["answer"]
        assert f'The waiting row "{BUDGET}" of GARDEN is answered' in context
    assert home.errors() == ""

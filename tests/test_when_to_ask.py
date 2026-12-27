"""When the coordinator asks: a dialog now for rows that hold up work and after the user's return, else the list.

The hooks and the state files are real, and the clock is set. LOBBY is the coordinator, and GARDEN is a chat that
asks. Each check reads which rows a line names, in order.
"""
import json
import os
import re
import time

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when
from test_board_kinds import coordinator_on, in_chat
from test_orphaned_copy_no_build import OLD_VERSION, from_copy, mark_orphaned, put_old_copy

START = 1_800_000_000
HOUR = 60  # the clock moves in minutes
DIALOG, LISTED = "Open a question dialog now", "New rows wait on the user"
OLD_SILENCE = "silent, with no prompt or answer"  # the reason a hub before this change wrote


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def clock_at(home, minutes):
    moment = START + minutes * 60
    home.env["HUB_NOW"] = str(moment)
    home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def start_chats(home, chats):
    coordinator_on(home)
    clock_at(home, 0)
    chats.start("LOBBY", title="LOBBY")
    return chats.start("GARDEN", title="GARDEN", live=True, commands=True)


def ask(home, garden, name):
    in_chat(home, garden, "board", "task", "ask", name, "--question", f"Which way for the {name}?",
            "--option", "go on", "the work goes on", "--option", "stop", "nothing changes")


def holds_up(home, garden, name, step):
    in_chat(home, garden, "board", "task", "add", step, "--after", f"YOU: {name}")


def typed(chats, words, chat="LOBBY"):
    return chats.send(chat, "UserPromptSubmit", prompt=words).context


def message(chats):
    return typed(chats, '<cross-session-message from="GARDEN">The beds are dug.</cross-session-message>')


def answered(chats, question, **response):
    return chats.send("LOBBY", "PostToolUse", "AskUserQuestion", {"questions": [{"question": question}]},
                      tool_response=dict({"answers": {question: "go on"}}, **response)).context


def rows_in(context, opening):
    """The rows the line with this opening names, in its order."""
    line = context.partition(opening)[2].partition("Their names")[0]
    return re.findall(r'"([^"]+)" from ', line)


def away_status(home):
    return home.step("away", "status").stdout.strip()


@pytest.mark.parametrize("announced", [False, True])
def test_after_a_night_away_the_first_typed_prompt_names_every_waiting_row_for_a_dialog(home, chats, announced):
    with given("the user types last at 21:50, and GARDEN asks a question that holds up nothing"):
        garden = start_chats(home, chats)
        typed(chats, "good night")
        if announced:
            home.step("away", "set", "asleep")
        ask(home, garden, "water plan")
    with then("a chat's message puts it on the list, with no dialog"):
        context = message(chats)
        assert rows_in(context, LISTED) == ["water plan"] and rows_in(context, DIALOG) == []
    with when("at 02:00 GARDEN asks a question that holds up its next job"):
        clock_at(home, 4 * HOUR + 10)
        ask(home, garden, "seed order")
        holds_up(home, garden, "seed order", "garden sensor job")
        night = message(chats)
    with then("that row alone is named for a dialog at once, with the job, while the user is away"):
        assert rows_in(night, DIALOG) == ["seed order"] and rows_in(night, LISTED) == []
        assert 'holds up GARDEN "garden sensor job"' in night and away_status(home) != "not away"
    with when("a dialog closes by itself, and a chat's message comes"):
        clock_at(home, 10 * HOUR)
        quiet = answered(chats, "Which way for the seed order?", afkTimeoutMs=60000) + message(chats)
    with then("neither is a return"):
        assert rows_in(quiet, DIALOG) == [] and away_status(home) != "not away"
    with when("the user types at 08:10"):
        clock_at(home, 10 * HOUR + 20)
        morning = typed(chats, "good morning")
    with then("every waiting row is named, the one that holds up work first, and the user is not away"):
        assert rows_in(morning, DIALOG) == ["seed order", "water plan"]
        assert away_status(home) == "not away" and "away clear" not in morning
    with and_("the next prompt names again only the row that holds up work, since no dialog asked it after the return"):
        assert rows_in(typed(chats, "and the weather?"), DIALOG) == ["seed order"]
    with and_("a dialog that asks it ends that"):
        answered(chats, "Which way for the seed order?")
        assert rows_in(typed(chats, "and now?"), DIALOG) == [] and home.errors() == ""


def test_a_question_that_holds_up_work_is_named_for_a_dialog_until_a_dialog_asks_it(home, chats):
    with given("the user is at the desk, GARDEN asks two rows, and a step waits for one of them by its chat's name"):
        garden = start_chats(home, chats)
        typed(chats, "status")
        ask(home, garden, "seed order")
        ask(home, garden, "bed size")
        in_chat(home, garden, "board", "task", "add", "water plan", "--after", "GARDEN: seed order")
    with when("a chat's message comes"):
        first = message(chats)
    with then("the row that holds up work is named for a dialog, and the other row goes on the list"):
        assert rows_in(first, DIALOG) == ["seed order"] and rows_in(first, LISTED) == ["bed size"]
        assert 'holds up GARDEN "water plan"' in first
    with when("LOBBY answers in plain text with no dialog, is compacted, and more prompts come"):
        chats.send("LOBBY", "Stop")
        chats.send("LOBBY", "SessionStart", source="compact")
        later = [message(chats), typed(chats, "what is open?")]
    with then("each prompt names the row that holds up work again, and never the row that holds up nothing"):
        assert [rows_in(context, DIALOG) for context in later] == [["seed order"], ["seed order"]]
        assert not any(rows_in(context, LISTED) for context in later)
    with when("a dialog asks the row, and the user answers with a question of their own"):
        answered(chats, "Which way for the seed order?")
        after = [message(chats), typed(chats, "and now?")]
    with then("no prompt names it for a dialog again, though the row still waits"):
        assert not any(rows_in(context, DIALOG) for context in after)
        assert "seed order" in in_chat(home, garden, "board", "tasks") and home.errors() == ""


def shown(chats, words, **response):
    """A coordinator dialog that opens, and then is answered or closes by itself when response is given. Each dialog
    has its own call id, since hub gives a call id it saw before the answer it stored for it."""
    dialog = {"questions": [{"question": words, "header": "Garden",
                             "options": [{"label": "go on", "description": "the work goes on"}]}]}
    chats.calls += 1
    call = f"toolu_garden_dialog_{chats.calls}"
    opened = chats.tool("LOBBY", "AskUserQuestion", dialog, tool_use_id=call)
    if response:
        chats.send("LOBBY", "PostToolUse", "AskUserQuestion", dialog, tool_use_id=call,
                   tool_response=dict({"questions": dialog["questions"]}, **response))
    return opened


@pytest.mark.parametrize("away_guard", ["on", "off"])
def test_a_dismissed_dialog_counts_as_asked_but_a_refused_one_or_one_that_closed_by_itself_at_the_desk_does_not(
        home, chats, away_guard):
    with given("the user is at the desk, the claim check holds a dialog back once, and a job waits for a row"):
        garden = start_chats(home, chats)
        home.step(away_guard, "away_guard")
        home.step("set", "coordinator.verify_claims.block_once", "on")
        ask(home, garden, "seed order")
        holds_up(home, garden, "seed order", "garden sensor job")
        assert rows_in(typed(chats, "status"), DIALOG) == ["seed order"]
    with when("a dialog that names the row is refused by the claim check"):
        refused = shown(chats, "GARDEN is ready, publish the seed order?")
    with then("the next prompt names the row again"):
        assert refused.refused and rows_in(typed(chats, "and now?"), DIALOG) == ["seed order"]
        home.step("set", "coordinator.verify_claims.block_once", "off")
    with when("five minutes later a dialog names it and closes by itself while the user is at the desk"):
        clock_at(home, 5)
        closed = shown(chats, "Which way for the seed order?", afkTimeoutMs=60000)
    with then("no return will come to name it, so the next prompt names it again"):
        assert not closed.refused and rows_in(message(chats), DIALOG) == ["seed order"]
    with when("a dialog names the row at the start of its second line, and the user dismisses it"):
        dismissed = shown(chats, "Two things first.\nSeed order: which supplier?")
    with then("no prompt names it for a dialog again, though the row still waits"):
        assert not dismissed.refused
        assert rows_in(message(chats), DIALOG) == [] and rows_in(typed(chats, "and now?"), DIALOG) == []
        assert "seed order" in in_chat(home, garden, "board", "tasks") and home.errors() == ""


def test_a_dialog_counts_for_a_row_only_when_it_holds_the_row_name_which_the_line_says_to_put_in(home, chats):
    with given("the user is at the desk, and GARDEN asks a row whose question does not hold its name, for a job"):
        garden = start_chats(home, chats)
        in_chat(home, garden, "board", "task", "ask", "seed order", "--question", "Which supplier, north or south?",
                "--option", "north", "the beds get the early seeds", "--option", "south", "nothing changes")
        holds_up(home, garden, "seed order", "garden sensor job")
    with when("the user types"):
        first = typed(chats, "status")
    with then("the row is named for a dialog, and the line says to put each row's name, as quoted, in its question"):
        assert rows_in(first, DIALOG) == ["seed order"]
        assert "Write each row's name, as quoted here, into its question." in first
    with when("a dialog copies only the row's question, and the user answers it"):
        shown(chats, "Which supplier, north or south?", answers={"Which supplier, north or south?": "north"})
    with then("that dialog does not count, so the next prompt names the row again"):
        assert rows_in(typed(chats, "and now?"), DIALOG) == ["seed order"]
    with when("a dialog holds the row's name in its question, and the user answers it"):
        asked = "Seed order: which supplier, north or south?"
        shown(chats, asked, answers={asked: "north"})
    with then("no prompt names it for a dialog again, though the row still waits"):
        assert rows_in(message(chats), DIALOG) == [] and rows_in(typed(chats, "thanks"), DIALOG) == []
        assert "seed order" in in_chat(home, garden, "board", "tasks") and home.errors() == ""


def test_a_row_asked_while_it_held_up_a_job_is_named_again_when_a_later_job_waits_after_it(home, chats):
    with given("the user is at the desk, and a dialog asked a row while it held up the garden sensor job"):
        garden = start_chats(home, chats)
        ask(home, garden, "seed order")
        holds_up(home, garden, "seed order", "garden sensor job")
        assert rows_in(typed(chats, "status"), DIALOG) == ["seed order"]
        shown(chats, "Which way for the seed order?", answers={"Which way for the seed order?": "go on"})
        assert rows_in(typed(chats, "and now?"), DIALOG) == []
    with when("the garden sensor job is dropped, so the row holds up nothing, and the user types"):
        in_chat(home, garden, "board", "task", "drop", "garden sensor job")
        quiet = typed(chats, "anything left?")
    with then("the row is not named for a dialog, though it still waits"):
        assert rows_in(quiet, DIALOG) == [] and "seed order" in in_chat(home, garden, "board", "tasks")
    with when("GARDEN adds the water plan after the same row, and the user types"):
        holds_up(home, garden, "seed order", "water plan")
        later = typed(chats, "and the plan?")
    with then("the row is named for a dialog again, since the earlier dialog asked it for another job"):
        assert rows_in(later, DIALOG) == ["seed order"] and home.errors() == ""


FAILS_AT_EVERY_DIALOG = {"$schema": "../../../../schema/part.schema.json", "id": "demo_chat", "family": "chats",
                         "kind": "hook", "default": "on", "runs_in": ["claude_code"],
                         "handlers": {"PreToolUse": {"tools": ["AskUserQuestion"]}},
                         "does": "A made-up chat part for the tests, which fails at every dialog."}


def test_a_dialog_that_a_second_copy_of_hub_runs_again_still_names_its_row_after_it_closes_by_itself(home, chats):
    with given("the user is at the desk, a made-up part fails at every dialog, and a job waits for a row"):
        garden = start_chats(home, chats)
        part = os.path.join(home.plugin, "parts", "demo_chat")
        os.makedirs(part)
        home.write_json(os.path.join(part, "part.json"), FAILS_AT_EVERY_DIALOG)
        with open(os.path.join(part, "handler.py"), "w") as handle:
            handle.write("def handle(event, hook_input, flags, answer):\n    raise RuntimeError('planted failure')\n")
        home.step("apply")
        ask(home, garden, "seed order")
        holds_up(home, garden, "seed order", "garden sensor job")
        assert rows_in(typed(chats, "status"), DIALOG) == ["seed order"]
    with when("a dialog names the row, and a second copy of hub gets the same call, which runs every part again "
              "since a part failed"):
        dialog = {"questions": [{"question": "Which way for the seed order?", "header": "Garden",
                                 "options": [{"label": "go on", "description": "the work goes on"}]}]}
        opening = chats.input("LOBBY", "PreToolUse", "AskUserQuestion", dialog, tool_use_id="toolu_garden_twice")
        runs = [home.send("claude_code", "PreToolUse", opening, errors_expected=True) for _ in range(2)]
    with then("the dialog opens both times, and the failure is logged"):
        assert not any(run.refused for run in runs) and home.errors().count("dispatch demo_chat\n") == 2
        os.remove(os.path.join(home.state, "errors.log"))
    with when("the dialog closes by itself while the user is at the desk"):
        chats.send("LOBBY", "PostToolUse", "AskUserQuestion", dialog, tool_use_id="toolu_garden_twice",
                   tool_response={"questions": dialog["questions"], "afkTimeoutMs": 60000})
    with then("the next prompt names the row again, as after one run"):
        assert rows_in(message(chats), DIALOG) == ["seed order"] and home.errors() == ""


def test_a_note_on_the_way_keeps_an_announced_state_and_its_end_is_a_return(home, chats):
    with given("a row waits, the user saw it, and they leave for 2 hours"):
        garden = start_chats(home, chats)
        ask(home, garden, "water plan")
        typed(chats, "on the train")
        home.step("away", "set", "train", "--hours", "2")
    with when("they send a note after 20 minutes"):
        clock_at(home, 20)
        note = typed(chats, "still on the train, buy peat")
    with then("no row is named, the state stays, and the chat is asked to judge"):
        assert rows_in(note, DIALOG) == [] and "train" in away_status(home) and "away clear" in note
    with when("the chat clears the state, and the user types again"):
        home.step("away", "clear")
        clock_at(home, 21)
        cleared = typed(chats, "at my desk")
    with then("that counts as a return"):
        assert rows_in(cleared, DIALOG) == ["water plan"]
    with when("another state ends by its time, with a note in the last hour"):
        home.step("away", "set", "lunch", "--hours", "1")
        clock_at(home, 60)
        typed(chats, "nearly done")
        clock_at(home, 85)
        ended = typed(chats, "what is open?")
    with then("the next typed prompt counts as a return, once"):
        assert rows_in(ended, DIALOG) == ["water plan"]
        assert rows_in(typed(chats, "thanks"), DIALOG) == [] and home.errors() == ""


def test_a_return_in_another_chat_is_kept_for_the_coordinator_and_a_dialog_answer_is_a_return(home, chats):
    with given("two rows wait, and the user saw them"):
        garden = start_chats(home, chats)
        ask(home, garden, "water plan")
        ask(home, garden, "seed order")
        typed(chats, "status")
    with when("10 hours later they type in GARDEN and answer one row there, and a chat's message reaches LOBBY"):
        clock_at(home, 10 * HOUR)
        typed(chats, "I am back", chat="GARDEN")
        in_chat(home, garden, "board", "task", "answer", "seed order", "go on")
        waiting = message(chats)
        clock_at(home, 10 * HOUR + 2)
        lobby = typed(chats, "hello")
    with then("only their own prompt in LOBBY names the row that is still open, once"):
        assert rows_in(waiting, DIALOG) == [] and rows_in(lobby, DIALOG) == ["water plan"]
        assert rows_in(typed(chats, "and now?"), DIALOG) == []
    with when("GARDEN runs an older hub, which turned the silence into 12 more hours away at their prompt"):
        clock_at(home, 20 * HOUR)
        now = START + 20 * HOUR * 60
        home.write_json(os.path.join(home.state, "away.json"),
                        {"since": now - 36000, "until": now + 43200, "reason": OLD_SILENCE})
        home.write_json(os.path.join(home.state, "last_active.json"), {"at": now, "prompt": now})
        clock_at(home, 20 * HOUR + 2)
        old_hub = typed(chats, "hello again")
    with then("their prompt in LOBBY ends that state and names the row"):
        assert rows_in(old_hub, DIALOG) == ["water plan"] and away_status(home) == "not away"
    with when("a second row waits, and 10 hours later the first sign of the user is an answer to a dialog in LOBBY"):
        ask(home, garden, "compost turn")
        typed(chats, "ok")
        clock_at(home, 30 * HOUR)
        answer = answered(chats, "Two things.\nWater plan: which way?")
    with then("the next row is named after that answer, but not the one the dialog asked at a line's start, and once"):
        assert rows_in(answer, DIALOG) == ["compost turn"] and away_status(home) == "not away"
        following = typed(chats, "next")
        assert rows_in(following, DIALOG) == rows_in(following, LISTED) == [] and home.errors() == ""


def test_a_long_day_at_the_desk_lists_light_questions_once_and_names_only_what_starts_to_hold_up_work(home, chats):
    names = [f"bed {word}" for word in ("north", "south", "east", "west", "upper", "lower")] + ["compost plan"]
    with given("the settings still hold the old waiting time, and GARDEN asks seven rows that hold up nothing"):
        garden = start_chats(home, chats)
        data = home.settings()
        data["flags"]["coordinator.task_sweep.waiting_hours"] = {"by": "user", "value": 1}
        home.write_json(home.user_file, data)
        for name in names:
            ask(home, garden, name)
    with when("the user types every half hour for 6 hours"):
        contexts = []
        for minutes in range(0, 6 * HOUR + 1, 30):
            clock_at(home, minutes)
            contexts.append(typed(chats, "carry on"))
    with then("the list line shows each row once, and no line brings the pile"):
        assert sorted(rows_in(contexts[0], LISTED)) == sorted(names)
        assert not any(rows_in(context, LISTED) for context in contexts[1:])
        assert not any(rows_in(context, DIALOG) or "the oldest for" in context for context in contexts)
    with when("one row is put off, jobs start to wait for it and for another, and a chat's message comes"):
        later = time.strftime("%Y-%m-%d %H:%M", time.localtime(START + 12 * 3600))
        home.step("board", "task", "defer", "bed north", "--until", later, "--chat", "GARDEN")
        holds_up(home, garden, "bed north", "dig the bed")
        holds_up(home, garden, "compost plan", "compost turn")
        held = message(chats)
    with then("only the row that still waits and holds up work is named for a dialog"):
        assert rows_in(held, DIALOG) == ["compost plan"] and rows_in(held, LISTED) == []
    with and_("it is named again until a dialog asks it"):
        assert rows_in(typed(chats, "ok"), DIALOG) == ["compost plan"]
        answered(chats, "Which way for the compost plan?")
        assert rows_in(typed(chats, "ok"), DIALOG) == []
    with then("hub shows the dropped option nowhere, and logs no error"):
        assert "waiting_hours" not in str(home.show("--all")) and home.errors() == ""


def test_a_coordinator_on_a_replaced_copy_gets_no_line_while_the_check_restarts_it(home, chats):
    with given("an update replaced the copy that LOBBY runs, and restart.after_update is on, as by default"):
        coordinator_on(home)
        old = put_old_copy(home)
        mark_orphaned(old)
        from_copy(home, old)
        clock_at(home, 0)
        chats.start("LOBBY", title="LOBBY")
    with when("a chat's message comes, the user types, and once more after 10 hours"):
        contexts = [message(chats), typed(chats, "status")]
        clock_at(home, 10 * HOUR)
        contexts.append(typed(chats, "good morning"))
    with then("no prompt names the old copy, since the periodic check restarts LOBBY itself"):
        assert not [context for context in contexts if "This chat still runs hub" in context]
        assert home.errors() == ""


def test_a_coordinator_on_a_replaced_copy_is_offered_a_restart_once_and_again_at_each_return_while_nothing_moves_it(
        home, chats):
    with given("an update replaced the copy that LOBBY runs, and restart.after_update is off"):
        coordinator_on(home)
        home.step("off", "restart.after_update")
        new, old = home.plugin, put_old_copy(home)
        mark_orphaned(old)
        from_copy(home, old)
        clock_at(home, 0)
        chats.start("LOBBY", title="LOBBY")
    with when("a chat's message comes, then the user types twice, and once more after 10 hours"):
        contexts = [message(chats), typed(chats, "status"), typed(chats, "and now?")]
        clock_at(home, 10 * HOUR)
        contexts += [typed(chats, "good morning"), typed(chats, "thanks")]
    with then("the first typed prompt and the return name the old version, and nothing else does"):
        told = [f"This chat still runs hub {OLD_VERSION}" in context for context in contexts]
        assert told == [False, True, False, True, False]
    with and_("the line has LOBBY tell the user and offer the restart, and never restart by itself"):
        line = re.search(r"This chat still runs hub [^\n]*", contexts[1]).group(0)
        assert "Tell the user, and offer to restart this chat with the restart skill." in line
        assert "`--not-ordered`" not in line and "Do not ask the user first" not in line, line
    with when("LOBBY runs the new copy, and the user is back after 10 more hours"):
        from_copy(home, new)
        clock_at(home, 20 * HOUR)
        fresh = typed(chats, "hello")
    with then("the line is gone"):
        assert "This chat still runs hub" not in fresh and home.errors() == ""


@pytest.mark.parametrize("reason, silent_minutes", [("asleep", 120), (OLD_SILENCE, 1)])
def test_a_return_is_told_once_at_the_first_prompt_while_the_clock_runs(home, chats, reason, silent_minutes):
    with given("a row waits, the user saw it, and an away state still has 10 hours to go"):
        garden = start_chats(home, chats)
        ask(home, garden, "water plan")
        typed(chats, "status")
        for name in ("HUB_NOW", "HUB_TEST_NOW"):  # from here the clock runs, so each reading of it is later
            home.env.pop(name)
        now = time.time()
        last = now - silent_minutes * 60
        home.write_json(os.path.join(home.state, "last_active.json"), {"at": last, "prompt": last})
        home.write_json(os.path.join(home.state, "away.json"),
                        {"since": now - 7200, "until": now + 36000, "reason": reason})
    with when("the user types three times"):
        named = [rows_in(typed(chats, words), DIALOG) for words in ("good morning", "next", "thanks")]
    with then("only the first prompt names the row"):
        assert named == [["water plan"], [], []] and away_status(home) == "not away" and home.errors() == ""


def test_what_is_no_return_names_nothing_and_a_row_the_dialog_did_not_ask_is_not_lost(home, chats):
    with given("the user is at the desk, and GARDEN asks two rows that hold up nothing"):
        garden = start_chats(home, chats)
        typed(chats, "hello")
        ask(home, garden, "prune")
        ask(home, garden, "water plan")
    with when("10 hours later a claude -p run sends the first prompt in LOBBY"):
        clock_at(home, 10 * HOUR)
        path = os.path.join(home.state, "sessions", SESSIONS["LOBBY"] + ".json")
        with open(path) as handle:
            record = json.load(handle)
        home.write_json(path, dict(record, args=["claude", "-p", "count the beds"]))
        printed = typed(chats, "count the beds")
        home.write_json(path, record)
    with then("that is no return, since nobody typed"):
        assert rows_in(printed, DIALOG) == [] and away_status(home) != "not away"
    with when("the user answers a dialog whose question only happens to hold the name of a row"):
        home.write_json(os.path.join(home.state, "coordinator_needs_you.json"), {"named": [], "held": []})
        answer = answered(chats, "May I prune the rose hedge?")
        after = typed(chats, "next")
    with then("the other row is named for a dialog, and the next prompt shows the one that was left out"):
        assert rows_in(answer, DIALOG) == ["water plan"] and rows_in(after, LISTED) == ["prune"]
    with when("the clock is set back 8 hours, and the user is back after 3 more"):
        clock_at(home, 2 * HOUR)
        typed(chats, "the clock was wrong")
        clock_at(home, 5 * HOUR)
        corrected = typed(chats, "back again")
    with then("that return is told too"):
        assert sorted(rows_in(corrected, DIALOG)) == ["prune", "water plan"]
    with when("away_guard is off, a row starts to hold up work, and 10 more hours pass"):
        home.step("off", "away_guard")
        holds_up(home, garden, "prune", "compost turn")
        clock_at(home, 15 * HOUR)
        off = typed(chats, "good morning")
    with then("hub knows of no return, so it names only the row that holds up work"):
        assert rows_in(off, DIALOG) == ["prune"] and rows_in(typed(chats, "thanks"), DIALOG) == ["prune"]
    with and_("a dialog that asks it ends that"):
        answered(chats, "May I prune the rose hedge?")
        assert rows_in(typed(chats, "thanks"), DIALOG) == [] and home.errors() == ""

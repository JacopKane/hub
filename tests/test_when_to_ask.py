"""When the coordinator asks: a dialog now for rows that hold up work and after the user's return, else the list.

The hooks and the state files are real, and the clock is set. LOBBY is the coordinator, and GARDEN is a chat that
asks. Each check reads which rows a line names, in order.
"""
import os
import re
import time

import pytest

from chats import Chats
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
    with and_("the next prompt repeats nothing"):
        assert rows_in(typed(chats, "and the weather?"), DIALOG) == [] and home.errors() == ""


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
        answer = answered(chats, "Which way for the water plan?")
    with then("the other row is named right after that answer, without the one the dialog asked, and only once"):
        assert rows_in(answer, DIALOG) == ["compost turn"] and away_status(home) == "not away"
        assert rows_in(typed(chats, "next"), DIALOG) == [] and home.errors() == ""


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
        assert rows_in(typed(chats, "ok"), DIALOG) == []
    with then("hub shows the dropped option nowhere, and logs no error"):
        assert "waiting_hours" not in str(home.show("--all")) and home.errors() == ""


def test_a_coordinator_on_a_replaced_copy_tells_the_user_once_and_again_at_each_return(home, chats):
    with given("an update replaced the copy that LOBBY runs"):
        coordinator_on(home)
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
        assert "restart skill" in contexts[1]
    with when("LOBBY runs the new copy, and the user is back after 10 more hours"):
        from_copy(home, new)
        clock_at(home, 20 * HOUR)
        fresh = typed(chats, "hello")
    with then("the line is gone"):
        assert "This chat still runs hub" not in fresh and home.errors() == ""

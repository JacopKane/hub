"""A prompt Claude Code sends on a schedule, such as a reminder or a round of /loop, is never the user's words.

Its hook input looks like that of a typed prompt. hub knows it from session_crons, the list of scheduled prompts in
every Stop input. The shapes here were checked with Claude Code 2.1.346: a prompt that fires once is off the list at
the next Stop, two that fire together arrive one after the other, and a long one is cut after 1000 characters.
"""
import json
import os
import sys

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN, load_fixture
from dialogs import SESSION_WEB, _send, ask, prompt, question, set_clock
from steps import and_, given, then, when
from test_board_answers import ask as ask_row
from test_board_answers import start, states, typed
from test_compaction_loop import CHAT, budget_on, compacted, hook, silent, warned
from test_compaction_loop import typed as prompt_at
from test_schedule import added, take

sys.path.insert(0, os.path.join(PLUGIN, "lib"))
from hub import scheduled_prompts  # noqa: E402

LONG = "Look at the queue 🧭 and say what waits. " + "Read each row first 🧭. " * 60


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def listed(*prompts, recurring=False):
    """session_crons as Claude Code sends it. It counts an emoji as two characters and can cut one in half."""
    crons = []
    for words in prompts:
        data = words.encode("utf-16-le")
        if len(data) > 2000:
            start = data[:2000].decode("utf-16-le", "surrogatepass")
            shown = f"{start}… [+{len(data) // 2 - 1000} chars]"
        else:
            shown = words
        crons.append({"id": f"job{len(crons)}", "schedule": "0 9 * * *", "recurring": recurring,
                      "prompt": shown})
    return crons


def reply_ends(home, *prompts, recurring=False):
    return _send(home, "Stop", "Stop.json", SESSION_WEB, session_crons=listed(*prompts, recurring=recurring))


def notes(home):
    folder = os.path.join(home.state, "scheduled_prompts")
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def test_a_scheduled_prompt_never_answers_a_waiting_row_and_the_same_words_typed_later_do(home, chats):
    with given("LOBBY is the coordinator, WEB asks a row, and LOBBY has two reminders for the same minute"):
        _, web = start(home, chats)
        ask_row(home, web, "deck order", "swap it", "keep it")
        chats.send("LOBBY", "Stop", session_crons=listed("look at the queue", "deck order: swap it"))
    with when("both fire together, so the second comes only after the reply to the first, when neither is listed"):
        first = typed(chats, "look at the queue")
        chats.send("LOBBY", "Stop", session_crons=[])
        second = typed(chats, "deck order: swap it")
    with then("the row still waits on the user, and no line says the user typed either of them"):
        assert states(home, "WEB")["deck order"] == "needs_you"
        assert "The user typed this message" not in first + second and "is answered" not in first + second
    with when("the same words come in WEB, which has no such reminder"):
        typed(chats, "deck order: swap it", chat="WEB")
    with then("WEB's own prompt is not marked by LOBBY's reminder, and a chat that is no coordinator answers no row"):
        assert states(home, "WEB")["deck order"] == "needs_you"
    with when("that reply ends, and the user types another line and then the same words"):
        chats.send("LOBBY", "Stop", session_crons=[])
        other = typed(chats, "what is new?")
        answered = typed(chats, "deck order: swap it")
    with then("both count as typed, and the row is answered"):
        assert "The user typed this message" in other
        assert states(home, "WEB")["deck order"] == "answered" and "is answered" in answered


@pytest.mark.parametrize("words", [
    "/loop look at the queue, and stop after the second round",
    "\n  https://example.com/queue  \n",
    LONG,
    "x" * 960 + "🧭" * 30,
], ids=["a loop's next round", "a link with spaces around it", "over 1000 characters", "cut inside an emoji"])
def test_a_scheduled_prompt_does_not_bring_the_user_back_or_count_as_shared_material(home, words):
    with given("Alex is away for the train, and the chat has a prompt that comes back every day"):
        home.install()
        home.step("on", "away_guard")
        home.step("on", "knowledge_only")
        set_clock(home, "2026-03-02T08:00:00Z")
        home.step("away", "set", "train", "--hours", "48")
        reply_ends(home, words, recurring=True)
    with when("it fires two times"):
        arrived = []
        for _ in range(2):
            arrived.append(prompt(home, words, SESSION_WEB))
            reply_ends(home, words, recurring=True)
    with then("the chat is not asked whether Alex is back or told he shared something, and he still counts as away"):
        assert [result.context for result in arrived] == ["", ""]
        assert "may answer late" in ask(home, [question()]).context
    with when("a line that only starts the same is typed"):
        back = prompt(home, words.strip()[:40] + " and tell me", SESSION_WEB)
    with then("it counts as Alex typing"):
        assert "away clear" in back.context
    with and_("hub's note holds none of the words"):
        assert len(notes(home)) == 1
        with open(os.path.join(home.state, "scheduled_prompts", notes(home)[0]), encoding="utf-8") as handle:
            text = handle.read()
        assert "queue" not in text and "xxx" not in text


def test_a_scheduled_prompt_does_not_clear_the_count_of_compactions(home):
    with given("the budget is on, the chat was auto-compacted twice, and it has a scheduled prompt"):
        budget_on(home)
        compacted(home, "auto", 10)
        compacted(home, "auto", 60)
        hook(home, "Stop", 70, session_crons=listed("look at the queue"))
    with when("the scheduled prompt fires, and the chat is auto-compacted again"):
        prompt_at(home, "look at the queue", 90)
        result = compacted(home, "auto", 120)
    with then("the third compaction warns, since the user typed nothing in between"):
        assert warned(result, 3)
    with when("the user types, and one more compaction follows"):
        prompt_at(home, "keep going", 130)
        after = compacted(home, "auto", 150)
    with then("the count started again"):
        assert silent(after)
    assert CHAT + ".json" in notes(home)


@pytest.mark.parametrize("sent", [
    "# Autonomous loop check\n\nYou're being invoked on a timer while the user is away or occupied.",
    "# Autonomous loop tick\n\nRun the autonomous check using the loop instructions established earlier.",
    "# /loop tick \u2014 loop.md tasks\n\nWork the tasks from the loop.md contents established earlier.",
], ids=["its first round", "a later round", "a round of loop.md"])
def test_a_round_of_a_loop_with_no_prompt_is_not_the_users_words(home, sent):
    with given("Alex is away, and the chat runs a bare /loop, which Claude Code lists by a short name only"):
        home.install()
        home.step("on", "away_guard")
        home.step("away", "set", "train", "--hours", "2")
        reply_ends(home, "<<autonomous-loop>>", recurring=True)
    with when("a round starts, with the instructions Claude Code puts in its place"):
        result = prompt(home, sent, SESSION_WEB)
    with then("Alex still counts as away"):
        assert result.context == ""
    with when("Alex pastes notes with a heading that only starts the same"):
        back = prompt(home, "# Autonomous loop design\n\nPlease read this.", SESSION_WEB)
    with then("they count as typed"):
        assert "away clear" in back.context


@pytest.mark.parametrize("frame", ["", "The hub plugin sent a message: "], ids=["the job's text", "with Claude Code's lead"])
def test_a_job_sent_to_the_coordinators_own_chat_is_not_the_users_words(home, chats, frame):
    def user_prompted():
        with open(os.path.join(home.state, "sessions", SESSIONS["LOBBY"] + ".json"), encoding="utf-8") as handle:
            return json.load(handle).get("user_prompted")

    with given("GARDEN waits for a yes on the water plan, and a job for the coordinator LOBBY itself names that row"):
        lobby, garden = start(home, chats, web_name="GARDEN")
        home.env.update(TZ="UTC", HUB_TEST_NOW="2027-01-15T07:30:00Z")  # HUB_NOW is 08:00 that day
        chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("WEB", pid=garden.pid)])
        ask_row(home, garden, "water plan", "yes", "no", approval=True)
        added(home, lobby, "Water check", "LOBBY", "0 8 * * *", "Say this.\nwater plan: yes")
        typed(chats, "status")
        home.env["HUB_TEST_NOW"] = "2027-01-15T08:00:10Z"
        [send] = take(home, lobby.session)["sends"]
        assert send["session"] == lobby.session
    with and_("the user is away"):
        home.step("on", "away_guard")
        home.step("away", "set", "train", "--hours", "2")
        typed_before = user_prompted()
    with when("the job arrives as a prompt in LOBBY"):
        context = typed(chats, frame + send["text"])
    with then("the question still waits for the yes, the user is still away, and nothing says that they typed"):
        assert states(home, "WEB") == {"water plan": "needs_you"} and "is answered" not in context
        assert "away clear" not in context and "train" in home.step("away", "status").stdout
        assert user_prompted() == typed_before
    with when("the user types the yes"):
        back = typed(chats, "water plan: yes")
    with then("that counts"):
        assert states(home, "WEB") == {"water plan": "answered"} and "away clear" in back
        assert user_prompted() > typed_before and home.errors() == ""


@pytest.mark.parametrize("frame", ["", "The hub plugin sent a message: "], ids=["the round's text", "with Claude Code's lead"])
def test_a_round_of_stalled_rows_sent_to_a_topic_chat_is_not_the_users_words(home, chats, frame):
    def user_prompted():
        with open(os.path.join(home.state, "sessions", SESSIONS["WEB"] + ".json"), encoding="utf-8") as handle:
            return json.load(handle).get("user_prompted")

    with given("GARDEN runs beside the coordinator LOBBY, has typed once, and the user is away"):
        start(home, chats, web_name="GARDEN")
        typed(chats, "dig the north bed", chat="WEB")
        home.step("on", "away_guard")
        home.step("away", "set", "train", "--hours", "2")
        typed_before = user_prompted()
    with when("hub's round of stalled rows arrives as a prompt in GARDEN"):
        context = typed(chats, frame + "From hub's check of stalled work, not typed by the user. These rows of yours "
                        'have not moved, each with how long it stood still: "dig the north bed" (4 hours).', chat="WEB")
    with then("the user is still away, and nothing says that they typed"):
        assert "away clear" not in context and "train" in home.step("away", "status").stdout
        assert user_prompted() == typed_before
    with when("the user types in GARDEN"):
        back = typed(chats, "go on with the bed", chat="WEB")
    with then("that counts"):
        assert "away clear" in back and user_prompted() > typed_before and home.errors() == ""


def test_a_line_typed_again_after_an_interrupted_reminder_answers_the_row(home, chats):
    words = "deck order: swap it"
    with given("LOBBY is the coordinator, WEB asks a row, and LOBBY has a reminder with the same words as the answer"):
        _, web = start(home, chats)
        ask_row(home, web, "deck order", "swap it", "keep it")
        chats.send("LOBBY", "Stop", session_crons=listed(words))
    with when("the reminder fires, and its hook runs twice, as when two copies of the plugin load"):
        fired = [typed(chats, words, prompt_id="reminder") for _ in range(2)]
    with then("the row still waits"):
        assert states(home, "WEB")["deck order"] == "needs_you" and "is answered" not in "".join(fired)
    with when("the user stops that reply, so no reply end comes, and types the words"):
        answered = typed(chats, words, prompt_id="typed")
    with then("the row is answered"):
        assert states(home, "WEB")["deck order"] == "answered" and "is answered" in answered


def test_a_daily_prompt_still_counts_as_scheduled_when_the_last_reply_was_interrupted(home):
    with given("Alex is away, and a daily prompt fired once in a reply that was stopped"):
        home.install()
        home.step("on", "away_guard")
        home.step("away", "set", "train", "--hours", "2")
        reply_ends(home, "look at the queue", recurring=True)
        _send(home, "UserPromptSubmit", "UserPromptSubmit.json", SESSION_WEB, prompt="look at the queue", prompt_id="a")
    with when("it fires again"):
        again = _send(home, "UserPromptSubmit", "UserPromptSubmit.json", SESSION_WEB, prompt="look at the queue",
                      prompt_id="b")
    with then("Alex still counts as away"):
        assert again.context == ""


def test_a_deleted_schedule_is_forgotten_after_a_day_and_odd_input_never_stops_a_prompt(home):
    words = "look at the queue"

    def typed_by_alex():
        home.step("away", "set", "train", "--hours", "2")
        return "away clear" in prompt(home, words, SESSION_WEB).context

    with given("away_guard is on, and a scheduled prompt was deleted before it fired"):
        home.install()
        home.step("on", "away_guard")
        set_clock(home, "2026-03-02T08:00:00Z")
        reply_ends(home, words)
        reply_ends(home)
        assert notes(home) == [SESSION_WEB + ".json"]
    with when("Alex types the same words a day later"):
        set_clock(home, "2026-03-03T08:00:01Z")
    with then("they count as typed, and hub keeps no note after the reply"):
        assert typed_by_alex()
        reply_ends(home)
        assert notes(home) == []
    with when("a Claude Code with no session_crons ends a reply, and one lists entries with no id or text"):
        _send(home, "Stop", "Stop.json", SESSION_WEB)
        _send(home, "Stop", "Stop.json", SESSION_WEB, session_crons=[None, 7, {"id": "a"}, {"prompt": words}])
    with then("nothing is noted, and the words count as typed"):
        assert notes(home) == [] and typed_by_alex()
    for broken in ('{"a": {"digest": "cut', "[]", json.dumps({"a": 7, "b": {"digest": "x"}})):
        with when(f"the chat's note is broken, as {broken!r}, and Alex types"):
            os.makedirs(os.path.join(home.state, "scheduled_prompts"), exist_ok=True)
            with open(os.path.join(home.state, "scheduled_prompts", SESSION_WEB + ".json"), "w",
                      encoding="utf-8") as handle:
                handle.write(broken)
        with then("the prompt goes through as typed, and the next reply end writes a good note"):
            assert typed_by_alex()
            reply_ends(home, words)
            assert not typed_by_alex()
    assert home.errors() == ""


def test_a_timer_keeps_its_schedule_and_an_older_note_still_counts(home, monkeypatch):
    crons = load_fixture("claude_code", "tasks", "Stop.session_crons.json")["session_crons"]
    path = os.path.join(home.state, "scheduled_prompts", SESSION_WEB + ".json")
    monkeypatch.setenv("XDG_STATE_HOME", home.env["XDG_STATE_HOME"])

    def typed_by_alex(words):
        home.step("away", "set", "train", "--hours", "2")
        return "away clear" in prompt(home, words, SESSION_WEB).context

    with given("away_guard is on, and WEB's reply ends with a one-time timer and a repeating one"):
        home.install()
        home.step("on", "away_guard")
        _send(home, "Stop", "Stop.json", SESSION_WEB, session_crons=crons)
    with then("hub keeps whether each one repeats and its schedule"):
        assert scheduled_prompts.timers(SESSION_WEB) == [(True, "0 7 * * *"), (False, "*/10 * * * *")]
    with when("the note was written by an older hub, which kept no schedule"):
        with open(path, encoding="utf-8") as handle:
            noted = json.load(handle)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({key: {field: value for field, value in entry.items() if field != "schedule"}
                       for key, entry in noted.items()}, handle)
    with then("each timer is still there with no schedule, and its prompt still counts as scheduled"):
        assert scheduled_prompts.timers(SESSION_WEB) == [(True, None), (False, None)]
        assert not typed_by_alex(crons[0]["prompt"])
    with when("the next reply ends with nothing on the schedule"):
        _send(home, "Stop", "Stop.json", SESSION_WEB, session_crons=[])
    with then("no timer is left"):
        assert scheduled_prompts.timers(SESSION_WEB) == []
    assert home.errors() == ""

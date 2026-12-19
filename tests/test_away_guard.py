"""away_guard: while the user is away, every question still reaches them, with at most a one-line note."""
import os

from dialogs import SESSION_DOCS, _send, answered, ask, prompt, question, set_clock, state_lines
from steps import and_, given, then, when

URGENT_LOG = "away_urgent.jsonl"


def reaches_with_note(result):
    """The dialog opens, and the chat gets one line that the user may answer late."""
    return (result.ran and "may answer late" in result.context and "\n" not in result.context
            and "urgent" not in result.context.lower() and "hold" not in result.context.lower())


def test_as_a_hub_user_away_when_claude_asks_me_a_question_it_reaches_me_with_at_most_a_note(home):
    with given("away_guard is on, and the fixed clock is 61 minutes past Alex's last typed prompt"):
        home.install()
        home.step("on", "away_guard")
        set_clock(home, "2026-03-02T08:00:00Z")
        prompt(home, "Add the layout test, then wait for me.")
        set_clock(home, "2026-03-02T09:01:00Z")

    with when("a chat opens a dialog with no urgent mark"):
        asked = ask(home, [question()])
    with then("the question reaches Alex, and the chat gets one note that he has been silent and may answer late"):
        assert not asked.refused and asked.reason == ""
        assert reaches_with_note(asked), asked.context
        assert "silent since" in asked.context

    with when('a dialog carries the old mark "urgent: the release breaks at 09:00"'):
        marked = ask(home, [question()], metadata={"source": "urgent: the release breaks at 09:00"})
    with then("it reaches him the same way, and no urgent log is written"):
        assert reaches_with_note(marked), marked.context
        assert state_lines(home, URGENT_LOG) == []

    with when("a prompt arrives from another session or from the harness"):
        note = prompt(home, "<task-notification>The tests finished.</task-notification>")
        peer = prompt(home, "Another Claude session sent a message: the build is green.")
        reminder = prompt(home, "<system-reminder>Context is low.</system-reminder>")
        notice = prompt(home, "[Cross-session delivery notice] Your message to WEB was held.")
    with then("Alex still counts as away, no prompt asks the chat to judge, and questions still reach him"):
        assert not (note.context or peer.context or reminder.context or notice.context)
        assert reaches_with_note(ask(home, [question()]))
        assert "away" in home.step("away", "status").stdout

    with when("Alex types a prompt after that silence"):
        returned = prompt(home, "I am at my desk again, show me the open questions.")
    with then("he is back with no away clear, the chat has nothing to judge, and dialogs open with no note"):
        assert "away clear" not in returned.context
        assert home.step("away", "status").stdout.strip() == "not away"
        desk = ask(home, [question()])
        assert desk.ran and desk.context == ""

    with when('Alex runs hub away set "lunch", and types a note within the hour'):
        home.step("away", "set", "lunch", "--hours", "2")
        back = prompt(home, "Still at lunch, add the footer test too.")
    with then("the chat is asked to judge from his words whether he is back, and told questions are never held"):
        assert f"python3 -I {os.path.join(home.plugin, 'lib', 'hub_switch.py')} away clear" in back.context
        assert "Questions to the user are never held." in back.context
        assert "urgent" not in back.context and "held questions" not in back.context
    with and_("a dialog still reaches him with the note until a chat clears the away state"):
        assert reaches_with_note(ask(home, [question()]))

    with when("the chat runs hub away clear"):
        home.step("away", "clear")
    with then("dialogs open with no note"):
        cleared = ask(home, [question()])
        assert cleared.ran and cleared.context == ""
        assert home.step("away", "status").stdout.strip() == "not away"

    with when('Alex runs hub away set "train" --hours 2'):
        out = home.step("away", "set", "train", "--hours", "2").stdout
    with then("he is away for the train, and a dialog reaches him with a note that names the train"):
        assert "train" in out and "train" in home.step("away", "status").stdout
        on_train = ask(home, [question()])
        assert reaches_with_note(on_train) and "train" in on_train.context
    with when("the clock moves on 2 hours and 1 minute"):
        set_clock(home, "2026-03-02T11:02:00Z")
    with then("the away state has ended, and dialogs open with no note"):
        assert home.step("away", "status").stdout.strip() == "not away"
        assert ask(home, [question()]).context == ""

    with when("Alex answers a dialog, and 59 minutes pass"):
        answered(home)
        set_clock(home, "2026-03-02T12:01:00Z")
    with then("the answer counted as activity, so dialogs open with no note"):
        after = ask(home, [question()])
        assert after.ran and after.context == ""


AGENT_MESSAGES = (
    '<agent-message from="worker">The tests pass.</agent-message>',
    '<cross-session-message from="WEB">The build is green.</cross-session-message>',
    '<task-notification id="job-7">The export finished.</task-notification>',
)


def test_a_message_from_an_agent_or_another_chat_never_counts_as_the_user_typing(home):
    with given("away_guard is on, and Alex typed at 08:00"):
        home.install()
        home.step("on", "away_guard")
        set_clock(home, "2026-03-02T08:00:00Z")
        prompt(home, "Add the layout test, then wait for me.")
    with when("an agent's message, another chat's message and a task notice with attributes arrive at 08:30"):
        set_clock(home, "2026-03-02T08:30:00Z")
        arrived = [prompt(home, words) for words in AGENT_MESSAGES]
    with then("none of them asks the chat to judge anything"):
        assert not any(result.context for result in arrived)
    with when("the clock reaches 09:01, and a chat opens a dialog"):
        set_clock(home, "2026-03-02T09:01:00Z")
        asked = ask(home, [question()])
    with then("Alex counts as silent since his own prompt at 08:00, since the messages were not his typing"):
        assert reaches_with_note(asked), asked.context
        assert "silent since" in asked.context


def test_while_the_user_is_away_a_message_from_an_agent_or_another_chat_does_not_bring_them_back(home):
    with given('away_guard is on, and Alex is away for "train"'):
        home.install()
        home.step("on", "away_guard")
        set_clock(home, "2026-03-02T08:00:00Z")
        home.step("away", "set", "train", "--hours", "2")
    with when("an agent's message, another chat's message and a task notice with attributes arrive"):
        arrived = [prompt(home, words) for words in AGENT_MESSAGES]
    with then("no prompt asks the chat to judge whether Alex is back, and he still counts as away"):
        assert not any(result.context for result in arrived)
        assert "train" in home.step("away", "status").stdout
        assert reaches_with_note(ask(home, [question()]))


def test_quiet_hours_count_as_away_in_the_time_zone_the_user_set(home):
    with given("away_guard is on with quiet hours 22:00-07:00 in Asia/Tokyo, nine hours ahead of UTC"):
        home.install()
        home.step("on", "away_guard")
        home.step_from_mod("set", "away_guard.quiet_hours", "22:00-07:00")
        home.step_from_mod("set", "away_guard.time_zone", "Asia/Tokyo")
    with and_("Alex typed his last prompt at 21:50 Tokyo time"):
        set_clock(home, "2026-03-02T12:50:00Z")
        prompt(home, "Add the layout test.")

    with when("a chat opens a dialog at 21:59 Tokyo time"):
        set_clock(home, "2026-03-02T12:59:00Z")
        before = ask(home, [question()])
    with then("it opens with no note, because quiet hours have not begun"):
        assert before.ran and before.context == ""

    with when("a chat opens a dialog at 22:10 Tokyo time, only 20 minutes after his last prompt"):
        set_clock(home, "2026-03-02T13:10:00Z")
        quiet = ask(home, [question()])
    with then("it still reaches him, and the note names the quiet hours in his time zone"):
        assert reaches_with_note(quiet), quiet.context
        assert "22:00-07:00" in quiet.context and "Asia/Tokyo" in quiet.context

    with when("Alex types a prompt at 22:15 Tokyo time"):
        set_clock(home, "2026-03-02T13:15:00Z")
        prompt(home, "Still here, what is open?")
    with then("he typed inside the quiet hours, so dialogs open with no note"):
        assert ask(home, [question()]).context == ""

    with when("the user switches the quiet hours off with the empty default in /hub, and the time zone too"):
        home.step_from_mod("set", "away_guard.quiet_hours", "")
        home.step_from_mod("set", "away_guard.time_zone", "")
        set_clock(home, "2026-03-02T13:40:00Z")
    with then("only the idle limit counts"):
        assert ask(home, [question()]).context == ""


def test_a_print_run_and_a_dialog_that_closed_by_itself_are_no_sign_of_the_user(home):
    with given("away_guard is on, and Alex typed at 08:00"):
        home.install()
        home.step("on", "away_guard")
        set_clock(home, "2026-03-02T08:00:00Z")
        prompt(home, "Add the layout test, then wait for me.")
    with when("a script's claude -p run gets its prompt at 08:30, and a dialog closes by itself at 08:59"):
        set_clock(home, "2026-03-02T08:30:00Z")
        home.write_json(os.path.join(home.state, "sessions", SESSION_DOCS + ".json"),
                        {"session": SESSION_DOCS, "args": ["claude", "-p", "check the build"]})
        printed = prompt(home, "check the build", SESSION_DOCS)
        set_clock(home, "2026-03-02T08:59:00Z")
        closed = {"questions": [question()], "answers": {}, "afkTimeoutMs": 60000}
        _send(home, "PostToolUse", "PostToolUse.AskUserQuestion.json", tool_response=closed)
    with then("at 09:01 Alex counts as silent since his own prompt"):
        set_clock(home, "2026-03-02T09:01:00Z")
        asked = ask(home, [question()])
        assert reaches_with_note(asked) and "silent since" in asked.context
        assert printed.context == ""
    with when("he is away for the train, and both come again"):
        home.step("away", "set", "train", "--hours", "8")
        printed = prompt(home, "check the build", SESSION_DOCS)
        _send(home, "PostToolUse", "PostToolUse.AskUserQuestion.json", tool_response=closed)
    with then("the run is not asked whether he is back, and he still counts as away"):
        assert printed.context == "" and "train" in ask(home, [question()]).context
    with when("he types himself"):
        back = prompt(home, "check the build")
    with then("he was silent for over an hour, so his own prompt ends the away state"):
        assert "away clear" not in back.context
        assert home.step("away", "status").stdout.strip() == "not away"
        assert ask(home, [question()]).context == ""

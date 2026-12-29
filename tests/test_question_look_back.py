"""HUB's own pick on a question that can be undone, and the weekly look back at how soon questions get answered.

When a question stays open over several calm points and every option can be undone, the coordinator may pick the
recommended option with `board task answer ... --hub-pick`. The row keeps a hub_pick mark, the forward line says
"hub's pick" and never "From the user", and on an approval row the pick frees no step, so only the user's own yes
does. Each answer, put off, drop and undone pick adds one line to the signal log under the periodic sweep's
every_hours, and the tuner turns that week of lines into one candidate whose value code chose. Chats are real
stand-in processes, and the tuner's model answer is a recorded file.
"""
import json
import os

import pytest

from chats import Chats
from conftest import FIXTURES, load_fixture
from steps import and_, given, then, when
from test_board_roadmap import HOUR, T, at, start, steps, typed

FLAG = "coordinator.task_sweep.periodic.every_hours"
ANSWERS = os.path.join(FIXTURES, "agent_answers")
HUB_PICK_HELD = "This answer does not free \"send the note\" (SHED), because it is hub's own pick, never the user's yes."
OWN_YES = "An earlier question needs your own yes"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def task(home, chat, *args, check=True):
    """`board task` as the chat's own child, on the test's clock for both the board and the signal log."""
    code, out, err = chat.run(["env", "TZ=UTC", f"HUB_NOW={home.env['HUB_NOW']}",
                               f"HUB_TEST_NOW={home.env['HUB_TEST_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), "board", "task", *args])
    assert not check or code == 0, out + err
    return out if check else (code, err)


def ask(home, chat, name, *labels, extra=()):
    pairs = [part for label in labels for part in ("--option", label, "it goes on")]
    return task(home, chat, "ask", name, "--question", f"May {name} go on?", *pairs, *extra)


def rows(home, chat, name):
    """The rows of that name in the chat's list, read by a new process, the way any later step reads them."""
    listed = json.loads(task(home, chat, "list", "--json"))
    return [row for row in listed["tasks"] if row["text"] == name]


def question_signals(home):
    return [line["signal"] for line in home.signals() if line["flag"] == FLAG and line["event"] == "question"]


def test_hubs_pick_on_an_approval_is_marked_holds_the_step_and_only_the_users_own_yes_frees_it(home, chats):
    with given("SHED asks to message sam, as an approval, and its step send the note waits for that yes"):
        lobby, shed = start(home, chats, "SHED")
        ask(home, shed, "message sam", "Yes, send", "Hold", extra=("--approval",))
        task(home, shed, "add", "send the note", "--after", "YOU: message sam", "--sees", "the note to sam")
    with when("the coordinator records the yes as hub's own pick"):
        at(home, T + HOUR)
        printed = task(home, lobby, "answer", "message sam", "Yes, send", "--pick", "Yes, send", "--hub-pick")
    with then("the step stays held, for the reason that it is hub's pick, not that the wrong chat recorded it"):
        assert HUB_PICK_HELD in printed, printed
        assert "the coordinator records it" not in printed, printed
        assert "hub's pick (" in printed and "From the user" not in printed, printed
    with and_("a new read keeps the mark, and the roadmap asks for the user's own yes"):
        assert [row.get("hub_pick") for row in rows(home, shed, "message sam")] == [True]
        held = [line for line in steps(home) if "note to sam" in line]
        assert len(held) == 1 and OWN_YES in held[0], steps(home)
    with when("SHED writes its list again with a new working row"):
        task(home, shed, "now", "sand the door")
    with then("the mark and the held step are still there"):
        assert [row.get("hub_pick") for row in rows(home, shed, "message sam")] == [True]
        assert any(OWN_YES in line and "note to sam" in line for line in steps(home)), steps(home)
    with when("the coordinator undoes hub's pick"):
        task(home, lobby, "reopen", "message sam", "--chat", "SHED")
    with then("the undo is logged once, and the row waits on the user again without the mark"):
        assert question_signals(home).count("hub_pick_undone") == 1, home.signals()
        reopened = rows(home, shed, "message sam")
        assert [(row["state"], "hub_pick" in row) for row in reopened] == [("needs_you", False)]
    with when("the user types their own yes in the coordinator chat"):
        at(home, T + 2 * HOUR)
        context = typed(chats, "message sam: yes")
    with then("that yes goes on as the user's, and it frees send the note"):
        assert "From the user (" in context and "hub's pick" not in context, context
        assert "Next, you see the note to sam. SHED can start it now." in steps(home), steps(home)
    with and_("every signal line holds only a flag, an event, a signal name and a time"):
        assert all(set(line) == {"flag", "event", "signal", "time"} for line in home.signals())


def test_hubs_pick_on_a_decision_goes_on_as_hubs_and_frees_its_step_while_an_approval_still_waits(home, chats):
    with given("GARDEN asks the water plan, a decision its step dig the bed waits for, and SHED asks to message sam"):
        lobby, garden, shed = start(home, chats, "GARDEN", "SHED")
        ask(home, garden, "water plan", "Drip line", "Hand water")
        task(home, garden, "add", "dig the bed", "--after", "YOU: water plan", "--sees", "the dug bed")
        ask(home, shed, "message sam", "Yes, send", "Hold", extra=("--approval",))
    with when("the coordinator picks the recommended option of the water plan as hub's own pick"):
        printed = task(home, lobby, "answer", "water plan", "Drip line", "--pick", "Drip line", "--hub-pick")
    with then("the forward line sends it on as hub's pick, never as the user's words, with reopen as the undo"):
        assert 'as "hub\'s pick (' in printed and 'needs you "water plan"): Drip line"' in printed, printed
        assert "From the user" not in printed, printed
        assert "board task reopen 'water plan' --chat=GARDEN" in printed, printed
    with and_("the decision frees its step, and the approval still waits on the user"):
        assert "Next, you see the dug bed. GARDEN can start it now." in steps(home), steps(home)
        assert [row["state"] for row in rows(home, shed, "message sam")] == ["needs_you"]
        assert question_signals(home) == ["answered_soon"]
    with and_("--hub-pick on any other step is refused, and nothing changes"):
        code, err = task(home, lobby, "done", "water plan", "--hub-pick", check=False)
        assert code == 2 and "--hub-pick works only with answer" in err, err


def test_a_week_of_answers_and_put_offs_moves_every_hours_once_with_an_undo_and_a_pinned_value_stays(home, chats):
    with given("a week where five questions were answered soon after they were asked, two were put off a second "
               "time and then dropped, and the user undid one of hub's picks"):
        lobby, garden, shed = start(home, chats, "GARDEN", "SHED")
        home.step("on", "tuner")
        for number in range(5):
            at(home, T + number * 86400)
            ask(home, garden, f"seed {number}", "Yes", "No")
            at(home, T + number * 86400 + HOUR)
            task(home, lobby, "answer", f"seed {number}", "Yes", "--pick", "Yes")
        for name in ("door oil", "door paint"):
            ask(home, shed, name, "Linseed", "None")
            task(home, lobby, "defer", name, "--until", "2027-01-30")
            task(home, lobby, "defer", name, "--until", "2027-02-02")
            task(home, shed, "drop", name)
        ask(home, garden, "bed size", "Wide", "Narrow")
        task(home, lobby, "answer", "bed size", "Wide", "--pick", "Wide", "--hub-pick")
        task(home, lobby, "reopen", "bed size", "--chat", "GARDEN")
    with then("the log holds those counts under every_hours"):
        found = question_signals(home)
        assert [found.count(name) for name in ("answered_soon", "put_off_again", "dropped", "hub_pick_undone")] == \
            [6, 2, 2, 1], found
    with when("the next day's first session starts"):
        at(home, T + 7 * 86400)
        context = session_start(home).context
    with then("the tuner holds one candidate for every_hours, whose value code set to 6 from 4, with the counts"):
        reason = ("6 of 6 questions were answered within 4 hours, 2 were put off a second time, and you undid 1 of "
                  "hub's picks")
        assert pending(home) == [{"flag": FLAG, "value": "6", "reason": reason}], pending(home)
        assert "tuner decide" in context and FLAG in context
    with when("the recorded model answer picks it"):
        home.step("tuner", "decide", "--answer", os.path.join(ANSWERS, "tuner_question_pace.json"))
    with then("every_hours is 6, stored as the tuner's, with one history line and one band line with an undo"):
        assert home.settings()["flags"][FLAG] == {"value": 6, "by": "tuner"}
        changed = [line for line in home.history() if line.get("by") == "tuner"]
        assert len(changed) == 1 and changed[0]["reason"] == reason and changed[0]["flag"] == FLAG
        strip = json.loads(home.step("screen", "--json").stdout)["strip"]
        tuned = [entry for entry in strip if entry["id"] == changed[0]["id"]]
        assert len(tuned) == 1 and tuned[0]["buttons"] == [{"label": "Undo", "args": ["undo", changed[0]["id"]]}]
    with when("a day later a session starts after one new line that is not about questions"):
        at(home, T + 8 * 86400)
        with open(os.path.join(home.state, "signals.jsonl"), "a") as handle:
            handle.write(json.dumps({"flag": "demo_gate.dashes", "event": "PreToolUse", "signal": "warned",
                                     "time": home.env["HUB_TEST_NOW"]}) + "\n")
        session_start(home)
    with then("the tuner ran and proposes nothing, since no question line is new"):
        assert pending(home) == []
    with when("the user takes the undo, which pins every_hours, and another such week follows"):
        home.step("undo", changed[0]["id"])
        for number in range(5):
            at(home, T + (9 + number) * 86400)
            ask(home, garden, f"pot {number}", "Yes", "No")
            at(home, T + (9 + number) * 86400 + HOUR)
            task(home, lobby, "answer", f"pot {number}", "Yes", "--pick", "Yes")
        for name in ("hinge oil", "hinge paint"):
            ask(home, shed, name, "Linseed", "None")
            task(home, lobby, "defer", name, "--until", "2027-02-20")
            task(home, lobby, "defer", name, "--until", "2027-02-22")
        at(home, T + 15 * 86400)
        session_start(home)
    with then("the tuner proposes nothing, and the pinned value stays as the user set it"):
        assert pending(home) == []
        assert home.settings()["flags"][FLAG] == {"value": 4, "by": "user"}


def test_an_answer_long_after_its_due_day_is_late_and_two_late_answers_lower_every_hours(home, chats):
    with given("GARDEN asks two questions due on a day, and three more with no day"):
        lobby, garden = start(home, chats, "GARDEN")
        home.step("on", "tuner")
        for name in ("frost cover", "fence height"):
            ask(home, garden, name, "Yes", "No", extra=("--due", "2027-01-16"))
        for name in ("hose length", "tap type", "bin size"):
            ask(home, garden, name, "Yes", "No")
    with when("three days later the first two are answered, and the rest are put off once and then answered"):
        at(home, T + 3 * 86400)
        for name in ("frost cover", "fence height"):
            task(home, lobby, "answer", name, "Yes", "--pick", "Yes")
        at(home, T + 3 * 86400 + 600)
        for name in ("hose length", "tap type", "bin size"):
            task(home, lobby, "answer", name, "ask me later")
            task(home, lobby, "answer", name, "Yes", "--pick", "Yes")
    with then("all five answers are late, two after their due day and three long after they were asked"):
        found = question_signals(home)
        assert (found.count("answered_late"), found.count("answered_soon")) == (5, 0), found
    with when("the next session starts"):
        at(home, T + 4 * 86400)
        session_start(home)
    with then("the candidate lowers every_hours from 4 to 3"):
        assert pending(home) == [{"flag": FLAG, "value": "3", "reason": "5 of 5 questions were answered late"}]


def session_start(home):
    data = load_fixture("claude_code", "SessionStart.json")
    data["cwd"] = home.work
    return home.send("claude_code", "SessionStart", data)


def pending(home):
    path = os.path.join(home.state, "tuner", "pending.json")
    with open(path) as handle:
        return json.load(handle)["candidates"]

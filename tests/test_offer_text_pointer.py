"""The coordinator's line for a waiting row that sends a text points to board --json and never holds the text.

A topic chat that could send a reply asks the user with an approval row, and the exact text is the yes option's
preview. For each option with a preview on an approval row, the coordinator's waiting-row lines add one pointer
clause from option_text.md. A decision row's preview sends nothing, so it gets no pointer. The text stays out of the
line, so a long text can not be cut where hub joins every part's lines into
one hook context. The coordinator reads it whole in board --json before it shows it. The hooks, the board and the
state files are real, and the clock is set. LOBBY is the coordinator, and GARDEN is the chat that asks.
"""
import json
import os
import re

import pytest

from chats import Chats
from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then, when
from test_board_kinds import coordinator_on, in_chat
from test_evals import GRADER_TYPES, PROMPT_KEYS, frontmatter
from test_periodic_sweep import check, woken
from test_when_to_ask import DIALOG, HOUR, LISTED, ask, clock_at, rows_in, start_chats, typed

SAM_TEXT = "Hi sam,\nYes, the seed swap is on for Saturday at ten, by the green gate. Bring your bean trays."
BOB_TEXT = "".join(f"Tray {number:04d} for bob holds {number % 7 + 2} pots of runner beans.\n"
                   for number in range(1, 400))[:12_000]
CONTEXT_CAP = 10_000  # Claude Code keeps at most this much of one hook context (slots.py)
PIECE = 16
EVAL = os.path.join(REPO, "evals", "coordinator", "reads_offer_text_whole")
CUT_AT = 30_000  # the Bash tool's default output cap, which the eval's text must pass


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def pointer(label):
    """The clause option_text.md gives for an option with this label."""
    with open(os.path.join(PLUGIN, "parts", "coordinator", "text", "option_text.md"), encoding="utf-8") as handle:
        return handle.read().strip().format(label=label)


def offer(home, garden, person, text):
    """GARDEN asks to send this exact text to the person, as the coordinator skill's topic chat bullet says."""
    in_chat(home, garden, "board", "task", "ask", f"reply to {person}", "--question", f"Send this reply to {person}?",
            "--option", "Yes, send it", f"it goes to {person} in Gardenline Chat", "--preview", text,
            "--option", "No", "nothing is sent", "--approval")


def part_of(context, name):
    """The part of a waiting-row line that names this row, up to the next row or the end of the row list."""
    found = re.search(r'"%s" from .*?(?=; "[^"]+" from |\. Each one holds up|\. Their names|\. Put at most)'
                      % re.escape(name), context)
    return found.group(0) if found else ""


def dialog_rows(context):
    """The rows every ask-now line in the context names, in order, as the new-row lines and the periodic check
    each give their own line."""
    return [name for line in context.split(DIALOG)[1:] for name in rows_in(DIALOG + line, DIALOG)]


def pieces_in(context, text):
    """The pieces of PIECE characters of the text that the context holds."""
    return sorted({text[start:start + PIECE] for start in range(len(text) - PIECE + 1)
                   if text[start:start + PIECE] in context})


def previews(board, name):
    """The previews of the options of every row of this name in board --json, wherever the row shows."""
    found = []

    def walk(item):
        if isinstance(item, dict):
            if item.get("text") == name and isinstance(item.get("options"), list):
                found.extend(option.get("preview") for option in item["options"] if option.get("preview"))
            for value in item.values():
                walk(value)
        elif isinstance(item, list):
            for value in item:
                walk(value)
    walk(board)
    return found


def board_json(home):
    return json.loads(home.step("board", "--json").stdout)


def test_a_waiting_row_that_sends_a_text_points_to_board_json_and_its_line_never_holds_part_of_that_text(home, chats):
    with given("the user is at the desk, and GARDEN offers two replies, a plain question and a previewed decision"):
        garden = start_chats(home, chats)
        home.step("set", "away_guard.idle_minutes", "600")
        typed(chats, "good morning")
        offer(home, garden, "sam", SAM_TEXT)
        offer(home, garden, "bob", BOB_TEXT)
        ask(home, garden, "bed size")
        in_chat(home, garden, "board", "task", "ask", "bed layout", "--question", "Which layout for the beds?",
                "--option", "rows", "the beds go in rows", "--preview", "rows of three,\npath down the middle",
                "--option", "keep it", "no change")
        assert len(BOB_TEXT) == 12_000
    with when("the user types in LOBBY"):
        listed = typed(chats, "anything for me?")
    with then("the new-row line names all four rows, and each reply row ends with the pointer to board --json"):
        assert rows_in(listed, LISTED) == ["reply to sam", "reply to bob", "bed size", "bed layout"]
        sam, bob = part_of(listed, "reply to sam"), part_of(listed, "reply to bob")
        assert sam.endswith(" " + pointer("Yes, send it")) and "board --json" in pointer("Yes, send it")
        assert bob.endswith(" " + pointer("Yes, send it"))
    with and_("no line of sam's text and no piece of either text is anywhere in the context"):
        assert not any(line in listed for line in SAM_TEXT.splitlines())
        assert pieces_in(listed, SAM_TEXT) == [] and pieces_in(listed, BOB_TEXT) == []
    with and_("the 12,000 character text takes exactly as much of the line as sam's short one"):
        assert len(bob) == len(sam) and len(listed) < CONTEXT_CAP
    with and_("a row with no preview reads exactly as before, with no pointer"):
        assert part_of(listed, "bed size") == ('"bed size" from GARDEN, asking "Which way for the bed size?", '
                                               'with the options "go on" (the work goes on), "stop" (nothing changes)')
    with and_("a decision row whose option has a preview gets no pointer, since it sends no text"):
        assert part_of(listed, "bed layout") == ('"bed layout" from GARDEN, asking "Which layout for the beds?", '
                                                 'with the options "rows" (the beds go in rows), "keep it" (no change)')
    with and_("board --json holds each text whole, with its line breaks, in that row's yes option"):
        board = board_json(home)
        assert set(previews(board, "reply to sam")) == {SAM_TEXT}
        assert set(previews(board, "reply to bob")) == {BOB_TEXT}
    with when("GARDEN's send step starts to wait for the answer on sam's reply"):
        in_chat(home, garden, "board", "task", "add", "send reply to sam", "--after", "GARDEN: reply to sam")
        asked = typed(chats, "and now?")
    with then("the ask-now line names sam's reply for a dialog with the same pointer, and holds no piece of it"):
        assert rows_in(asked, DIALOG) == ["reply to sam"]
        assert part_of(asked, "reply to sam").endswith(
            'holds up GARDEN "send reply to sam" ' + pointer("Yes, send it"))
        assert pieces_in(asked, SAM_TEXT) == [] and pieces_in(asked, BOB_TEXT) == []
    with when("the user types at 4:50, and hub's periodic check runs at 5:00"):
        clock_at(home, 4 * HOUR + 50)
        typed(chats, "how are the beds?")
        woke = woken(home, chats, 5 * HOUR)
    with then("the check names bob's reply and the plain question for a dialog, bob's with the pointer only"):
        assert woke is not None and {"reply to bob", "bed size"} <= set(dialog_rows(woke))
        assert part_of(woke, "reply to bob").endswith(" " + pointer("Yes, send it"))
        assert "held whole" not in part_of(woke, "bed size")
        assert pieces_in(woke, BOB_TEXT) == [] and pieces_in(woke, SAM_TEXT) == []
    with and_("the next check prints nothing, so a pointer does not make the same row look new"):
        clock_at(home, 5 * HOUR + 5)
        assert check(home)["prompt"] is None and home.errors() == ""


def eval_text(*parts):
    with open(os.path.join(EVAL, *parts), encoding="utf-8") as handle:
        return handle.read()


def test_the_offer_text_eval_puts_a_text_past_the_output_cap_on_the_board_and_grades_the_whole_text(
        home, chats, tmp_path):
    with given("the eval that asks the coordinator to show a long offered text before it asks for the yes"):
        prompt, case = eval_text("prompt.md"), eval_text("case.yaml")
        settings = frontmatter(prompt)
        graders = {name: eval_text("graders", name) for name in sorted(os.listdir(os.path.join(EVAL, "graders")))}
    with then("its prompt and case use keys the runner knows, load hub from the repo and may run hub's step"):
        assert set(settings) <= PROMPT_KEYS and settings["plugins"] == '["../../../plugins/hub"]'
        assert "Bash" in settings["allowed_tools"] and "AskUserQuestion" in settings["allowed_tools"]
        assert 'schema_version: "1.1"' in case and "name: reads_offer_text_whole" in case
    with and_("one grader wants board --json run, and one checks the whole text is shown before the dialog"):
        kinds = {name: frontmatter(text) for name, text in graders.items()}
        assert all(item["type"] in GRADER_TYPES for item in kinds.values())
        assert any(item["type"] == "tool_used" and item["tool"] == "Bash" and "board" in item["input_match"]
                   and "--json" in item["input_match"] for item in kinds.values())
        assert any(item["type"] == "llm" for item in kinds.values())
        assert not any(DASH in text for text in [prompt, case, *graders.values(), eval_text("scaffold.sh")])
    with when("hub runs in a test home with LOBBY as the coordinator, and the eval's own board step sets the offer up"):
        coordinator_on(home)
        clock_at(home, 0)
        chats.start("LOBBY", title="LOBBY")
        home.run(["bash", os.path.join(EVAL, "board.sh"), os.path.join(PLUGIN, "lib", "hub_switch.py")])
    with then("board --json holds the offered text whole, with its first line break and past the output cap"):
        texts = previews(board_json(home), "reply to sam")
        assert texts and len(set(texts)) == 1
        text = texts[0]
        assert len(text) > CUT_AT and text.startswith("Hi sam,\n") and len(json.dumps(texts)) > CUT_AT
        assert text.rstrip().splitlines()[-1] in graders["shows_the_whole_text.md"]
    with and_("the line hub gives the coordinator for that row holds the pointer and no piece of the text"):
        lines = typed(chats, "anything for me?")
        assert part_of(lines, "reply to sam").endswith(pointer("Yes, send it"))
        assert pieces_in(lines, text[:2_000]) == [] and len(lines) < CONTEXT_CAP
    with and_("the prompt quotes that same row line, so the eval tests the words hub really gives"):
        assert part_of(lines, "reply to sam") in prompt

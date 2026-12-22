"""The texts for blocks the user turns on in the computer tools.

Every step refusal the computer tools add today will start off and stay in the code as a block the user turns on in
plain words, such as "block send buttons". A later PR wires each block to a switch. This scenario pins the words
first, so they can be reviewed before the logic: the refusal line of each block, the general line that follows every
refusal, the server's instruction line, the refusal of cua-driver in a shell, the lines for an app added or a list
reset without the user's words, and the refusal of an undo that would give an app back. No code reads these files
yet, so every live text stays true until the logic lands. The logic PR replaces the last check here with its own
scenarios, which read these files in real refusals.
"""
import glob
import os
import re

from conftest import DASH, PLUGIN
from steps import and_, given, then

PART = os.path.join(PLUGIN, "parts", "computer_control")
TEXT = os.path.join(PART, "text")
SKILL = os.path.join(PART, "skill", "SKILL.md")
FLAG = "computer_control.blocks."
# The blocks that refuse a step, then the ones whose refusal says the word the step showed.
STEP_BLOCKS = ("permission_buttons", "payment_buttons", "send_buttons", "settings_ways", "mac_session",
               "password_fields", "shortcuts", "web_links", "force_quit")
WORD_BLOCKS = {"permission_buttons", "payment_buttons", "send_buttons", "settings_ways", "mac_session", "words"}
# Two more lines for steps with no word to show, each under the flag of the block that refuses it: a chat's request for
# the system's permission prompts, and the Apple menu, whose title can be the Apple logo.
FLAG_OF = {"permission_prompts": "permission_buttons", "apple_menu": "mac_session"}
ROW_KEYS = ["permission_buttons", "permission_prompts", "payment_buttons", "send_buttons", "settings_ways",
            "mac_session", "apple_menu", "password_fields", "shortcuts", "web_links", "force_quit", "words"]
# Each one-line file and the values it fills.
LINES = {"not_around.md": set(), "instructions.md": {"apps"}, "bash_refused.md": set(),
         "app_added.md": {"name", "bundle_id"}, "reset_done.md": {"apps"}, "undo_needs_words.md": {"apps"}}
# Ways around a refusal. A text may name one only in a sentence that says not to use it.
AROUND = re.compile(r"\b(bash|osascript|python|another app|by position|position on the screen|claude desktop)\b",
                    re.IGNORECASE)
NOT_TO_DO = re.compile(r"\b(do not|never)\b", re.IGNORECASE)
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
# A sentence that opens with a short label and a colon, such as "Note: text", which the writing rules refuse.
LABEL_COLON = re.compile(r"(?:^|[.!?] )[A-Za-z][A-Za-z ]{0,30}: ")


def read(name):
    with open(os.path.join(TEXT, name), encoding="utf-8") as handle:
        return handle.read()


def table(text):
    """The key=text lines of a table file, in order, as (key, text) pairs."""
    return [tuple(line.split("=", 1)) for line in text.splitlines()]


def places(text):
    return set(re.findall(r"(?<!\{)\{(\w+)\}(?!\})", text))


def sentences(text):
    return re.split(r"(?<=[.?]) (?=[A-Z\"])", text.strip())


def test_the_block_texts_are_ready_and_no_code_reads_them_yet():
    with given("the refusal table of the blocks"):
        rows = table(read("block_refused.md"))
        keys = [key for key, _ in rows]
    with then("each step block has a refusal line, and so has the user's own word list"):
        assert keys == ROW_KEYS, keys
        assert {FLAG_OF.get(key, key) for key in keys} == {*STEP_BLOCKS, "words"}, keys
    for key, line in rows:
        with and_(f"the {key} line names its block by flag id, and says the word only when the step has one"):
            assert f"({FLAG}{FLAG_OF.get(key, key)})." in line, line
            assert places(line) == ({"word"} if key in WORD_BLOCKS else set()), line
            assert f'"{{word}}"' in line if key in WORD_BLOCKS else True
        with and_(f"the {key} line names what holds the word, since it follows \"hub refused this step.\""):
            assert not line.startswith("It "), line
            assert line.startswith('The row or menu item says "{word}"') if key in WORD_BLOCKS else True, line
        with and_(f"the {key} line says the user blocks it, and not how to take the block off"):
            assert "the user blocks" in line.lower(), line
            assert "{{step}}" not in line and not re.search(r"\b(off|undo|switch)\b", line), line

    with given("the general line that follows every refusal, also one of the app list"):
        around = read("not_around.md")
    with then("it keeps the line that tells the chat not to go around a refusal, and to tell the user"):
        assert "Do not try it another way" in around and "Tell the user" in around
        assert FLAG not in around

    with given("the server's instruction line, which a chat gets once when the tools start"):
        instructions = read("instructions.md")
    with then("it names the apps and how to act, says a refusal is on purpose, and names no block"):
        assert "{apps}" in instructions and "get_window_state" in instructions and "element_token" in instructions
        assert "on purpose" in instructions and "do not try it another way" in instructions.lower()
        assert FLAG not in instructions
        assert not [block for block in (*STEP_BLOCKS, "driver_in_bash", "app_words") if block in instructions]
    with and_("it names each source of a refusal that stays, so a refusal from a tool check reads as true too"):
        assert "by the app list, a check that keeps the tools working, or a block the user turned on" in instructions

    with given("the refusal of cua-driver in a shell, for when the user turns that block on"):
        bash = read("bash_refused.md")
    with then("it names its block and points the chat to the computer tools"):
        assert f"({FLAG}driver_in_bash)" in bash and "mcp__plugin_hub_computer__*" in bash

    with given("the lines for an app added, or the list reset, while adding an app needs no words"):
        added, reset = read("app_added.md"), read("reset_done.md")
    with then("each says what changed, that the log keeps who did it and when, and how to take it back"):
        for line in (added, reset):
            assert "who added it" in line or "who reset it" in line, line
            assert "which chat" not in line and "when" in line and "undo" in line, line
        assert "Added {name} ({bundle_id})" in added and 'computer remove "{name}"' in added
        assert "{apps}" in reset and "computer remove" in reset

    with given("the refusal of an undo that would give an app back while the user blocks adds without words"):
        undo = read("undo_needs_words.md")
    with then("it names the block and points to computer add with the user's words"):
        assert f"({FLAG}app_words)" in undo and "computer add" in undo and "--words" in undo

    every = {name: read(name) for name in ("block_refused.md", *LINES)}
    for name, text in every.items():
        with and_(f"{name} fills only its own values, one line each, in plain writing"):
            if name in LINES:
                assert text.endswith("\n") and "\n" not in text[:-1], name
                assert places(text) == LINES[name], (name, places(text))
            assert DASH not in text and not PRIVATE_PATH.search(text) and "  " not in text, name
            assert not LABEL_COLON.search(text.replace("mcp__plugin_hub_computer__*", "")), name
        with and_(f"{name} names a way around a refusal only to say not to use it"):
            for line in (text if name in LINES else "\n".join(line for _, line in table(text))).splitlines():
                for sentence in sentences(line):
                    assert not AROUND.search(sentence) or NOT_TO_DO.search(sentence), (name, sentence)

    with given("the computer skill's line on how to act in a window"):
        with open(SKILL, encoding="utf-8") as handle:
            skill = handle.read()
    with then("it acts by element_token, and says as a plain fact that a click by position is not checked"):
        assert "Act on its rows by `element_token`." in skill
        assert "A click by a position on the screen is not checked against the user's rules." in skill
        assert "never by a position on the screen" not in skill

    with then("no code reads the new files yet, so every live refusal text stays true until the logic lands"):
        # hub's text readers add ".md" themselves, as text("not_around") would, so the search is for the bare names.
        # Many parts use "instructions" as a switch id, so that name is searched only in the computer part's code.
        names = [name[:-len(".md")] for name in every if name != "instructions.md"]
        code = [path for pattern in ("**/*.py", "**/*.json", "**/*.ts", "**/*.tsx", "**/*.sh")
                for path in glob.glob(os.path.join(PLUGIN, pattern), recursive=True)]
        for path in code:
            with open(path, encoding="utf-8", errors="replace") as handle:
                found = handle.read()
            assert not [name for name in names if re.search(rf"\b{name}\b", found)], path
            if path.startswith(PART + os.sep):
                assert not re.search(r"[\"']instructions(?:\.md)?[\"']", found), path

"""The texts for a saved scenario, project words and setup weight.

hub-learn saves each miss as a test scenario beside the rule it wrote
(learn.lessons.scenario). It keeps the project's own terms in one words.md note
in the memory folder (learn.words). Both steps work once they ship, and both
switches start on. The start line that shows the words waits for its code, and
so do the setup weight texts, whose switch comes with the code that counts.
These scenarios pin the values that code will fill in. None of the texts loads
into every chat.
"""
import os
import re

from conftest import DASH, PLUGIN
from steps import and_, given, then, when
from test_parts_on_by_default import switches

PARTS = os.path.join(PLUGIN, "parts")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
PRIVATE_PATH = re.compile(r"~/(?!\.claude/)|/Users/|/home/|/tmp/")
SWITCHES = ("learn.lessons.scenario", "learn.words")
SCENARIO_BULLET = "Then save the miss as a test scenario, so the rule can be scored against its old text later."
MADE_UP = "Replace every name, path, address, key and line of chat text with made-up ones"
WORDS_STEP = "10. **Keep the project's words.**"
WORDS_POINTER = "When the correction is about a word, also do step 10 below."
# Each setup weight text and the values its code will pass.
WEIGHT_TEXTS = {
    "setup_weight.md": {"tokens", "files", "findings"},
    "setup_weight_file_line.md": {"path", "tokens"},
    "setup_weight_twice_line.md": {"line", "path", "other"},
    "setup_weight_paths_line.md": {"path", "paths"},
}


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


def installed_learn(home):
    return read(home.root, ".claude", "skills", "hub-learn", "SKILL.md")


def public(text):
    return DASH not in text and not PRIVATE_PATH.search(text) and "hubctl" not in text.casefold()


def filled(text, values):
    return text.format(**{value: f"<{value}>" for value in values})


def test_sam_corrects_a_seed_planner_term_and_hub_learn_saves_a_made_up_scenario_and_keeps_the_word(home):
    with given("hub is installed for a user who changed nothing"):
        home.install()
        flags = home.show("--all")["flags"]
    with then("the two new learn switches start on and run"):
        for flag_id in SWITCHES:
            assert flags[flag_id]["runs"], flag_id
    with and_("their lines in /hub say what they do, and that scoring waits for an ask"):
        does = {flag_id: data["does"] for flag_id, data in switches(home) if flag_id in SWITCHES}
        assert "made-up names" in does["learn.lessons.scenario"]
        assert "only when you ask" in does["learn.lessons.scenario"]
        assert "words.md" in does["learn.words"] and "agent brief" in does["learn.words"]
        assert "start" not in does["learn.words"], "the start line waits for its code"
    with when("sam's chat GARDEN loads hub-learn after the correction \"it is the Seed Planner, not the planner app\""):
        skill = installed_learn(home)
    with then("step 8 saves the miss as a scenario with made-up names, beside the rule, scored only on an ask"):
        assert skill.count(SCENARIO_BULLET) == 1
        assert MADE_UP in skill and "evals/learned/<short-name>/" in skill
        assert "save nothing while a real one is left" in skill
        assert "only when the user asks" in skill and "paid model call" in skill
    with and_("step 10 keeps the term in words.md in the memory folder, and the brief carries it to agents"):
        assert skill.count(WORDS_STEP) == 1 and skill.count(WORDS_POINTER) == 1
        assert "`words.md`" in skill and "`MEMORY.md`" in skill
        assert "Agents do not see memory. Put the terms a job needs in each agent brief." in skill
        assert "A term the user did not say is never added from your own reading." in skill
        assert "The note is the term's one home, so write no rule for it in step 2." in skill
        assert "Seed Planner" in skill
    with and_("the shipped skill holds no em dash and no home path, and the built one no marker"):
        assert public(read(PARTS, "learn", "skill", "SKILL.md")) and "<!-- hub:" not in skill
    with when('the user says "turn off learn words"'):
        home.step("off", "learn.words")
        skill = installed_learn(home)
    with then("step 10 and its pointer are gone, and the scenario bullet stays"):
        assert WORDS_STEP not in skill and WORDS_POINTER not in skill
        assert SCENARIO_BULLET in skill
    with when('the user says "turn off learn lessons scenario"'):
        home.step("off", "learn.lessons.scenario")
        skill = installed_learn(home)
    with then("the bullet is gone, and the rest of step 8 stays"):
        assert SCENARIO_BULLET not in skill and MADE_UP not in skill
        assert "8. **Record the lesson,**" in skill


def test_the_words_start_line_and_the_setup_weight_texts_fill_the_values_their_code_will_pass():
    with given("the words start line, which the learn part will show above the terms"):
        line = read(PARTS, "learn", "text", "words_start_line.md")
    with then("it is one line that takes only the note's path, and sends the terms on in each agent brief"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert set(VALUE.findall(line)) == {"path"}
        assert "agent brief" in line and "agents do not see memory" in line
        assert public(line)
    for name, values in WEIGHT_TEXTS.items():
        with when(f"the tuner's {name} is read"):
            text = read(PARTS, "tuner", "text", name)
        with then(f"it uses exactly {sorted(values)} and leaves no brace once filled"):
            assert set(VALUE.findall(text)) == values, name
            assert not re.search(r"[{}]", filled(text, values)), name
            assert public(text), name
        if name.endswith("_line.md"):
            with and_("it is one list line"):
                assert text.startswith("- ") and text.endswith("\n") and "\n" not in text[:-1], name
    with then("the weight list says hub changed none of the files, and that nothing changes before a yes"):
        block = read(PARTS, "tuner", "text", "setup_weight.md")
        assert "hub changed none of them." in block and "nothing changes before your yes" in block
    with when("the code fills the list for a 9 KB CLAUDE.md, one rule said twice and one rule only for Python files"):
        lines = [read(PARTS, "tuner", "text", "setup_weight_file_line.md").format(path="CLAUDE.md", tokens="2,300"),
                 read(PARTS, "tuner", "text", "setup_weight_twice_line.md").format(
                     line="Water the beds before noon.", path="CLAUDE.md", other="rules/garden.md"),
                 read(PARTS, "tuner", "text", "setup_weight_paths_line.md").format(
                     path="rules/python.md", paths="*.py")]
        shown = block.format(tokens="2,900", files=lines[0].rstrip("\n"), findings="".join(lines[1:]).rstrip("\n"))
    with then("the user reads three list lines, each naming its file"):
        assert [row for row in shown.splitlines() if row.startswith("- ")] == [row.rstrip("\n") for row in lines]
        assert "about 2,900 tokens" in shown and "*.py" in shown

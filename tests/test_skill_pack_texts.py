"""The texts of the zones, ledger, learn and setup questions.

Zones tell how far a file's folder reaches (this machine or a git remote) and
ask before private content goes further. The coordinator keeps a local ledger.
The learn skill turns a correction into one lasting rule and checks the zone
first. Setup will ask which of two same-job skills to keep. These scenarios pin
what the logic fills in and what each text tells the reader, so the texts can
be reviewed on their own.
"""
import os
import re
import sys
import types

from conftest import DASH, PLUGIN
from steps import and_, given, then, when
from test_text_limit import name_and_description

PARTS = os.path.join(PLUGIN, "parts")
CORE_TEXT = os.path.join(PARTS, "core", "text")
LEARN_SKILL = os.path.join(PARTS, "learn", "skill")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# The values the zone and share logic passes to each text.
ZONE_FILL = {"path", "name", "zone", "reach", "instead"}
# Each zone text and the values it uses.
ZONE_TEXTS = {
    ("core", "zone_ok.md"): {"path", "reach"},
    ("core", "reach_local.md"): set(),
    ("core", "reach_share.md"): {"remote"},
    ("core", "reach_unknown.md"): set(),
    ("core", "instead_unknown.md"): {"name", "projects"},
    ("core", "zone_question.md"): ZONE_FILL,
    ("core", "zone_no_local.md"): ZONE_FILL | {"instead_reach"},
}
# Other core texts, which their own scenarios pin, such as the relay input guard's refusal and a private chat's texts.
OTHER_CORE_TEXTS = ["kept_as_written_refusal.md", "private_chat_notice.md", "private_chat_refusal.md",
                    "private_chat_cleared.md", "private_chat_kept.md", "private_chat_npm.md",
                    "private_chat_uninstall.md", "private_chat_cleared_left.md"]
# The values setup passes to the doubles question.
DOUBLES_VALUES = {"yours", "hub_skill"}
ONE_LINE = {"zone_ok.md", "reach_local.md", "reach_share.md", "reach_unknown.md", "instead_unknown.md"}
# The reach texts end the sentence "its folder ...", and the logic adds the full stop.
REACH = {"reach_local.md", "reach_share.md", "reach_unknown.md"}
OPTION_LINE = re.compile(r"^- \*\*(.+?)\*\*\. (.+)$")
LEARN_SECTIONS = ["learn.instructions.hooks", "learn.instructions.ledger_and_memory", "learn.lessons", "learn.picture"]
# The text no switch may remove, because it keeps the user safe or carries the method.
LEARN_FIXED = ("another skill whose description says it turns corrections into lasting rules",
               "skip hub-learn itself", "Quote the user's exact words", "~/.claude/CLAUDE.md", "Search before writing",
               'If the user did not say "remember this" or similar words, show the rule and its file, and ask',
               "{{step}} zone <path> --for sync", "If the first word is `ask`, write nothing",
               "If the first word is `ok`, the file may go there",
               "If the command fails or prints anything else, write nothing",
               "Never soften or delete one of the user's rules", "Apply it now",
               "Write the principle first", "name two cases in other topics that it covers",
               "A broader rule never widens a permission", "apply it to the other work that runs now",
               "the redo is that result, delivered by hand now",
               "When it is that hub asked the user for a step hub could take, the redo is hub taking that step now")
# The room the learn skill's name and description may take in every chat's skill list once it goes live.
LEARN_LISTING_LIMIT = 300
# What the user says or does that should start the learn skill.
LEARN_TRIGGERS = ("remember this", "update your instructions", "so this never happens again",
                  "repeats a correction")
# Made-up values the zone logic passes for the rules file watering.md in the GARDEN chat's repo.
GARDEN_PATH = "/home/sam/garden/rules/watering.md"
GARDEN_REMOTE = "https://example.com/sam/garden-rules.git"
GARDEN_PROJECTS = "/home/sam/.claude/projects"


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


def one_line(text):
    return text.endswith("\n") and "\n" not in text[:-1] and text.strip() != ""


def filled(text, values):
    """The text with each value set to its own name, the way str.format fills it."""
    return text.format(**{value: f"<{value}>" for value in values})


def built_learn_skill(every_switch_runs):
    """The learn skill as hub's own build makes it, with both of its switches on or both off."""
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import build
    flags = {flag_id: {"runs": every_switch_runs, "value": None} for flag_id in LEARN_SECTIONS}
    text, _ = build.build(read(LEARN_SKILL, "SKILL.md"), types.SimpleNamespace(id="learn"), flags, "SKILL.md")
    return text


def zone_question_parts(question):
    """(what the chat reads first, the question the user sees, what the chat must do after the answer)."""
    before, _, rest = question.partition("word for word:\n\n")
    asked, _, after = rest.partition("\n\n")
    return before, asked, after


def plain(name, text):
    assert DASH not in text, name
    assert not re.search(r"~/|/Users/|/home/", text), name
    assert "hubctl" not in text.casefold(), name


def test_the_zone_texts_fill_the_values_their_logic_passes():
    with given("the core text folder"):
        shipped = sorted(os.listdir(CORE_TEXT))
    with then("it holds exactly the zone texts and the other core texts"):
        assert shipped == sorted([name for part, name in ZONE_TEXTS if part == "core"] + OTHER_CORE_TEXTS)
    for (part, name), values in ZONE_TEXTS.items():
        with when(f"{part}'s {name} is read"):
            text = read(PARTS, part, "text", name)
        with then(f"it uses exactly {sorted(values)} and leaves no brace once filled"):
            assert set(VALUE.findall(text)) == values, name
            assert not re.search(r"[{}]", filled(text, values)), name
        with and_("it has no em dash, names no home folder and no hubctl"):
            plain(name, text)
        if name in ONE_LINE:
            with and_("it is one line"):
                assert one_line(text), name
        if name in REACH:
            with and_("it ends a sentence the logic closes, so it has no full stop of its own"):
                assert not text.strip().endswith("."), name
    with then("the zone question offers keep it local first, then skip, and no way for the chat to share"):
        question = read(CORE_TEXT, "zone_question.md")
        options = [match[1] for match in map(OPTION_LINE.match, question.splitlines()) if match]
        assert options == ["Keep it local (Recommended)", "Skip"]
        assert "share {" not in question.casefold()
    with and_("it tells the user how to share later, and the chat never to write the file"):
        assert "To share it later, write it there yourself." in question
        assert "Never write to {path}." in question
    with then("when the memory folder would be shared too, the question offers only to show the rule, or skip"):
        no_local = read(CORE_TEXT, "zone_no_local.md")
        options = [match[1] for match in map(OPTION_LINE.match, no_local.splitlines()) if match]
        assert options == ["Show it here (Recommended)", "Skip"]
        assert "share {" not in no_local.casefold()
        assert "Never write to {path} or to {instead}." in no_local


def test_the_doubles_question_fills_its_values_and_offers_keep_yours_before_keep_both():
    with when("the tuner's doubles_question.md is read"):
        text = read(PARTS, "tuner", "text", "doubles_question.md")
    with then(f"it uses exactly {sorted(DOUBLES_VALUES)} and leaves no brace once filled"):
        assert set(VALUE.findall(text)) == DOUBLES_VALUES
        assert not re.search(r"[{}]", filled(text, DOUBLES_VALUES))
    with and_("it has no em dash, names no home folder and no hubctl"):
        plain("doubles_question.md", text)
    with then("it asks first, then offers keep yours before keep both"):
        first, *rest = text.splitlines()
        assert first.endswith("?") and set(VALUE.findall(first)) == DOUBLES_VALUES
        assert [match[1] for match in map(OPTION_LINE.match, rest) if match] == ["Keep yours (Recommended)",
                                                                                 "Keep both"]


def test_the_learn_skill_checks_the_zone_before_each_write_and_marks_only_its_three_switchable_sections():
    with given("the learn skill's files"):
        skill = read(LEARN_SKILL, "SKILL.md")
        batch = read(LEARN_SKILL, "references", "batch.md")
    with then("its front matter names hub-learn and its body points to the batch reference"):
        assert skill.startswith("---\nname: hub-learn\n")
        assert "`references/batch.md`" in skill
    with and_("the batch reference sends each write through the zone check too"):
        assert "zone check in step 5" in batch
    markers = re.findall(r"<!-- hub:section ([a-z_.]+) -->", skill)
    with then("it marks exactly the hooks, ledger and memory, and editor copy sections, each one closed"):
        assert sorted(set(markers)) == sorted(LEARN_SECTIONS)
        assert len(markers) == skill.count("<!-- hub:end -->")
    with and_("the fixed lines sit outside every section, so no switch removes them"):
        outside = re.sub(r"<!-- hub:section [a-z_.]+ -->.*?<!-- hub:end -->", "", skill, flags=re.S)
        for words in LEARN_FIXED:
            assert words in outside, words
    with and_("it asks before a write that reaches further, and never offers to share for the user"):
        assert "If they keep it local, write the rule to the place it offers" in outside
        assert "share <folder>" not in outside and "Share it" not in outside
    with and_("neither file has an em dash or names hubctl"):
        for name, text in (("SKILL.md", skill), ("batch.md", batch)):
            assert DASH not in text and "hubctl" not in text.casefold(), name
    with when("hub reads its parts"):
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        from hub import tree
        manifests = tree.manifest_paths(PARTS)
    with then("learn has a manifest, and each marked section is one of its switches"):
        assert os.path.join(PARTS, "learn", "part.json") in manifests
        switches = {node.id for node in tree.load(PARTS).nodes.values() if node.id.startswith("learn.")}
        assert set(LEARN_SECTIONS) <= switches


def test_the_learn_skills_texts_are_ready_to_go_live():
    with given("the learn skill, built by hub's own build with both of its switches on, and with both off"):
        built = {runs: built_learn_skill(runs) for runs in (True, False)}
    with when("its name and description are counted the way the always-loaded limit test counts them"):
        listing = name_and_description(os.path.join(LEARN_SKILL, "SKILL.md"))
    with then("they fit in 300 characters and keep the words that start the skill"):
        assert len(listing) <= LEARN_LISTING_LIMIT, len(listing)
        for words in LEARN_TRIGGERS:
            assert words in listing, words
    for runs, text in built.items():
        with then(f"with both switches {'on' if runs else 'off'}, every fixed line is in the built skill"):
            assert "{{step}}" not in text and "<!-- hub:" not in text
            for words in LEARN_FIXED:
                assert words.replace("{{step}} ", "") in text, words
        with and_("it writes only on ok, and promises no share step and no guard that hub does not have"):
            assert "Any other first word" not in text and "hub also checks this itself" not in text
            assert "share <folder>" not in text and "Share it" not in text
    with and_("the hooks step is there only while its switch is on"):
        assert "~/.claude/settings.json" in built[True] and "~/.claude/settings.json" not in built[False]
    with when("the zone logic fills its texts for watering.md in GARDEN's repo, whose remote others can read"):
        reach = read(CORE_TEXT, "reach_share.md").strip().format(remote=GARDEN_REMOTE)
        instead = read(CORE_TEXT, "instead_unknown.md").strip().format(name="watering.md", projects=GARDEN_PROJECTS)
        question = read(CORE_TEXT, "zone_question.md").format(path=GARDEN_PATH, name="watering.md", zone="sync",
                                                              reach=reach, instead=instead)
        before, asked, after = zone_question_parts(question)
    with then("no brace is left, and the user gets one question that names the remote and the memory folder"):
        assert not re.search(r"[{}]", question)
        first, *options = asked.splitlines()
        assert first.endswith("Where should it go?") and GARDEN_REMOTE in first
        assert "To share it later, write it there yourself." in first
        assert [OPTION_LINE.match(line)[1] for line in options] == ["Keep it local (Recommended)", "Skip"]
        assert f"{GARDEN_PROJECTS}, which stays on this machine" in options[0] and "memory folder" in options[0]
    with and_("the chat is told never to write the shared file, and to list the local copy in MEMORY.md"):
        assert GARDEN_PATH in before
        assert after.startswith(f"Never write to {GARDEN_PATH}.") and "MEMORY.md" in after
    with when("the folder stays on this machine instead"):
        answer = read(CORE_TEXT, "zone_ok.md").format(path=GARDEN_PATH, reach=read(CORE_TEXT, "reach_local.md").strip())
    with then("the text says why, and the zone command puts the bare word ok on the line above it"):
        assert answer.strip() == f"{GARDEN_PATH} may be written, because its folder stays on this machine."

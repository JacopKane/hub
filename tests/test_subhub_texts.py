"""The texts for sub-hubs: the subhub part, its hub-subhub skill and the lines the user sees.

A sub-hub is a background chat that the coordinator starts to take the idle notices and notes of a group of
chats, so they stop crowding the coordinator. The commands that start and end one arrive in a later PR. These
scenarios pin the words first: the skill a sub-hub reads, the line the user sees when one starts or ends, and
the room the skill's listing line takes in the text every chat loads.
"""
import os

from conftest import DASH, FLAGS_PAGE, PLUGIN
from steps import and_, given, then, when
from test_text_limit import ALWAYS_LOADED_LIMIT, always_loaded, name_and_description, turn_everything_on

PART = "subhub"
SKILL_NAME = "hub-subhub"
TEXT = os.path.join(PLUGIN, "parts", PART, "text")
DESCRIPTION = "For sub-hubs only."
# One phrase for each rule of the skill, in the order the skill gives them.
OUTLINE = [
    "Follow each job to its outcome",
    "`notify_when_idle: true` on a message you send that chat anyway",
    "only while the chat is busy",
    "uses up the subscription",
    "ask again with each step",
    "a subscription ended",
    "give it its next step or tell the coordinator the chat is done",
    "says where its notes go",
    "an open question for the user",
    "Too many messages to this session just now",
    "subscribed nothing",
    "`run_in_background`",
    "never a sleep in the foreground",
    "send the step again with `notify_when_idle: true`",
    "name the refusal in your next status line",
    "one status line",
    "idle notices and notes you took",
    "belong elsewhere",
    "your group changed",
    "A close question from hub means your group is empty. Give no more steps and answer it.",
    "Never open a question dialog",
    "mail send user",
    "mail send coordinator",
    "a report for the user",
    "never as a step",
    "only the coordinator relays the user's words",
]
# The fixed part of the user's line, filled. The coordinator adds the reason.
STARTED = "GARDEN now looks after SHED and PORCH. Say stop GARDEN to take SHED and PORCH back."
ENDED = {
    "closed": "GARDEN closed, and I look after SHED and PORCH again.",
    "asked": "GARDEN was asked to close, and I look after SHED and PORCH again.",
    "refused": "GARDEN was not closed, and I look after SHED and PORCH again.",
}
# The two descriptions that were cut to make room for the skill's line, by their counted length.
CUT_LINES = {"hub-humanize": 238, "hub-pr": 220}


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def skill_link(home):
    return os.path.join(home.root, ".claude", "skills", SKILL_NAME)


def table(name):
    """A key=text table, as hub's table_text reads it."""
    return dict(line.split("=", 1) for line in read(os.path.join(TEXT, name)).splitlines() if "=" in line)


def out_of_order(words, phrases):
    """The phrases that are missing, or that come before the one listed ahead of them."""
    missing, place = [], 0
    for phrase in phrases:
        found = words.find(phrase, place)
        if found < 0:
            missing.append(phrase)
        else:
            place = found + len(phrase)
    return missing


def test_hub_ships_the_sub_hub_part_links_its_skill_and_takes_it_away_with_one_switch(home):
    with given("hub from this branch, installed in a fresh HOME"):
        home.install()
    with then("subhub is listed and on by default"):
        flags = home.show("--all")["flags"]
        assert flags[PART]["runs"] and flags[PART]["value"] == "on" and flags[PART]["by"] == "default"
    with and_("its skill is linked as hub-subhub, with the short description that keeps other chats from loading it"):
        path = os.path.join(skill_link(home), "SKILL.md")
        assert name_and_description(path) == f"{SKILL_NAME}: {DESCRIPTION}"
    with and_("its text walks the sub-hub's rules in order, runs hub's own steps and has no em dash"):
        text = read(path)
        assert out_of_order(" ".join(text.split()), OUTLINE) == []
        assert "{{step}}" not in text and DASH not in text
    with when("the user turns sub-hubs off"):
        home.step("off", PART)
    with then("the skill is no longer linked"):
        assert not os.path.lexists(skill_link(home))
    with when("the user turns them on again"):
        home.step("on", PART)
    with then("the same text is back"):
        assert read(path) == text


def test_the_user_sees_one_line_when_a_sub_hub_starts_or_ends_in_each_of_its_forms(home):
    with given("the line files of the subhub part"):
        started = read(os.path.join(TEXT, "subhub_started.md"))
        ended = table("subhub_ended.md")
    with then("the start line names the sub-hub, its chats and the undo words, on one line"):
        assert started.endswith("\n") and "\n" not in started[:-1]
        assert started.strip().format(name="GARDEN", chats="SHED and PORCH") == STARTED
    with and_("the end line has a form for a close, for a busy sub-hub that was only asked, and for a refused close"):
        assert {form: line.format(name="GARDEN", chats="SHED and PORCH") for form, line in ended.items()} == ENDED
    with and_("one chat reads as well as two"):
        assert ended["refused"].format(name="DECK", chats="LOBBY") == \
            "DECK was not closed, and I look after LOBBY again."
    with and_("the flags page lists the part as on, and its summary counts it"):
        flags_page = read(FLAGS_PAGE)
        assert '| subhub |' in flags_page and "Core, 42 parts and one planned part" in flags_page
    with and_("no line names a person or uses an em dash"):
        assert DASH not in started + "".join(ended.values())


def test_the_sub_hub_line_fits_in_the_text_every_chat_loads_with_the_two_cuts(home):
    with given("a hub with every switch on"):
        turn_everything_on(home)
    with when("a chat starts"):
        text = always_loaded(home)
    with then("the two cut descriptions have their new lengths, and each keeps its trigger words"):
        skills = os.path.join(home.root, ".claude", "skills")
        lines = {name: name_and_description(os.path.join(skills, name, "SKILL.md")) for name in CUT_LINES}
        assert {name: len(line) for name, line in lines.items()} == CUT_LINES
        assert "a PR title or body" in lines["hub-pr"]
        assert "committed or published" in lines["hub-humanize"]
    with and_("the sub-hub line is counted, and the total stays within the limit"):
        assert f"{SKILL_NAME}: {DESCRIPTION}" in text
        assert len(text) <= ALWAYS_LOADED_LIMIT

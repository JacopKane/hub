"""The text hub loads into every chat stays under one limit.

Every user pays for this text in every chat, so a change that needs more room than is left has to make it.
"""
import glob
import os
import shutil

from steps import given, then, when
from test_board_instructions import step_words
from test_parts_on_by_default import switches
from test_start_text_and_links import add_part, front_matter, session_start

# Every user pays for this text in every chat. A raise waits for a maintainer's yes (CONTRIBUTING.md).
ALWAYS_LOADED_LIMIT = 20_700


def turn_everything_on(home):
    """Install hub for a user who turned on every switch that starts off. Returns the ids of those switches."""
    starts_off = [flag_id for flag_id, data in switches(home)
                  if data.get("default", "on" if "." in flag_id else "off") != "on"]
    home.switch_on(*starts_off)
    home.install()
    return starts_off


def name_and_description(path):
    fields = front_matter(path)
    return f"{fields['name']}: {fields['description']}"


def always_loaded(home):
    """The start text, then the name and description of each agent and skill.

    The path in hub's own commands has a different length on each machine, so each command counts as {{step}}.
    """
    start_text, _ = session_start(home)
    claude = os.path.join(home.root, ".claude")
    listed = [path for pattern in (os.path.join(claude, "agents", "*.md"),
                                   os.path.join(claude, "skills", "*", "SKILL.md"),
                                   os.path.join(home.plugin, "skills", "*", "SKILL.md"))
              for path in sorted(glob.glob(pattern))]
    return start_text.replace(step_words(home), "{{step}}") + "".join(map(name_and_description, listed))


def over_the_limit(count):
    """What to tell the author of a change that passes the limit, or an empty string."""
    if count <= ALWAYS_LOADED_LIMIT:
        return ""
    return (f"With every switch on, hub loads {count:,} characters into every chat, "
            f"{count - ALWAYS_LOADED_LIMIT:,} more than the limit of {ALWAYS_LOADED_LIMIT:,}. Every user pays for "
            "this text in every chat, so make room in this pull request. Move text that only some chats need into a "
            "skill, or shorten older text and list each cut in the pull request, with the place where its meaning "
            "still is. Raise ALWAYS_LOADED_LIMIT only when making room is not enough and the new text is worth more "
            "than the room it takes. A raise waits for a maintainer's yes, so ask for it in the pull request with the "
            "old limit, the new limit and what the new text adds.")


def test_the_text_hub_loads_into_every_chat_stays_under_its_limit(home):
    with given("a hub with every switch on"):
        switched_on = turn_everything_on(home)
        flags = home.show("--all")["flags"]
        assert switched_on and all(flags[flag_id]["runs"] for flag_id in switched_on)
    with when("a chat starts"):
        text = always_loaded(home)
    with then("the text holds hub's agents and both kinds of skills, and no path of this machine"):
        for parts in ((home.root, ".claude", "agents", "hub-scout.md"),
                      (home.root, ".claude", "skills", "hub-pr", "SKILL.md"),
                      (home.plugin, "skills", "switch", "SKILL.md")):
            assert name_and_description(os.path.join(*parts)) in text
        assert home.root not in text
    with then("it is within the limit"):
        message = over_the_limit(len(text))
        assert not message, message
    rule = "Water the tomatoes before noon.".ljust(ALWAYS_LOADED_LIMIT - len(text) + 1, "x")
    with when("a new part adds a rule that is one character longer than the room left"):
        add_part(home, "garden_rules",
                 {"family": "rules", "kind": "rule", "default": "on", "does": "Rules for the garden.",
                  "children": [{"id": "water_early", "kind": "instruction", "cost": "start text", "default": "on",
                                "text": "text/water_early.md", "does": "Says when to water."}]},
                 {"text/water_early.md": rule})
        home.step("apply")
        with_rule = always_loaded(home)
    with then("the message gives the new total and the limit, and names the skill, the cut and the raise"):
        assert rule in with_rule
        message = over_the_limit(len(with_rule))
        assert f"hub loads {len(with_rule):,} characters" in message and f"limit of {ALWAYS_LOADED_LIMIT:,}" in message
        assert "into a skill" in message and "list each cut" in message and "Raise ALWAYS_LOADED_LIMIT" in message
    with then("the message says a raise waits for a maintainer's yes, asked with the old limit, the new one and why"):
        assert "a maintainer's yes" in message
        assert "the old limit, the new limit and what the new text adds" in message
    with when("the rule moves into the body of a new skill"):
        shutil.rmtree(os.path.join(home.plugin, "parts", "garden_rules"))
        add_part(home, "water_plan", {"family": "learning", "kind": "skill", "default": "on",
                                      "does": "The water plan of the garden."},
                 {"skill/SKILL.md": "---\nname: hub-water_plan\ndescription: When to water each bed.\n---\n\n"
                                    + rule + "\n" + "Check the soil first. " * 100 + "\n"})
        home.step("apply")
        with_skill = always_loaded(home)
    with then("only the name and description of the skill are added to the count"):
        assert len(with_skill) == len(text) + len("hub-water_plan: When to water each bed.")

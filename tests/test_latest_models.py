"""hub runs the newest Claude models unless the user pinned one.

Claude Code agents name a model alias (opus, sonnet, haiku), which Claude
Code moves to the newest release by itself. The scenarios run the real step
in a temporary HOME and read the agent files it links into ~/.claude.
"""
import glob
import json
import os
import re

from conftest import PLUGIN
from steps import and_, given, then, when
from test_start_text_and_links import agent_link, front_matter

ALIASES = {"haiku", "sonnet", "opus"}
FIXED_ID = re.compile(r"claude-(?:opus|sonnet|haiku|fable)-\d")


def shipped_manifests():
    for path in sorted(glob.glob(os.path.join(PLUGIN, "parts", "*", "part.json"))):
        with open(path) as handle:
            yield path, json.load(handle)


def nodes(node):
    yield node
    for child in node.get("children", []):
        yield from nodes(child)


def test_shipped_agents_name_aliases_and_no_part_ships_a_fixed_model_id(home):
    with given("every part hub ships"):
        manifests = list(shipped_manifests())
        agent_files = sorted(glob.glob(os.path.join(PLUGIN, "parts", "*", "agent.md")))
        assert manifests and agent_files
    with then("each agent file and each model option names an alias, never a fixed model id"):
        for path in agent_files:
            assert front_matter(path)["model"] in ALIASES, path
        for path, part in manifests:
            for node in nodes(part):
                if node.get("id") == "model" and node.get("kind") == "option":
                    assert node["default"] in ALIASES and set(node["values"]) <= ALIASES, path
    with and_("no part names a fixed model id anywhere"):
        for path, part in manifests:
            assert not FIXED_ID.search(json.dumps(part)), path
    with when("the user turns builder on and hub installs"):
        home.switch_on("builder")
        home.install()
    with then("the agents hub links name the alias"):
        assert front_matter(agent_link(home, "builder"))["model"] == "opus"
        assert front_matter(agent_link(home, "scout"))["model"] == "haiku"


def set_model_default(home, part, alias):
    """What a hub release that moves an agent to another model changes: that agent's model default."""
    def change(manifest):
        next(node for node in nodes(manifest) if node.get("id") == "model")["default"] = alias
    home.edit_manifest(part, change)


TOOL_CALL = {"AI_AGENT": "claude-code_2-1-319_agent", "CLAUDECODE": "1"}


def as_claude(home):
    """The next step runs come from a command Claude runs in a tool call."""
    home.env = dict(home.env, **TOOL_CALL)


def as_user(home):
    """The next step runs come from the user's own terminal."""
    home.env = {name: value for name, value in home.env.items() if name not in TOOL_CALL}


def test_a_model_the_user_pinned_survives_updates_and_the_rest_follows_the_new_release(home):
    with given("hub installed with builder on, and the user moved scout to sonnet"):
        home.switch_on("builder")
        home.install()
        home.step("set", "scout.model", "sonnet")
    with when("a hub release moves builder to sonnet and scout to opus, and applies"):
        set_model_default(home, "builder", "sonnet")
        set_model_default(home, "scout", "opus")
        home.step("apply")
    with then("builder follows the release, and scout keeps the user's sonnet"):
        assert front_matter(agent_link(home, "builder"))["model"] == "sonnet"
        assert front_matter(agent_link(home, "scout"))["model"] == "sonnet"
        assert "builder.model" not in home.settings()["flags"]
    with and_("the tuner can not set scout back"):
        home.set_by("tuner", "scout.model", "opus", check=False)
        assert home.settings()["flags"]["scout.model"] == {"by": "user", "value": "sonnet"}
        home.step("apply")
        assert front_matter(agent_link(home, "scout"))["model"] == "sonnet"


def test_a_version_pinned_for_the_user_stays_when_it_is_todays_default(home):
    with given("hub installed with builder on"):
        home.switch_on("builder")
        home.install()
    with when("the user asks Claude to keep scout on haiku, which is its default, and Claude runs the step"):
        as_claude(home)
        home.step("set", "scout.model", "haiku")
    with then("the choice is in the settings file, though it equals the default"):
        assert home.settings()["flags"]["scout.model"] == {"by": "model", "value": "haiku"}
    with when("a release moves scout to sonnet"):
        as_user(home)
        set_model_default(home, "scout", "sonnet")
        home.step("apply")
    with then("scout keeps haiku"):
        assert front_matter(agent_link(home, "scout"))["model"] == "haiku"
    with when("Claude moves builder to sonnet, which is not its default"):
        as_claude(home)
        home.step("set", "builder.model", "sonnet")
    with then("builder runs sonnet"):
        assert home.settings()["flags"]["builder.model"] == {"by": "model", "value": "sonnet"}
        assert front_matter(agent_link(home, "builder"))["model"] == "sonnet"
    with when("the user clears the pins from the settings file and the next release moves builder to haiku"):
        as_user(home)
        data = home.settings()
        for flag in ("scout.model", "builder.model"):
            data["flags"].pop(flag)
        home.write_json(home.user_file, data)
        set_model_default(home, "builder", "haiku")
        home.step("apply")
    with then("every agent follows the newest release again"):
        assert front_matter(agent_link(home, "builder"))["model"] == "haiku"
        assert front_matter(agent_link(home, "scout"))["model"] == "sonnet"


def test_setup_and_the_tuner_still_leave_a_default_out_of_the_file(home):
    with given("hub is installed"):
        home.install()
    with when("setup and the tuner write scout's default model, and Claude writes another flag's default"):
        home.set_by("setup", "scout.model", "haiku")
        home.set_by("tuner", "builder.model", "opus")
        as_claude(home)
        home.step("on", "demo_gate.unreadable")
    with then("nothing is stored, so each follows the next release"):
        flags = home.settings().get("flags", {})
        assert not {"scout.model", "builder.model", "demo_gate.unreadable"} & set(flags)

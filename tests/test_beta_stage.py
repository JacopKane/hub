"""A beta part is untested: it defaults off, is never offered, and every door names its group.

No shipped part is beta now, so each scenario adds the made-up part demo_beta to the plugin copy,
as an update that brings a new beta part would.
"""
import json
import os

from steps import and_, given, then, when

BETA_NOTE = "demo_beta is in beta and untested. Type /hub off demo_beta to turn it off."
# How Claude Code marks a command the model runs in a tool call.
TOOL_CALL = {"AI_AGENT": "claude-code_2-1-319_agent", "CLAUDECODE": "1"}
DEMO_BETA = {"id": "demo_beta", "family": "tools", "kind": "extra", "stage": "beta", "default": "off",
             "runs_in": ["claude_code"], "does": "A made-up beta part for the tests.",
             "children": [{"id": "trial", "default": "on", "does": "A made-up child of the beta part."}]}


# helpers

def add_part(home, data):
    home.write_json(os.path.join(home.plugin, "parts", data["id"], "part.json"), data)


def install_with_demo_beta(home):
    """hub is installed, then an update adds demo_beta and reviewer is new to it too."""
    home.install()
    seen = home.state_file("seen.json")
    seen["parts"] = [part for part in seen["parts"] if part != "reviewer"]
    home.write_json(os.path.join(home.state, "seen.json"), seen)
    add_part(home, DEMO_BETA)
    home.step("apply")


def beta_state(home):
    record = home.show("--all")["flags"]["demo_beta"]
    return record["value"], record["runs"], record["by"]


# scenarios

def test_a_beta_part_stays_off_is_never_offered_and_every_door_names_its_group(home):
    with given("hub is installed, then an update brings the beta part demo_beta and the part reviewer"):
        install_with_demo_beta(home)
    with then("demo_beta is off by its default"):
        assert beta_state(home) == ("off", False, "default")
    with and_("reviewer is offered and demo_beta is not"):
        offered = [offer["id"] for offer in home.state_file("offers.json")["offers"]]
        assert "reviewer" in offered and "demo_beta" not in offered
    with when("hub screen --json runs"):
        model = json.loads(home.step("screen", "--json").stdout)
    with then("the beta group comes last, with its label, and holds demo_beta only"):
        beta = model["families"][-1]
        assert {key: beta[key] for key in ("family", "label", "parts_on", "parts_total")} == {
            "family": "beta", "label": "Beta, untested", "parts_on": 0, "parts_total": 1}
        assert [row["id"] for row in beta["parts"]] == ["demo_beta"]
        assert beta["parts"][0]["stage"] == "beta"
    with and_("no other family holds demo_beta, and every other row has no stage"):
        others = [row for family in model["families"][:-1] for row in family["parts"]]
        assert others and "demo_beta" not in [row["id"] for row in others]
        assert all(row["stage"] is None for row in others)
    with when("hub show --all runs"):
        shown = home.step("show", "--all").stdout
    with then("the text has the group's line and marks the part's row, not its child's"):
        assert "\nbeta, untested, 0 of 1 on\n" in shown
        row = [line for line in shown.splitlines() if line.strip().startswith("demo_beta ")]
        assert len(row) == 1 and row[0].endswith(", beta, untested")
        child = [line for line in shown.splitlines() if line.strip().startswith("trial ")]
        assert len(child) == 1 and "beta" not in child[0]
    with when("the doctor runs, as text and as JSON"):
        text = home.step("doctor").stdout
        found = json.loads(home.step("doctor", "--json").stdout)
    with then("both name the beta part and say it is off"):
        assert "Beta, untested: demo_beta is off.\n" in text
        assert found["beta"] == [{"part": "demo_beta", "runs": False}]


def test_setup_leaves_a_beta_part_off_and_every_step_that_turns_one_on_notes_the_beta(home):
    with given("hub is installed, then an update brings the beta part demo_beta"):
        install_with_demo_beta(home)
    with when("the setup agent's answer offers to turn the beta part on"):
        answer = os.path.join(home.root, "beta_answer.json")
        home.write_json(answer, {"profile": {}, "instructions_off": [], "offers": [], "questions": [
            {"id": "demo", "text": "Should hub try the demo part?",
             "options": [{"label": "yes", "does": "Turns on the demo beta.", "flags": {"demo_beta": "on"}}]}]})
        dialog = json.loads(home.step("setup", "--answer", answer).stdout)
    with then("setup drops that option, so the question has nothing left and only hub's own question is asked"):
        assert [question["topic"] for question in dialog["questions"]] == ["remote_control"]
        assert beta_state(home) == ("off", False, "default")
    with when("the model runs the command the user would type, from a tool call, and then turns it off again"):
        home.env.update(TOOL_CALL)
        by_the_model = home.step("set", "demo_beta", "on")
        running = beta_state(home)
        home.step("off", "demo_beta")
    with then("the part ran, set by the model, with the beta note first, and is off again"):
        assert by_the_model.stdout.splitlines()[0] == BETA_NOTE
        assert running == ("on", True, "model")
        assert beta_state(home)[:2] == ("off", False)
    with when("the user types /hub on demo_beta, which runs hub on demo_beta"):
        for name in TOOL_CALL:
            home.env.pop(name)
        done = home.step("on", "demo_beta")
    with then("the step prints the one-line note first, then the row, and the part runs"):
        lines = done.stdout.splitlines()
        assert lines[0] == BETA_NOTE and len(lines) == 3 and lines[1].strip().startswith("demo_beta ")
        assert lines[2] == 'Say "undo that" to take it back.'
        assert beta_state(home) == ("on", True, "user")
    with and_("the doctor and the screen say it is on"):
        assert "Beta, untested: demo_beta is on.\n" in home.step("doctor").stdout
        assert json.loads(home.step("screen", "--json").stdout)["families"][-1]["parts_on"] == 1
    with when("the model turns it off from a tool call, though the user set it by hand"):
        home.env.update(TOOL_CALL)
        off = home.step("set", "demo_beta", "off")
    with then("the part is off again, and the model's value is dropped, since it is the default"):
        assert beta_state(home) == ("off", False, "default")
    with when("the user turns it on again with --json"):
        for name in TOOL_CALL:
            home.env.pop(name)
        again = json.loads(home.step("on", "demo_beta", "--json").stdout)
    with then("turning off has no note, and the JSON notes hold the same line"):
        assert BETA_NOTE not in off.stdout
        assert again["notes"] == [BETA_NOTE]
    with when("the user turns on a part that is not beta"):
        other = home.step("on", "reviewer")
    with then("there is no beta note"):
        assert "beta" not in other.stdout


def test_a_beta_flag_that_could_default_on_be_offered_or_sit_outside_a_beta_part_fails_the_tree_check(home):
    with given("hub is installed, then six made-up parts are added"):
        home.install()
        extra = {"family": "tools", "kind": "extra", "runs_in": ["claude_code"], "does": "x"}
        add_part(home, dict(extra, id="beta_on", stage="beta", default="on"))
        add_part(home, dict(extra, id="beta_maybe", stage="beta", default="on if profile.chats_running >= 2 else off"))
        add_part(home, dict(extra, id="beta_child", stage="beta", default="off", children=[
            {"id": "trial", "stage": "beta", "does": "x"},
            {"id": "fine", "stage": "beta", "default": "off", "does": "x"}]))
        add_part(home, dict(extra, id="beta_offer", stage="beta", default="off", offer_when="true"))
        add_part(home, dict(extra, id="mixed", default="on", children=[
            {"id": "trial", "stage": "beta", "default": "off", "does": "x"}]))
        add_part(home, dict(extra, id="odd_stage", stage="alpha"))
    with when("the tree loads"):
        check = home.step("apply", check=False)
    with then("each bad one fails with its id and the reason"):
        assert check.returncode == 1
        lines = check.stderr.splitlines()

        def named(flag_id, words):
            return [line for line in lines if f"{flag_id}:" in line and words in line]

        assert named("beta_on", "a beta flag must default off")
        assert named("beta_maybe", "a beta flag must default off")
        assert named("beta_child.trial", "a beta flag must default off")
        assert named("beta_offer", "a beta part is never offered")
        assert named("mixed.trial", "a beta flag needs a beta part")
        assert named("odd_stage", "stage must be one of ['beta']")
    with and_("a beta child that defaults off passes"):
        assert not [line for line in lines if "beta_child.fine" in line]

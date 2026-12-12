"""A switch step that the model runs in a tool call changes hub's settings like the user's own step.

There is no protected flag and no user door any more. A gate, a privacy check, a value the user set
by hand, a beta part and the user's choices about offers and profile facts all change from a tool call.
Who made the change is still recorded: a change from a tool call is set by the model and is never a pin.
Setup and the tuner still leave a protected flag and a value the user set by hand alone.

Claude Code starts a tool's command with AI_AGENT ending in "_agent".
"""
import json
import os

from steps import and_, given, then, when

TOOL_CALL = {"AI_AGENT": "claude-code_2-1-319_agent", "CLAUDECODE": "1"}
GATE = "demo_gate"
SECRETS = "demo_gate.secrets"
DASHES = "demo_gate.dashes"
DEMO_BETA = {"id": "demo_beta", "family": "tools", "kind": "extra", "stage": "beta", "default": "off",
             "runs_in": ["claude_code"], "does": "A made-up beta part for the tests."}
DEMO_OFFER = {"id": "demo_extra", "family": "tools", "kind": "extra", "default": "off",
              "runs_in": ["claude_code"], "does": "A part that arrives in an update"}


def as_model(home):
    home.env = dict(home.env, **TOOL_CALL)


def as_user(home):
    home.env = {name: value for name, value in home.env.items() if name not in TOOL_CALL}


def flag(home, flag_id):
    return home.show("--all")["flags"][flag_id]


def add_part(home, data):
    home.write_json(os.path.join(home.plugin, "parts", data["id"], "part.json"), data)


def test_a_tool_call_turns_off_a_gate_and_a_privacy_check_and_makes_the_users_choices_with_undo_lines(home):
    with given("hub is installed with the gate at warn and its secrets check on, and an update brought a beta "
               "part and an offer"):
        home.install()
        add_part(home, DEMO_BETA)
        add_part(home, DEMO_OFFER)
        home.step("apply")
        assert flag(home, GATE)["value"] == "warn" and flag(home, SECRETS)["runs"]
        assert [offer["id"] for offer in home.state_file("offers.json")["offers"]] == ["demo_extra"]
    with when("the model switches the gate off from a tool call"):
        as_model(home)
        gate_off = home.step("off", GATE, check=False)
    with then("the change applies, prints its undo line, and is recorded as the model's, not a pin"):
        assert gate_off.returncode == 0, gate_off.stderr
        assert 'Say "undo that" to take it back.' in gate_off.stdout
        assert flag(home, GATE)["value"] == "off" and not flag(home, GATE)["runs"]
        assert home.history()[-1]["by"] == "model"
        assert home.settings()["flags"][GATE] == {"by": "model", "value": "off"}
    with when("the model takes it back with undo, and then turns the secrets check off"):
        undone = home.step("undo", check=False)
        secrets_off = home.step("off", SECRETS, check=False)
    with then("the gate warns again and the secrets check is off, each with its undo line"):
        assert undone.returncode == 0, undone.stderr
        assert flag(home, GATE)["value"] == "warn"
        assert secrets_off.returncode == 0, secrets_off.stderr
        assert 'Say "undo that" to take it back.' in secrets_off.stdout
        assert not flag(home, SECRETS)["runs"]
    with when("the model says no to the offer and takes that back with undo"):
        declined = home.step("no", "demo_extra", check=False)
        declined_offers = home.state_file("offers.json")
        undone_no = home.step("undo", check=False)
    with then("the offer went, and is back"):
        assert declined.returncode == 0 and undone_no.returncode == 0, (declined.stderr, undone_no.stderr)
        assert declined_offers == {"offers": []}
        assert [offer["id"] for offer in home.state_file("offers.json")["offers"]] == ["demo_extra"]
    with when("the model turns the beta part on, pins the gate and sets a profile fact"):
        beta = home.step("on", "demo_beta", check=False)
        pinned = home.step("pin", GATE, check=False)
        fact = home.step("profile", "set", "machines.laptop.use", "home", check=False)
    with then("each one applies, and the pin from a tool call is not a pin, so the gate keeps no stored value"):
        assert [beta.returncode, pinned.returncode, fact.returncode] == [0, 0, 0], (
            beta.stderr, pinned.stderr, fact.stderr)
        assert flag(home, "demo_beta")["runs"]
        assert GATE not in home.settings()["flags"] and flag(home, GATE)["value"] == "warn"
        assert json.loads(home.step("profile").stdout)["machines"]["laptop"]["use"] == "home"


def test_a_value_the_user_set_by_hand_changes_from_a_tool_call_and_setup_and_the_tuner_still_leave_it(home):
    with given("the user set the dash check on and the gate to block by hand, in the user file"):
        home.install()
        as_user(home)
        home.step("on", DASHES)
        home.step("set", GATE, "block")
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "on"}
    with when("setup and the tuner try to change those values"):
        home.set_by("setup", DASHES, "off")
        home.set_by("tuner", GATE, "warn")
    with then("both stay as the user set them"):
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "on"}
        assert flag(home, GATE)["value"] == "block"
    with when("the model turns the dash check off in the user file, and the gate off in the repo's local file"):
        as_model(home)
        dashes = home.step("off", DASHES, check=False)
        gate = home.step("off", GATE, "--scope", "local", check=False)
    with then("both apply, and the model's off takes the place of the user's dash value, though it is the default"):
        assert dashes.returncode == 0, dashes.stderr
        assert gate.returncode == 0, gate.stderr
        assert home.settings()["flags"][DASHES] == {"by": "model", "value": "off"}
        assert not flag(home, DASHES)["runs"]
        assert flag(home, GATE)["value"] == "off" and flag(home, GATE)["scope"] == "local"
    with and_("setup still can not lower the gate's secrets check"):
        home.set_by("setup", SECRETS, "off")
        assert SECRETS not in home.settings()["flags"] and flag(home, SECRETS)["value"] == "on"


def test_an_install_from_before_loads_clean_and_its_doors_folder_goes(home):
    with given("an older hub left a doors folder with a ticket file, and history lines with the mod's door"):
        home.install()
        as_user(home)
        home.step("set", GATE, "block")
        doors = os.path.join(home.state, "doors")
        os.makedirs(doors, exist_ok=True)
        with open(os.path.join(doors, "0" * 64), "w") as handle:
            handle.write("{}")
        with open(os.path.join(home.state, "history.jsonl"), "a") as handle:
            handle.write('{"id": "h-old", "time": "2026-11-01T00:00:00Z", "flag": "demo_gate.dashes", '
                         '"scope": "user", "old": "off", "new": "on", "by": "user", "door": "mod", "reason": ""}\n')
    with when("the screen is read and the model changes a flag"):
        model = home.show("--all")
        as_model(home)
        changed = home.step("set", GATE, "warn", check=False)
    with then("the screen loads, the change applies and nothing is reported as unknown"):
        assert model["flags"][GATE]["value"] == "block"
        assert changed.returncode == 0, changed.stderr
        assert "unknown" not in changed.stderr.lower()
        assert flag(home, GATE)["value"] == "warn"
    with and_("the doors folder is gone, and the screen model names no doors folder"):
        assert not os.path.exists(doors)
        assert "doors" not in json.loads(home.step("screen", "--json", "--band").stdout)

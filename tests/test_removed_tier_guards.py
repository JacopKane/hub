"""The tier guard and the hand-back cap are gone, and nothing they fed is lost.

Each chat is the hook input it would send, fed to the real dispatcher in a
temporary HOME.
"""
import json
import os

import pytest

from chats import Chats
from steps import and_, given, then, when

# The flags as an older hub wrote them: the guard on with one more allowed name, the cap switched on by the
# model with a 300-word cap.
OLD_FLAGS = {"tier_rule": {"by": "user", "value": "on"},
             "tier_rule.guard": {"by": "user", "value": "on"},
             "tier_rule.guard.allowed": {"by": "user", "value": ["Explore"]},
             "handback_cap": {"by": "model", "value": "on"},
             "handback_cap.words": {"by": "user", "value": 300},
             "handback_cap.refuse_over": {"by": "user", "value": "on"},
             "handback_cap.refuse_over.margin": {"by": "user", "value": 10},
             "handback_cap.refuse_over.tries": {"by": "user", "value": 2}}
GONE = ("tier_rule.guard", "handback_cap")


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def gone(names):
    return [name for name in names if name.startswith(GONE)]


def test_an_install_that_ran_the_two_guards_loads_clean_and_neither_stops_a_call(home, chats):
    with given("a settings file that still sets the tier guard and the hand-back cap"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {}).update(OLD_FLAGS)
        home.write_json(home.user_file, data)
    with and_("the hand-back counts and lock file an older cap left in the state folder"):
        counts = os.path.join(home.state, "handback_cap")
        os.makedirs(counts, exist_ok=True)
        home.write_json(os.path.join(counts, "a0000000000000001.json"), {"refused": 2})
        with open(os.path.join(counts, "a0000000000000001.json.lock"), "w"):
            pass
    with when("hub applies"):
        applied = home.step("apply", check=False)
    with then("apply works, logs no error, and the old counts are gone"):
        assert applied.returncode == 0, applied.stderr
        assert home.errors() == ""
        assert not os.path.exists(counts)
    with and_("the full flag list, the screen and the doctor name neither"):
        assert gone(home.show("--all")["flags"]) == []
        model = json.loads(home.step("screen", "--json", "--all").stdout)
        doctor = home.step("doctor", check=False)
        assert not [name for name in GONE if name in json.dumps(model) + doctor.stdout + doctor.stderr]
    with when("the main chat starts a general-purpose agent with no model"):
        agent = chats.tool("WEB", "Agent", {"description": "Check the docs", "subagent_type": "general-purpose",
                                            "prompt": "Read the docs and report."})
    with then("it runs with no refusal"):
        assert agent.ran, agent.reason
    with when("an agent hands back 600 words, three times"):
        backs = [chats.tool("WEB", "SubagentHandback", {"message": " ".join(["word"] * 600)},
                            agent_id="a0000000000000001", agent_type="worker") for _ in range(3)]
    with then("each one goes through with no refusal and no warning"):
        assert [(back.ran, back.context) for back in backs] == [(True, "")] * 3
    with and_("no signal names a removed guard"):
        assert gone(line["flag"] for line in home.signals()) == []
    with when("the user changes another value, so hub writes the settings file"):
        home.step("set", "tuner.tune.every_hours", "48")
    with then("the file no longer holds the removed flags, and keeps the user's other values"):
        flags = home.settings()["flags"]
        assert gone(flags) == []
        assert flags["tier_rule"]["value"] == "on"
        assert flags["tuner.tune.every_hours"]["value"] == 48


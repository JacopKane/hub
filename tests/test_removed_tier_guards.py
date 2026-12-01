"""The tier guard, the hand-back cap and the live notes brief check are gone, and nothing they fed is lost.

Each chat is the hook input it would send, fed to the real dispatcher in a
temporary HOME.
"""
import json
import os

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

# The flags as an older hub wrote them: the guard on with one more allowed name, the cap switched on by the
# model with a 300-word cap, and the brief check with both of its children.
OLD_FLAGS = {"tier_rule": {"by": "user", "value": "on"},
             "tier_rule.guard": {"by": "user", "value": "on"},
             "tier_rule.guard.allowed": {"by": "user", "value": ["Explore"]},
             "handback_cap": {"by": "model", "value": "on"},
             "handback_cap.words": {"by": "user", "value": 300},
             "handback_cap.refuse_over": {"by": "user", "value": "on"},
             "handback_cap.refuse_over.margin": {"by": "user", "value": 10},
             "handback_cap.refuse_over.tries": {"by": "user", "value": 2},
             "live_notes": {"by": "user", "value": "on"},
             "live_notes.brief_names_file": {"by": "user", "value": "on"},
             "live_notes.brief_names_file.create_file": {"by": "user", "value": "on"},
             "live_notes.brief_names_file.size_warning": {"by": "user", "value": "on"}}
GONE = ("tier_rule.guard", "handback_cap", "live_notes.brief_names_file")


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def notes_path(home, name):
    return os.path.join(home.root, ".claude", "projects", "demo", SESSIONS[name], "live_notes.md")


def part_text(home, name, **values):
    with open(os.path.join(home.plugin, "parts", "live_notes", "text", name)) as handle:
        return handle.read().strip().format(**values)


def gone(names):
    return [name for name in names if name.startswith(GONE)]


def test_an_install_that_ran_the_three_guards_loads_clean_and_none_of_them_stops_a_call(home, chats):
    with given("a settings file that still sets the tier guard, the hand-back cap and the brief check"):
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
    with and_("the full flag list, the screen and the doctor name none of the three"):
        assert gone(home.show("--all")["flags"]) == []
        model = json.loads(home.step("screen", "--json", "--all").stdout)
        doctor = home.step("doctor", check=False)
        assert not [name for name in GONE if name in json.dumps(model) + doctor.stdout + doctor.stderr]
    with when("the main chat starts a general-purpose agent with no model and a brief without the notes path"):
        agent = chats.tool("WEB", "Agent", {"description": "Check the docs", "subagent_type": "general-purpose",
                                            "prompt": "Read the docs and report."})
    with then("it runs with no refusal, and the notes file is still made with its header"):
        assert agent.ran, agent.reason
        with open(notes_path(home, "WEB")) as handle:
            assert handle.read() == part_text(home, "header.md") + "\n\n"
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
        assert flags["tier_rule"]["value"] == "on" and flags["live_notes"]["value"] == "on"
        assert flags["tuner.tune.every_hours"]["value"] == 48


def test_the_notes_file_and_its_size_warning_still_come_with_their_own_switches(home, chats):
    notes = notes_path(home, "WEB")
    with given("live_notes is on, and the chat's notes file does not exist yet"):
        home.install()
        home.step("on", "live_notes")
    with then("the two children that ran inside the brief check now sit under live_notes itself"):
        flags = home.show("--all")["flags"]
        assert flags["live_notes.create_file"]["runs"] and flags["live_notes.size_warning"]["runs"]
    with when("the chat starts an agent whose brief does not name the file"):
        first = chats.tool("WEB", "Agent", {"description": "[sonnet] Check the docs", "subagent_type": "researcher",
                                            "prompt": "Read the docs and report."})
    with then("it runs, and the notes file is made with its header"):
        assert first.ran, first.reason
        with open(notes) as handle:
            assert handle.read() == part_text(home, "header.md") + "\n\n"
    with when("the notes file grows past 30 KB and the next agent starts"):
        with open(notes, "a") as handle:
            handle.write("- a fact\n" * 3500)
        grown = chats.tool("WEB", "Agent", {"description": "[sonnet] Report", "subagent_type": "researcher",
                                            "prompt": "Report."})
    with then("it runs with one size warning"):
        assert grown.ran and part_text(home, "size_warning.md", kb=30) in grown.context
    with when("the user turns the size warning off and the file grows past the next 20 KB step"):
        home.step("off", "live_notes.size_warning")
        with open(notes, "a") as handle:
            handle.write("- a fact\n" * 2300)
        quiet = chats.tool("WEB", "Agent", {"description": "[sonnet] Report", "subagent_type": "researcher",
                                            "prompt": "Report."})
    with then("no warning comes"):
        assert quiet.ran and "KB" not in quiet.context
    with when("the user turns making the file off, and another chat starts an agent"):
        home.step("off", "live_notes.create_file")
        chats.tool("DOCS", "Agent", {"description": "[sonnet] Report", "subagent_type": "researcher",
                                     "prompt": "Report."})
    with then("that chat's notes file is not made"):
        assert not os.path.exists(notes_path(home, "DOCS"))
    with when("a brief orders background work and never says to stay"):
        stay = chats.tool("WEB", "Agent", {"description": "[sonnet] Run tests", "subagent_type": "worker",
                                           "prompt": "Run the tests in the background and report."})
    with then("the stay line is still added"):
        updated = stay.output.get("hookSpecificOutput", {}).get("updatedInput", {})
        assert part_text(home, "stay_line.md") in updated.get("prompt", "")

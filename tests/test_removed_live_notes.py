"""hub no longer ships the live notes part.

Chats and agents keep their notes in the project ledger now, with ledger
append. The part that made a separate notes file for each chat and pointed
agents at it is gone. An install that still turns it on, sets its children,
has it in its change history or kept its state keeps working. The notes files
the part made stay where they are, because they are the user's.
"""
import json
import os
import re

import pytest

from chats import SESSIONS, Chats
from conftest import FIXTURES, PLUGIN, REPO
from steps import and_, given, then, when

PART = "live_notes"
NOTES_WORDS = ("live_notes", "live notes", "live-notes")
# The test index lists every scenario by name, and some of those names mention the removed part.
TEST_INDEX = os.path.join("docs", "tests-by-feature.md")
CHILDREN = {f"{PART}.path": "{transcript_folder}/{session}/live-notes.md", f"{PART}.archive.above_bytes": 30000,
            f"{PART}.stay_line.tell_sender": "off", f"{PART}.broadcast": "on",
            f"{PART}.brief_names_file": "on", f"{PART}.brief_names_file.create_file": "off"}


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def notes_folder(home, name):
    return os.path.join(home.root, ".claude", "projects", "demo", SESSIONS[name])


def older_install(home, value):
    """Settings, history, state and notes files as an install from before the removal left them."""
    home.install()
    data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
    data.setdefault("flags", {}).update({PART: {"by": "model", "value": value}, "pr_gif": {"by": "user", "value": "off"}})
    data["flags"].update({name: {"by": "model", "value": child} for name, child in CHILDREN.items()})
    home.write_json(home.user_file, data)
    lines = [{"id": "n1old0000001", "time": "2026-12-10T09:00:00Z", "flag": "pr_gif", "scope": "user",
              "old": "on", "new": "off", "by": "user", "door": "step", "reason": ""},
             {"id": "n1notes00001", "time": "2026-12-11T09:00:00Z", "flag": PART, "scope": "user",
              "old": "on" if value == "off" else "off", "new": value, "by": "model", "door": "step", "reason": ""}]
    with open(os.path.join(home.state, "history.jsonl"), "a") as handle:
        for line in lines:
            handle.write(json.dumps(line) + "\n")
    home.write_json(os.path.join(home.state, PART, "0123456789abcdef01234567.json"), {"path": "x", "warned": 30720})
    folder = notes_folder(home, "WEB")
    kept = {}
    for name, text in (("live-notes.md", "# Live notes for this chat\n\n- 2026-12-10 a rule\n"),
                       ("live-notes-archive.md", "# Live notes archive\n\n- 2026-11-01 old line\n"),
                       ("live-notes.md.archive-lock", ""),
                       ("live-notes.md.archive-pending", '{"archive_bytes": 0, "added": "", "moved": []}')):
        path = os.path.join(folder, name)
        os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        kept[path] = text
    return kept


def named_flags(model):
    found = []
    for family in model.get("families", []):
        for part in family["parts"]:
            found.append(part["id"])
            found.extend(child["id"] for child in part.get("children", []))
    return found


def brief(prompt):
    return {"description": "[sonnet] Run the suite", "subagent_type": "worker", "prompt": prompt}


@pytest.mark.parametrize("value", ["on", "off"])
def test_an_install_that_still_turns_on_live_notes_applies_shows_and_undoes_cleanly(home, chats, value):
    with given(f"settings from an older hub that turn {PART} {value} by the model and set six of its children, "
               "its size-warning state, the change that turned it as the newest history line, and the WEB "
               "chat's notes file, archive, lock and pending file in its transcript folder"):
        kept = older_install(home, value)
    with when("hub applies"):
        applied = home.step("apply", check=False)
    with then("apply works, logs no error, and drops the part's state but never the user's notes files"):
        assert applied.returncode == 0, applied.stderr
        assert home.errors() == ""
        assert not os.path.exists(os.path.join(home.state, PART))
        for path, text in kept.items():
            with open(path, encoding="utf-8") as handle:
                assert handle.read() == text, path
    with when("the user asks hub to show the parts, the full model, the history and the doctor's checks"):
        shown = home.step("show", check=False)
        model = json.loads(home.step("screen", "--json", "--all").stdout)
        band = json.loads(home.step("screen", "--json").stdout)
        listed = home.step("history", check=False)
        doctor = home.step("doctor", check=False)
    with then("none of them fails or lists the removed part, and the strip offers no undo for its change"):
        assert shown.returncode == 0 and listed.returncode == 0, shown.stderr + listed.stderr
        assert not re.search(rf"^\s*{PART}\b", shown.stdout, re.M), shown.stdout
        assert PART not in shown.stderr + doctor.stdout + doctor.stderr
        assert "n1notes00001" in listed.stdout
        assert not [name for name in named_flags(model) if name.split(".")[0] == PART]
        line = [entry for entry in band["strip"] if entry["id"] == "n1notes00001"]
        assert not line or line[0]["buttons"] == []
        assert "Traceback" not in doctor.stderr
    with when("WEB starts an agent with a brief that runs work in the background, and sends it a new rule"):
        prompt = "Run the suite with run_in_background, then fix what fails."
        started = chats.tool("WEB", "Agent", brief(prompt))
        sent = chats.send("WEB", "PostToolUse", "SendMessage",
                          {"to": "worker-1", "message": "From now on, never push to main.", "summary": "A rule"},
                          tool_response={"success": True, "message": "Message sent to worker-1"})
    with then("the brief runs as written, no notes file is made for DOCS, and neither call names live notes"):
        assert started.ran
        assert "updatedInput" not in started.output.get("hookSpecificOutput", {})
        assert "live notes" not in (started.context + sent.context).lower()
        assert "stay until it finishes" not in started.context
        assert not os.path.exists(notes_folder(home, "DOCS"))
    with when("the user turns the part on, off or sets its path"):
        switched = [home.step("on", PART, check=False), home.step("off", PART, check=False),
                    home.step("set", f"{PART}.path", "~/notes/{session}.md", check=False)]
    with then("each one says hub has no such flag, with no traceback, and the settings do not get it back"):
        for result in switched:
            assert result.returncode != 0
            assert "Traceback" not in result.stderr
            assert PART in result.stdout + result.stderr
    with when("the user says undo, which picks the change to the removed part, and then undoes it by its id"):
        plain = home.step("undo", check=False)
        by_id = home.step("undo", "n1notes00001", check=False)
    with then("both say the part is gone from hub, and nothing comes back"):
        for result in (plain, by_id):
            assert result.returncode != 0
            assert "Traceback" not in result.stderr
            assert f"{PART}, which hub no longer has" in result.stdout + result.stderr, result.stdout + result.stderr
        assert not [line for line in home.history() if line.get("undoes") == "n1notes00001"]
    with when("the user undoes the older change by its id, so hub writes the settings file"):
        home.step("undo", "n1old0000001")
    with then("the file no longer names the removed part or a child of it, and keeps the user's own values"):
        flags = home.settings()["flags"]
        assert not [name for name in flags if name.split(".")[0] == PART]
        assert flags["pr_gif"]["value"] == "on"
    with and_("the notes files are still there, unchanged"):
        for path, text in kept.items():
            with open(path, encoding="utf-8") as handle:
                assert handle.read() == text, path
    with when("setup runs again on this install"):
        answers = os.path.join(FIXTURES, "agent_answers")
        setup = home.step("setup", "--answer", os.path.join(answers, "nothing.json"), check=False)
        reply = home.step("setup", "--reply", "{}", check=False)
    with then("setup works and never offers or names the removed part"):
        assert setup.returncode == 0 and reply.returncode == 0, setup.stderr + reply.stderr
        assert PART not in setup.stdout + reply.stdout
        assert home.errors() == ""


def test_hub_ships_no_live_notes_part_text_or_default(home):
    with given("an install of the plugin as it ships"):
        home.install()
    with when("the full model is read, with the coordinator's bookkeeping paths"):
        model = json.loads(home.step("screen", "--json", "--all").stdout)
        manifests = [name for name in os.listdir(os.path.join(PLUGIN, "parts"))
                     if os.path.isfile(os.path.join(PLUGIN, "parts", name, "part.json"))]
    with then("there is no part or flag of that name, and the part count matches the parts that ship"):
        assert PART not in manifests
        assert not [name for name in named_flags(model) if name.split(".")[0] == PART]
        assert model["header"]["parts_total"] == len(manifests)
    with when("every text the plugin ships, the README and the pages it links to are read"):
        texts = {}
        for root, _dirs, names in os.walk(PLUGIN):
            for name in names:
                if name.endswith((".md", ".json", ".py", ".sh", ".ts", ".tsx")):
                    with open(os.path.join(root, name), encoding="utf-8") as handle:
                        texts[os.path.relpath(os.path.join(root, name), REPO)] = handle.read().lower()
        for page in ["README.md", *(os.path.join("docs", name) for name in os.listdir(os.path.join(REPO, "docs"))
                                    if name.endswith(".md") and os.path.join("docs", name) != TEST_INDEX)]:
            with open(os.path.join(REPO, page), encoding="utf-8") as handle:
                texts[page] = handle.read().lower()
    with then("none names live notes, the part or its file, outside the lists of removed parts and their state"):
        named = {path for path, text in texts.items() if any(word in text for word in NOTES_WORDS)}
        assert named == {os.path.join("plugins", "hub", "lib", "hub", name) for name in ("files.py", "apply.py")}, named

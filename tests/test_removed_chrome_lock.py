"""hub no longer ships the Chrome lock part.

Two chats can each drive their own Chrome tab at the same time, so the part
that let one chat at a time drive Chrome is gone, with its browser-lock
command. An install that still names the part in its settings, its change
history or its state folder keeps working, and loses what the part left.
"""
import json
import os
import re

import pytest

from conftest import FIXTURES, PLUGIN, REPO
from steps import and_, given, then, when

PART = "chrome_lock"
LOCK_WORDS = ("chrome_lock", "chrome lock", "browser-lock", "browser_lock")
# The test index lists every scenario by name, and some of those names mention the removed part.
TEST_INDEX = os.path.join("docs", "tests-by-feature.md")


def older_install(home, value):
    """Settings, history and a held lock as an install from before the removal left them."""
    home.install()
    data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
    data.setdefault("flags", {}).update({PART: {"by": "user", "value": value},
                                         f"{PART}.one_chat": {"by": "user", "value": "off"},
                                         f"{PART}.tool_prefix": {"by": "user", "value": "mcp__claude-in-chrome__"},
                                         "pr_gif": {"by": "user", "value": "off"}})
    home.write_json(home.user_file, data)
    lines = [{"id": "c1old0000001", "time": "2026-12-10T09:00:00Z", "flag": "pr_gif", "scope": "user",
              "old": "on", "new": "off", "by": "user", "door": "step", "reason": ""},
             {"id": "c1lock000001", "time": "2026-12-11T09:00:00Z", "flag": PART, "scope": "user",
              "old": "on" if value == "off" else "off", "new": value, "by": "user", "door": "step", "reason": ""}]
    with open(os.path.join(home.state, "history.jsonl"), "a") as handle:
        for line in lines:
            handle.write(json.dumps(line) + "\n")
    home.write_json(os.path.join(home.state, "locks", "chrome", "owner.json"),
                    {"session": "web-session", "job": "docs check", "start": "2026-12-11T09:00:00Z"})


def named_flags(model):
    found = []
    for family in model.get("families", []):
        for part in family["parts"]:
            found.append(part["id"])
            found.extend(child["id"] for child in part.get("children", []))
    return found


@pytest.mark.parametrize("value", ["on", "off"])
def test_an_install_that_still_names_the_chrome_lock_shows_applies_and_undoes_cleanly(home, value):
    with given(f"settings that turn {PART} {value} and set two of its children, a held lock, and the "
               f"change that turned it {value} as the newest line of the history"):
        older_install(home, value)
    with when("hub applies"):
        applied = home.step("apply", check=False)
    with then("apply works, logs no error, and the leftover lock is gone while the rest of the state stays"):
        assert applied.returncode == 0, applied.stderr
        assert home.errors() == ""
        assert not os.path.exists(os.path.join(home.state, "locks", "chrome"))
        assert os.path.exists(os.path.join(home.state, "history.jsonl"))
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
        assert "c1lock000001" in listed.stdout
        assert not [name for name in named_flags(model) if name.split(".")[0] == PART]
        line = [entry for entry in band["strip"] if entry["id"] == "c1lock000001"]
        assert not line or line[0]["buttons"] == []
        assert "Traceback" not in doctor.stderr
    with when("the user says undo, which picks the change to the removed part, and then undoes it by its id"):
        plain = home.step("undo", check=False)
        by_id = home.step("undo", "c1lock000001", check=False)
    with then("both say the part is gone from hub, and nothing comes back"):
        for result in (plain, by_id):
            assert result.returncode != 0
            assert "Traceback" not in result.stderr
            assert f"{PART}, which hub no longer has" in result.stdout + result.stderr, result.stdout + result.stderr
        assert not [line for line in home.history() if line.get("undoes") == "c1lock000001"]
    with when("the user undoes the older change by its id, so hub writes the settings file"):
        home.step("undo", "c1old0000001")
    with then("the file no longer names the removed part and keeps the user's own values"):
        flags = home.settings()["flags"]
        assert not [name for name in flags if name.split(".")[0] == PART]
        assert flags["pr_gif"]["value"] == "on"
    with when("setup runs again on this install"):
        answers = os.path.join(FIXTURES, "agent_answers")
        setup = home.step("setup", "--answer", os.path.join(answers, "nothing.json"), check=False)
        reply = home.step("setup", "--reply", "{}", check=False)
    with then("setup works and never offers or names the removed part"):
        assert setup.returncode == 0 and reply.returncode == 0, setup.stderr + reply.stderr
        assert PART not in setup.stdout + reply.stdout
        assert home.errors() == ""


def test_hub_ships_no_chrome_lock_part_command_or_text(home):
    with given("an install of the plugin as it ships"):
        home.install()
    with when("the step is asked for the browser-lock command, and the full model is read"):
        command = home.step("browser-lock", "status", check=False)
        model = json.loads(home.step("screen", "--json", "--all").stdout)
        manifests = [name for name in os.listdir(os.path.join(PLUGIN, "parts"))
                     if os.path.isfile(os.path.join(PLUGIN, "parts", name, "part.json"))]
    with then("there is no such command, and no part or flag of that name"):
        assert command.returncode != 0
        assert PART not in manifests
        assert not [name for name in named_flags(model) if name.split(".")[0] == PART]
    with and_("the model's part count matches the parts that ship"):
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
    with then("none names the Chrome lock, its part or its command, outside the list of removed parts"):
        named = {path: word for path, text in texts.items() for word in LOCK_WORDS if word in text}
        allowed = {os.path.join("plugins", "hub", "lib", "hub", name): "chrome_lock" for name in ("files.py", "apply.py")}
        assert named == allowed, named

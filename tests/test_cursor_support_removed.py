"""hub serves Claude Code only. It offers nothing for Cursor and writes nothing under ~/.cursor.

hub 0.20.7 and older could copy its agents and a plugin folder into ~/.cursor and write start text
slots for Cursor. The next apply after an update removes what that hub made and keeps the user's files.
"""
import hashlib
import json
import os

from steps import and_, given, then, when

OLD_AGENT = "---\nname: hub-builder\ndescription: An agent for work that needs judgement\nmodel: claude-4-opus\n---\n\nBuild it.\n"
OLD_HOOKS = '{"version": 1, "hooks": {}}\n'
CURSOR_FLAGS = ("cursor_link", "cursor_link.plugin", "cursor_link.text_slots", "cursor_link.agent_copies",
                "cursor_link.agent_copies.effort_map", "cursor_link.style_as_rule", "cursor_link.tuner_chat_line")


# helpers

def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def read(path):
    with open(path) as handle:
        return handle.read()


def cursor(home, *names):
    return os.path.join(home.root, ".cursor", *names)


def everything_under(folder):
    return sorted(os.path.relpath(os.path.join(root, name), folder)
                  for root, folders, names in os.walk(folder) for name in folders + names)


def leave_an_old_cursor_install(home):
    """Add the files, record entries, slots and flags that hub 0.20.7 left with the Cursor beta on.

    The user edited one of hub's agent copies and put files of their own in two of hub's folders.
    """
    write(cursor(home, "agents", "hub-builder.md"), OLD_AGENT)
    write(cursor(home, "agents", "hub-scout.md"), OLD_AGENT + "My own line.\n")
    write(cursor(home, "agents", "mine.md"), "My agent.\n")
    write(cursor(home, "plugins", "local", "hub", "hooks", "hooks.json"), OLD_HOOKS)
    write(cursor(home, "plugins", "local", "hub", "my-notes.md"), "my notes\n")
    write(os.path.join(home.state, "slots", "cursor", "1.md"), "Old start text for Cursor.\n")
    record = home.state_file("links.json")
    home.write_json(os.path.join(home.state, "links.json"), dict(record, links=record["links"] + [
        {"path": cursor(home, "agents", "hub-builder.md"), "part": "builder", "kind": "cursor_agent",
         "type": "file", "sha": sha(OLD_AGENT)},
        {"path": cursor(home, "agents", "hub-scout.md"), "part": "scout", "kind": "cursor_agent",
         "type": "file", "sha": sha(OLD_AGENT)},
        {"path": cursor(home, "plugins", "local", "hub"), "part": "cursor_link", "kind": "cursor_plugin",
         "type": "folder", "files": {os.path.join("hooks", "hooks.json"): sha(OLD_HOOKS)}}]))
    home.write_json(os.path.join(home.config, "profile.json"), {"tools": {"claude_code": True, "cursor": True}})
    settings = home.settings()
    home.write_json(home.user_file, dict(settings, flags=dict(
        settings["flags"], **{name: {"by": "user", "value": "on"} for name in CURSOR_FLAGS})))


# scenarios

def test_a_fresh_install_offers_and_writes_nothing_for_cursor(home):
    with given("a machine with a ~/.cursor folder of the user's own"):
        write(cursor(home, "agents", "mine.md"), "My agent.\n")
    with when("hub is installed and apply runs"):
        home.install()
        applied = home.step("apply").stdout
    with then("~/.cursor holds only the user's file, and hub's record names nothing there"):
        assert everything_under(cursor(home)) == ["agents", os.path.join("agents", "mine.md")]
        assert not [entry for entry in home.state_file("links.json")["links"]
                    if entry["path"].startswith(cursor(home) + os.sep)]
        assert not os.path.lexists(os.path.join(home.state, "slots", "cursor"))
        assert list(home.state_file("cost.json")) == ["claude_code"]
    with and_("no part, offer, screen row, doctor line or apply line names Cursor"):
        assert not [flag for flag in home.show("--all")["flags"] if "cursor" in flag]
        assert not [offer for offer in home.state_file("offers.json")["offers"] if "cursor" in offer["id"]]
        for text in (applied, home.step("screen", "--json").stdout, home.step("show", "--all").stdout,
                     home.step("doctor").stdout, home.step("doctor", "--json").stdout):
            assert "cursor" not in text.lower()
    with when("the user asks to turn on the Cursor link"):
        asked = home.step("on", "cursor_link", check=False)
    with then("hub has no such part"):
        assert asked.returncode != 0
        assert everything_under(cursor(home)) == ["agents", os.path.join("agents", "mine.md")]


def test_the_first_apply_after_an_update_removes_what_an_older_hub_wrote_for_cursor(home):
    with given("hub is installed with builder on, and hub 0.20.7 had left Cursor agent copies, a Cursor plugin "
               "folder, Cursor slots and the Cursor flags, and the user edited one copy and added files of their own"):
        home.switch_on("builder")
        home.install()
        leave_an_old_cursor_install(home)
    with when("apply runs, as after the update"):
        applied = home.step("apply").stdout
    with then("hub's unchanged Cursor files are gone, with the folders they leave empty"):
        assert not os.path.lexists(cursor(home, "agents", "hub-builder.md"))
        assert not os.path.lexists(cursor(home, "plugins", "local", "hub", "hooks"))
        assert not os.path.lexists(os.path.join(home.state, "slots", "cursor"))
    with and_("the copy the user edited, the user's agent and the user's notes stay as they were"):
        assert read(cursor(home, "agents", "hub-scout.md")) == OLD_AGENT + "My own line.\n"
        assert read(cursor(home, "agents", "mine.md")) == "My agent.\n"
        assert sorted(os.listdir(cursor(home, "plugins", "local", "hub"))) == ["my-notes.md"]
    with and_("apply names the copy and the folder it left, once each"):
        lines = applied.splitlines()
        assert lines.count(f"hub left {cursor(home, 'agents', 'hub-scout.md')} as it is, "
                           "because it changed since hub made it.") == 1
        assert lines.count(f"hub left {cursor(home, 'plugins', 'local', 'hub')} "
                           "with the files hub did not make in it.") == 1
    with and_("the record keeps no Cursor entry, so a later apply or uninstall never touches ~/.cursor"):
        record = home.state_file("links.json")["links"]
        assert not [entry for entry in record if entry["path"].startswith(cursor(home) + os.sep)]
        assert not [entry for entry in record if entry["kind"].startswith("cursor")]
        assert "cursor" not in home.step("apply").stdout.lower()
    with and_("hub's own Claude Code agents are made as before"):
        assert os.path.islink(os.path.join(home.root, ".claude", "agents", "hub-builder.md"))
    with when("the user changes a setting, so hub writes its settings file"):
        home.step("set", "builder.model", "sonnet")
    with then("the settings file keeps the user's builder choice and drops every Cursor flag"):
        flags = home.settings()["flags"]
        assert not [name for name in flags if name.startswith("cursor_link")]
        assert flags["builder"]["value"] == "on"
    with and_("no screen, show or doctor output names Cursor"):
        for text in (home.step("screen", "--json").stdout, home.step("show", "--all").stdout,
                     home.step("doctor").stdout, json.dumps(home.show("--all"))):
            assert "cursor" not in text.lower()


def test_the_doctor_does_not_crash_on_a_clash_record_that_hub_0_20_7_wrote_for_a_folder(home):
    with given("hub is installed, and hub 0.20.7 left a clash record for a folder that has no skipped link"):
        home.install()
        write(os.path.join(home.state, "clashes.json"), json.dumps({"clashes": [
            {"part": "builder", "tool": "claude_code", "path": os.path.join(home.root, ".claude", "agents"),
             "not_a_file": True}]}))
    with when("the doctor runs before the first apply after the update"):
        doctor = home.step("doctor", check=False)
    with then("it finishes without a crash and prints no traceback"):
        assert doctor.returncode == 0, doctor.stderr
        assert "Traceback" not in doctor.stderr and "KeyError" not in doctor.stderr

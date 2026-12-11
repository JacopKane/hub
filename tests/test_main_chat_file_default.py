"""The main chat file is on by default, and quiet while no file is at the default path.

A user who never touched the part gets it on, both on a fresh install and in the update that ships it. A main
chat starts as before while ~/.claude/main-chat.md does not exist, and the doctor says nothing about it. Once
the user creates that file, its text reaches the next start with no step from the user. A path the user set
on purpose is different, so a missing file there still gets the doctor's line.

Every scenario runs the SessionStart commands of hooks.json and the steps as processes in a temporary HOME.
Only the hook input on stdin is made up, and its shape was recorded from Claude Code.
"""
import os

from conftest import PLUGIN
from steps import and_, given, then, when
from test_main_chat_file import doctor, text_of, user_file, write
from test_never_offered import offered_ids

PART = "main_chat_file"
SENTINEL = "SENTINEL-DEFAULT-2c9e rules for the main chat only"


def missing_line(path):
    """The doctor's line for a missing file, as hub fills it in, after the part's name."""
    with open(os.path.join(PLUGIN, "parts", PART, "text", "doctor_missing.md"), encoding="utf-8") as handle:
        return f"{PART}: " + handle.read().strip().format(path=path)


def runs_by_default(home):
    record = home.show()["flags"][PART]
    return record["runs"] and record["by"] == "default"


def test_with_no_setting_changed_the_part_runs_and_a_main_chat_starts_quietly_without_the_file(home):
    with given("a fresh install where the user changed no setting and has no file at ~/.claude/main-chat.md"):
        home.install()
        assert not os.path.lexists(user_file(home))
    with then("the part runs, by its default"):
        assert runs_by_default(home)
    with when("a main chat starts"):
        text = text_of(home)
    with then("it starts with no error, and nothing in its start text comes from the part"):
        assert "main-chat.md" not in text and "did not fit in the start text" not in text
    with and_("the doctor says nothing about the part, since a missing file at the default path is normal"):
        assert f"{PART}:" not in doctor(home)
    with when("the user creates the file at the default path, and the next main chat starts with no other step"):
        write(user_file(home), f"## Main chat\n{SENTINEL}\n")
        created = text_of(home)
    with then("the file's text reaches the start text once"):
        assert created.count(SENTINEL) == 1
    with and_("the doctor still says nothing about the part"):
        assert f"{PART}:" not in doctor(home)


def test_the_update_that_ships_the_part_turns_it_on_for_a_user_who_had_hub_before(home):
    with given("hub installed before this part shipped, so the next apply finds the part new"):
        home.install()
        seen = home.state_file("seen.json")
        home.write_json(os.path.join(home.state, "seen.json"), {
            "parts": [part for part in seen["parts"] if part != PART],
            "nodes": [node for node in seen["nodes"] if not node.startswith(f"{PART}.")]})
    with when("the update applies"):
        home.step("apply")
    with then("the part is not held back as an offer, and it runs by its default"):
        assert PART not in offered_ids(home)
        assert runs_by_default(home)


def test_a_path_the_user_set_still_gets_the_doctor_line_when_its_file_is_missing(home):
    with given("hub installed, and the user set the path to a file that does not exist"):
        home.install()
        home.step("set", f"{PART}.path", "~/.claude/other-rules.md")
        assert not os.path.lexists(user_file(home, "other-rules.md"))
    with when("a main chat starts"):
        text = text_of(home)
    with then("it starts with no error and nothing from the part"):
        assert "other-rules.md" not in text
    with and_("the doctor names the missing file with its line"):
        assert missing_line("~/.claude/other-rules.md") in doctor(home)
    with when("a file exists at the default path while the set path is still missing"):
        write(user_file(home), f"{SENTINEL}\n")
    with then("the start text does not read the default file, and the doctor still names the set path"):
        assert SENTINEL not in text_of(home)
        assert missing_line("~/.claude/other-rules.md") in doctor(home)

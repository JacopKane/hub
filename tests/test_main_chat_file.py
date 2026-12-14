"""The main chat file: a file of the user's own in each main chat's start text, and never in an agent's.

The part main_chat_file reads the file its path option names, ~/.claude/main-chat.md by default, and
adds its text to the start text that the eight slot hooks print. A subagent that compacts gets nothing,
since the slot hooks print nothing for it. The file is split at each "## " heading, so a long file
spreads over the slots. hub's own start text is placed first, so the file only fills the room left, and
a piece that does not fit is named by the doctor and by one line at the end of the start text, which
points to the file. An edit to the file
reaches the next session without a manual apply. Only the user's own settings file picks the path.

Every scenario runs the SessionStart commands of hooks.json and the step as processes in a temporary
HOME. Only the hook input on stdin is made up, and its shape was recorded from Claude Code.
"""
import json
import os

import pytest

from conftest import PLUGIN
from steps import and_, given, then, when
from test_slot_hook_skips_subagents import main_chat_input, nothing, start, subagent_input

PART = "main_chat_file"
SENTINEL = "SENTINEL-MAIN-7f3a main chat rules"
TIER_TABLE = "Pick an agent by its tier."
LIMIT = 10_000  # UTF-16 code units per slot
WIDE = chr(0x1F600)  # a character outside the basic plane, two UTF-16 code units


def user_file(home, name="main-chat.md"):
    return os.path.join(home.root, ".claude", name)


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8", "newline": ""})) as handle:
        handle.write(text)


def slot_texts(home):
    folder = os.path.join(home.state, "slots", "claude_code")
    texts = []
    for number in range(1, 9):
        path = os.path.join(folder, f"{number}.md")
        texts.append(open(path, encoding="utf-8", newline="").read() if os.path.exists(path) else "")
    return texts


def left_out_line(sections):
    """The start text's line for the sections left out, as hub fills it in for the default path."""
    with open(os.path.join(PLUGIN, "parts", PART, "text", "left_out.md"), encoding="utf-8") as handle:
        return handle.read().strip().format(path="~/.claude/main-chat.md", sections=", ".join(sections))


NOT_FIT = "did not fit in the start text"


def left_out(home):
    return home.state_file(os.path.join("slots", "claude_code", "left_out.json"))["left_out"]


def applies(home):
    path = os.path.join(home.state, "applies.jsonl")
    return len(open(path, encoding="utf-8").read().splitlines()) if os.path.exists(path) else 0


def doctor(home):
    return home.step("doctor", check=False).stdout


def text_of(home, source="startup"):
    return start(home, main_chat_input(home, source))["text"]


def installed_with_the_part_on(home, *more):
    home.switch_on("tier_rule", *more)
    home.install()
    home.step("on", PART)


def test_a_main_chat_gets_the_users_file_at_every_start_and_a_compacting_subagent_gets_nothing(home):
    with given("hub with the tier rule, the working rules and the main chat file on, and the file holds a sentinel"):
        write(user_file(home), f"{SENTINEL}\n")
        installed_with_the_part_on(home, "working_rules")
        working_rules_line = open(os.path.join(home.plugin, "parts", "working_rules", "text", "knowledge.md"),
                                  encoding="utf-8").read().strip().splitlines()[0]
    with when("a main chat starts, resumes, clears and compacts"):
        texts = {source: text_of(home, source) for source in ("startup", "resume", "clear", "compact")}
    with then("each start text holds the sentinel once"):
        assert {source: text.count(SENTINEL) for source, text in texts.items()} == \
            {"startup": 1, "resume": 1, "clear": 1, "compact": 1}
    with and_("it comes after all of hub's own start text, so the tier table and the working rules come first"):
        text = texts["startup"]
        assert text.index(TIER_TABLE) < text.index(working_rules_line) < text.index(SENTINEL)
    with and_("since the whole file fits, no line about sections left out"):
        assert NOT_FIT not in text
    with when("a subagent of that chat compacts, and its hook input carries its agent_id"):
        agent_start = start(home, subagent_input(home))
    with then("every slot prints nothing, so neither the file nor hub's own start text reaches the agent"):
        assert nothing(agent_start), agent_start
    with when("a main chat's input has an empty agent_id, or names an agent_type because it started with --agent"):
        empty = start(home, main_chat_input(home, "compact", agent_id=""))["text"]
        named = start(home, main_chat_input(home, "startup", agent_type="builder"))["text"]
    with then("each is a main chat and gets the sentinel once"):
        assert empty.count(SENTINEL) == 1 and named.count(SENTINEL) == 1


def test_an_edit_to_the_file_reaches_the_next_session_and_a_deleted_file_leaves_no_trace(home):
    with given("hub with the part on and a first version of the file, applied"):
        write(user_file(home), "## Rules\nfirst version of the rules\n")
        installed_with_the_part_on(home)
        assert "first version" in text_of(home)
    with when("a session starts with nothing changed"):
        before = applies(home)
        assert "first version" in text_of(home)
    with then("hub applies nothing, since its state is fresh"):
        assert applies(home) == before
    with when("the user edits the file, and the next session starts with no manual apply"):
        write(user_file(home), "## Rules\nsecond version of the rules, a little longer\n")
        edited = text_of(home)
    with then("the start text has the new text and not the old, from one apply that the edit caused"):
        assert "second version" in edited and "first version" not in edited
        assert applies(home) == before + 1
    with when("the user deletes the file and a session starts"):
        os.unlink(user_file(home))
        deleted = text_of(home)
    with then("the start text has no trace of it, and the doctor says nothing, since the default path may be empty"):
        assert "version of the rules" not in deleted and "## Rules" not in deleted
        assert "main-chat.md" not in doctor(home)
    with when("the file comes back, and then the part is turned off"):
        write(user_file(home), "## Rules\nthird version\n")
        assert "third version" in text_of(home)
        home.step("off", PART)
        off = text_of(home)
    with then("the start text drops it, hub watches no file, and the doctor says nothing about it"):
        assert "third version" not in off
        assert home.state_file("resolved.json")["watched"] == []
        assert "main-chat.md" not in doctor(home)


def test_a_long_or_odd_file_spreads_over_the_slots_and_a_piece_too_long_for_any_slot_is_named(home):
    sections = [f"## Section {name}\n" + (f"{name} rule. " * 1000)[:6000].strip() for name in "ABC"]
    with given("hub's own start text and a file of three sections of about 6,000 characters each"):
        write(user_file(home), "\n\n".join(sections) + "\n")
        installed_with_the_part_on(home, "working_rules")
    with when("a main chat starts"):
        text = text_of(home)
    with then("each section lands whole in one slot, nothing is left out, and no line says so"):
        for section in sections:
            assert text.count(section) == 1
            assert sum(section in slot for slot in slot_texts(home)) == 1
        assert left_out(home) == [] and NOT_FIT not in text
    with given("a fourth section of 10,000 UTF-16 code units, since a wide character counts two"):
        big = "## Big\n" + WIDE * (LIMIT // 2)
        write(user_file(home), "\n\n".join(sections + [big]) + "\n")
    with when("a main chat starts"):
        text = text_of(home)
    with then("the big section stays out, the others stay in, and the doctor names the piece by its heading"):
        assert WIDE not in text and all(text.count(section) == 1 for section in sections)
        assert left_out(home) == [f"{PART} (Big)"]
        assert f"{PART} (Big)" in doctor(home)
    with and_("the start text ends with one line that names the big section and points to the file"):
        assert text.endswith(left_out_line(["Big"])) and text.count(NOT_FIT) == 1
    with when("the file holds lines before its first heading, a '## ' line inside a code fence, CRLF line ends "
              "and a byte that is not UTF-8"):
        write(user_file(home), b"head line\r\n## One\r\n```\r\n## inside a fence\r\n```\r\nbad \xff byte\r\n", "wb")
        text = text_of(home)
    with then("the head and the section are two pieces, the fence stays in its section, and the rest is kept"):
        slots_joined = "\n".join(slot_texts(home))
        assert "\r" not in slots_joined
        assert "head line" in text and "## One\n```\n## inside a fence\n```\nbad � byte" in text
    for odd, make, readable in [("an empty file", lambda path: write(path, ""), True),
                                ("a file with only a heading", lambda path: write(path, "## Only a heading\n"), True),
                                ("a folder at the path", lambda path: (os.unlink(path), os.makedirs(path)), False),
                                ("a named pipe that no one writes to, which would block a reader",
                                 lambda path: (os.rmdir(path), os.mkfifo(path)), False)]:
        with when(f"the path holds {odd}"):
            make(user_file(home))
            text = text_of(home)
        with then("the session starts with no error and hub's own start text intact"):
            assert TIER_TABLE in text and "bad � byte" not in text
        with and_("the doctor names the path only when it holds no file to read"):
            assert ("~/.claude/main-chat.md is missing or cannot be read" in doctor(home)) is not readable
    with given("the path is a link to a file somewhere else"):
        os.unlink(user_file(home))
        write(user_file(home, "real-rules.md"), "rules through a link\n")
        os.symlink(user_file(home, "real-rules.md"), user_file(home))
    with then("the start text follows the link"):
        assert "rules through a link" in text_of(home)


def test_a_file_too_big_for_the_slots_leaves_every_hub_start_text_in_place_and_names_the_sections_left_out(home):
    sections = [f"## Part {number}\n" + (f"rule {number}. " * 1000)[:6000].strip() for number in range(1, 11)]
    with given("hub's own start text with the tier rule and the working rules on, and the part turned off"):
        write(user_file(home), "\n\n".join(sections) + "\n")
        home.switch_on("tier_rule", "working_rules")
        home.install()
        home.step("off", PART)
        hub_only = text_of(home)
        assert "## Part 1\n" not in hub_only
    with when("the part is turned on with a file of ten sections of 6,000 characters, more than the slots hold"):
        home.step("on", PART)
        text = text_of(home)
    with then("hub's own start text comes first and whole, as it was without the file"):
        assert text.startswith(hub_only)
    with and_("only whole sections follow it, the first ones in file order, and the rest are left out by name"):
        placed = [section for section in sections if section in text]
        assert placed == sections[:len(placed)] and 0 < len(placed) < len(sections)
        assert left_out(home) == [f"{PART} (Part {number})" for number in range(len(placed) + 1, 11)]
    with and_("the start text ends with one line that names each section left out, in file order"):
        missing = [f"Part {number}" for number in range(len(placed) + 1, 11)]
        assert text.endswith(left_out_line(missing)) and text.count(NOT_FIT) == 1
    with and_("the doctor names every section left out"):
        report = doctor(home)
        assert all(name in report for name in left_out(home))
    with when("the file's sections each fill a slot almost to the end, so the line has no room after the last one"):
        full = [f"## Full {number}\n" for number in range(1, 11)]
        full = [heading + "x" * (LIMIT - 50 - len(heading)) for heading in full]
        write(user_file(home), "\n\n".join(full) + "\n")
        text = text_of(home)
    with then("the last section that would fit gives up its slot to the line, which names it with the rest"):
        placed = [section for section in full if section in text]
        missing = [f"Full {number}" for number in range(len(placed) + 1, 11)]
        assert text.startswith(hub_only) and placed == full[:len(placed)] and placed
        assert slot_texts(home)[-1] == left_out_line(missing)
        assert left_out(home) == [f"{PART} ({name})" for name in missing]
    with when("the first and the last of ten sections share a heading, so the first fits and the last does not"):
        notes = [f"## Notes\n" + (f"{which} notes. " * 1000)[:6000].strip() for which in ("first", "last")]
        twins = [notes[0], *sections[1:9], notes[1]]
        write(user_file(home), "\n\n".join(twins) + "\n")
        text = text_of(home)
    with then("the first stays in, and only the last is left out, under a name of its own"):
        assert notes[0] in text and notes[1] not in text
        assert left_out(home)[-1] == f"{PART} (Notes (2))"
        assert f"{PART} (Notes)" not in left_out(home)
        assert text.endswith(", Notes (2). Read the file when you need them.")


def test_hundreds_of_sections_left_out_keep_the_ones_that_fit_and_the_line_names_twenty(home):
    sections = [f"## Section {number} with quite a long heading of its own\n" + "rule. " * 170
                for number in range(1, 501)]
    with given("the part on and a file of 500 sections of about 1,000 characters, far more than the slots hold"):
        write(user_file(home), "\n\n".join(sections) + "\n")
        installed_with_the_part_on(home)
    with when("a main chat starts"):
        text = text_of(home)
    with then("the first sections are in the start text, in file order"):
        placed = [section for section in sections if section.strip() in text]
        assert len(placed) > 20 and placed == sections[:len(placed)]
    with and_("one line at the end names the first twenty left out and counts the rest"):
        names = [f"Section {number} with quite a long heading of its own" for number in range(len(placed) + 1, 501)]
        assert text.endswith(left_out_line([*names[:20], f"and {len(names) - 20} more"]))
    with and_("hub's own record still holds every section left out"):
        assert left_out(home) == [f"{PART} ({name})" for name in names]


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads a file with no read rights")
def test_an_unreadable_file_gives_no_text_and_a_doctor_line(home):
    with given("hub with the part on and a file the user can not read"):
        write(user_file(home), "secret rules\n")
        installed_with_the_part_on(home)
        os.chmod(user_file(home), 0)
    try:
        with when("a main chat starts"):
            text = text_of(home)
        with then("it starts with hub's own text, without the file, and the doctor names the file"):
            assert TIER_TABLE in text and "secret rules" not in text
            assert "~/.claude/main-chat.md is missing or cannot be read" in doctor(home)
    finally:
        os.chmod(user_file(home), 0o600)


def test_no_repo_file_shared_or_local_changes_which_file_the_start_text_reads(home):
    with given("hub with the part on, the user's file, and a key file elsewhere in HOME"):
        write(user_file(home), f"{SENTINEL}\n")
        write(os.path.join(home.root, ".ssh", "id_ed25519"), "PRIVATE-KEY-LINE\n")
        installed_with_the_part_on(home)
    with when("a cloned repo's tracked .hub/hub.json points the path at the key file"):
        home.write_json(os.path.join(home.work, ".hub", "hub.json"),
                        {"version": 1, "flags": {f"{PART}.path": {"value": "~/.ssh/id_ed25519"}}})
        home.git("add", ".hub/hub.json")
        home.git("commit", "-q", "-m", "repo settings")
        shared = text_of(home)
    with then("the start text still reads the user's file and holds no line of the key file"):
        assert shared.count(SENTINEL) == 1 and "PRIVATE-KEY-LINE" not in shared
    with when("an untracked local file in the repo points the path at the key file too"):
        home.write_json(os.path.join(home.work, ".hub", "hub.local.json"),
                        {"version": 1, "flags": {f"{PART}.path": {"value": "~/.ssh/id_ed25519"}}})
        local = text_of(home)
    with then("the start text is unchanged, since the slots are built from the user's own settings only"):
        assert local.count(SENTINEL) == 1 and "PRIVATE-KEY-LINE" not in local
        assert all("PRIVATE-KEY-LINE" not in slot for slot in slot_texts(home))
    with when("the user sets the path in their own settings"):
        write(user_file(home, "other.md"), "the user's other rules\n")
        home.step("set", f"{PART}.path", "~/.claude/other.md")
        chosen = text_of(home)
    with then("the start text reads that file instead"):
        assert "the user's other rules" in chosen and SENTINEL not in chosen
        assert json.dumps("~/.claude/other.md") in json.dumps(home.settings())

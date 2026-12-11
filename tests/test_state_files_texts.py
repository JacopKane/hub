"""The texts for state_files, a part that refuses new working-state files in a project's Claude folder.

The part's check shows the refusal line when a chat or an agent would start a
new notes, findings, progress or other state file beside the ledger. These
scenarios pin what the line tells Claude, that the live notes reminder no
longer names a separate live notes file, and that the README lists the part
as a real part, no longer planned.
"""
import os
import re

from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then, when
from test_setup_guard_texts import PRIVATE_PATH, one_line, read, row_after, table_rows

REFUSAL = os.path.join(PLUGIN, "parts", "state_files", "text", "refusal.md")
BROADCAST = os.path.join(PLUGIN, "parts", "live_notes", "text", "broadcast.md")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
LIST_REFUSAL = os.path.join(PLUGIN, "parts", "state_files", "text", "list_refusal.md")
WORDS_REFUSAL = os.path.join(PLUGIN, "parts", "state_files", "text", "words_refusal.md")
LOWER_REFUSAL = os.path.join(PLUGIN, "parts", "state_files", "text", "lower_refusal.md")
LOWER_WORDS_REFUSAL = os.path.join(PLUGIN, "parts", "state_files", "text", "lower_words_refusal.md")
FILLED = {"{path}": "project/findings.md", "{ledger}": "project/ledger.md", "{memory}": "project/memory",
          "{coordinator}": "HUB"}
REFUSAL_LINE = (
    "hub refused this call, because project/findings.md would be a new working-state file in the project's Claude "
    "folder. Put open items, dated state and notes for agents in the ledger (project/ledger.md) with hub's `ledger "
    "append` command, and lasting facts in a memory note (project/memory). Chats made extra knowledge files nobody "
    "asked for, and each one drifts and has to be loaded, so working state stays in those two places. If the user "
    "wants this file anyway, send its path to the coordinator chat (HUB). The coordinator adds it with hub's "
    "`allow-file` command, and only with the user's own words that name the path. The user can also add it with "
    "hub's set command, typed outside a chat.")
LIST_REFUSAL_LINE = (
    "hub refused this call, because no chat or agent changes the state files guard's allowed list on its own. A path "
    "gets on the list in two ways. The coordinator chat (HUB) runs hub's `allow-file` command with the user's own "
    "words that name the path, or the user types hub's set command outside a chat. Any other chat sends the path to "
    "the coordinator.")
WORDS_REFUSAL_LINE = (
    "hub refused this call, because the user did not write these --words in this chat, or they do not name "
    "project/findings.md in full. Ask the user about this path. Then run `allow-file` again with the user's words "
    "copied exactly, or with the answer they picked in a question dialog.")
LOWER_REFUSAL_LINE = (
    "hub refused this call, because no chat or agent turns the state files guard off, sets it to off or undoes a "
    "change to it on its own. The guard gets lowered in two ways. The coordinator chat (HUB) makes the change when "
    "the user's newest message there names the state files guard, or the user types hub's off, set or undo command "
    "outside a chat. Any other chat sends the change to the coordinator.")
LOWER_WORDS_REFUSAL_LINE = (
    "hub refused this call, because the user's newest message in this chat does not name the state files guard. "
    "Ask the user about the change. Then run it again when their newest message, typed or picked in a question "
    "dialog, names the state files guard.")
STATE_FILES_ROW = (
    "| state_files | Refuses a new notes, findings, progress or other working-state file in a project's Claude folder, "
    "and points the chat to the ledger or memory instead. You can allow such a file with hub's set command typed "
    "outside a chat, or in your own words to the coordinator chat | off | \"turn on the state files guard\" |")


def filled(line):
    line = line.rstrip("\n")
    for value, example in FILLED.items():
        line = line.replace(value, example)
    return line


def test_the_refusal_names_both_homes_and_the_two_ways_the_user_allows_a_file():
    with when("the refusal is read"):
        line = read(REFUSAL)
    with then("it is one line that fills the new file, the ledger, the memory folder and the coordinator's name"):
        assert one_line(line)
        assert VALUE.findall(line) == ["path", "ledger", "memory", "coordinator"]
    with and_("it has no em dash and no home or temp folder path"):
        assert DASH not in line
        assert not PRIVATE_PATH.search(line)
    with and_("with each value filled in, it reads as the agreed line"):
        assert filled(line) == REFUSAL_LINE
    with and_("it sends the path to the coordinator, which needs the user's own words, or to the user's set command"):
        assert "send its path to the coordinator chat ({coordinator})" in line
        assert "only with the user's own words that name the path" in line
        assert "hub's set command, typed outside a chat" in line
    with and_("it names hub's command that adds a line to the ledger"):
        assert "with hub's `ledger append` command" in line


def test_a_change_to_the_allowed_list_and_words_that_do_not_name_the_path_each_get_their_own_line():
    with when("the line for a chat that changes the allowed list, and the line for the coordinator's words, are read"):
        lines = {"list": read(LIST_REFUSAL), "words": read(WORDS_REFUSAL)}
    with then("each is one line with no em dash and no home or temp folder path"):
        for line in lines.values():
            assert one_line(line)
            assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("the list line fills only the coordinator's name, and the words line only the path"):
        assert VALUE.findall(lines["list"]) == ["coordinator"]
        assert VALUE.findall(lines["words"]) == ["path"]
    with and_("with each value filled in, they read as the agreed lines"):
        assert filled(lines["list"]) == LIST_REFUSAL_LINE
        assert filled(lines["words"]) == WORDS_REFUSAL_LINE


def test_lowering_the_guard_gets_one_line_for_other_chats_and_one_for_the_coordinator_without_the_words():
    with when("the line for a chat that lowers the guard, and the line for the coordinator without the user's words, "
              "are read"):
        lines = {"lower": read(LOWER_REFUSAL), "words": read(LOWER_WORDS_REFUSAL)}
    with then("each is one line with no em dash and no home or temp folder path"):
        for line in lines.values():
            assert one_line(line)
            assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("only the first fills a value, the coordinator's name"):
        assert VALUE.findall(lines["lower"]) == ["coordinator"]
        assert VALUE.findall(lines["words"]) == []
    with and_("with the value filled in, they read as the agreed lines"):
        assert filled(lines["lower"]) == LOWER_REFUSAL_LINE
        assert filled(lines["words"]) == LOWER_WORDS_REFUSAL_LINE


def test_the_live_notes_reminder_says_the_chat_s_notes_and_names_no_separate_file():
    with when("the reminder after a message that carries a rule is read"):
        line = read(BROADCAST)
    with then("it asks the sender to add the rule to the chat's notes"):
        assert one_line(line)
        assert "add it to the chat's notes." in line
    with and_("it no longer names a live notes file"):
        assert "live notes" not in line


def test_the_readme_lists_state_files_as_a_part_that_starts_off_and_no_longer_as_planned():
    with given("the README"):
        readme = read(os.path.join(REPO, "README.md"))
    with when("the feature flags table is read"):
        rows = table_rows(readme)
    with then("the state_files row comes right after the live_notes row, starts off and names both ways to allow a file"):
        assert row_after(rows, "| live_notes |") == STATE_FILES_ROW
    with and_("the row has no em dash"):
        assert DASH not in STATE_FILES_ROW
    with and_("the README counts state_files as a part, and only own_repos and the learn skill stay planned"):
        assert "own_repos is planned." in readme
        assert "Core, 31 parts and one planned part" in readme
        assert "Own repos and a learn skill are planned." in readme
        assert "a guard for working-state files" not in readme

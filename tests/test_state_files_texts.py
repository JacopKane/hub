"""The texts for state_files, a planned part that refuses new working-state files in a project's Claude folder.

The part's check shows the refusal line when a chat or an agent would start a
new notes, findings, progress or other state file beside the ledger. These
scenarios pin what the line tells Claude, that the live notes reminder no
longer names a separate live notes file, and that the README lists the part
as planned.
"""
import os
import re

from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then, when
from test_setup_guard_texts import PRIVATE_PATH, one_line, read, row_after, table_rows

REFUSAL = os.path.join(PLUGIN, "parts", "state_files", "text", "refusal.md")
BROADCAST = os.path.join(PLUGIN, "parts", "live_notes", "text", "broadcast.md")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
FILLED = {"{path}": "project/findings.md", "{ledger}": "project/ledger.md", "{memory}": "project/memory"}
REFUSAL_LINE = (
    "hub refused this call, because project/findings.md would be a new working-state file in the project's Claude "
    "folder. Put open items, dated state and notes for agents in the ledger (project/ledger.md) with hub's `ledger "
    "append` command, and lasting facts in a memory note (project/memory). Chats made extra knowledge files nobody asked for, and each one drifts and has "
    "to be loaded, so working state stays in those two places. If the user wants this file anyway, ask the user to "
    "allow its path. Only the user can, with hub's set command typed outside a chat. No chat or agent adds a path to "
    "the allowed list, even when asked to in a chat.")
STATE_FILES_ROW = (
    "| state_files | Refuses a new notes, findings, progress or other working-state file in a project's Claude folder, "
    "and points the chat to the ledger or memory instead. Only you can allow such a file, with hub's set command "
    "typed outside a chat | off | \"turn on the state files guard\" |")


def test_the_refusal_names_both_homes_and_says_only_the_user_can_allow_a_file():
    with when("the refusal is read"):
        line = read(REFUSAL)
    with then("it is one line that fills the new file, the ledger and the memory folder"):
        assert one_line(line)
        assert VALUE.findall(line) == ["path", "ledger", "memory"]
    with and_("it has no em dash and no home or temp folder path"):
        assert DASH not in line
        assert not PRIVATE_PATH.search(line)
    with and_("with a file, a ledger and a memory folder filled in, it reads as the agreed line"):
        filled = line.rstrip("\n")
        for value, example in FILLED.items():
            filled = filled.replace(value, example)
        assert filled == REFUSAL_LINE
    with and_("it says that only the user allows a path, by a command outside a chat, and that no chat adds one"):
        assert "Only the user can, with hub's set command typed outside a chat." in line
        assert "No chat or agent adds a path to the allowed list" in line
    with and_("it names hub's command that adds a line to the ledger"):
        assert "with hub's `ledger append` command" in line


def test_the_live_notes_reminder_says_the_chat_s_notes_and_names_no_separate_file():
    with when("the reminder after a message that carries a rule is read"):
        line = read(BROADCAST)
    with then("it asks the sender to add the rule to the chat's notes"):
        assert one_line(line)
        assert "add it to the chat's notes." in line
    with and_("it no longer names a live notes file"):
        assert "live notes" not in line


def test_the_readme_lists_state_files_as_a_planned_part_that_starts_off():
    with given("the README"):
        readme = read(os.path.join(REPO, "README.md"))
    with when("the feature flags table is read"):
        rows = table_rows(readme)
    with then("the state_files row comes right after the live_notes row, starts off and says only the user allows a file"):
        assert row_after(rows, "| live_notes |") == STATE_FILES_ROW
    with and_("the row has no em dash"):
        assert DASH not in STATE_FILES_ROW
    with and_("the README names state_files as planned, next to own_repos"):
        assert "own_repos and state_files are planned." in readme
        assert "Core, 30 parts and two planned parts" in readme
        assert "a guard for working-state files" in readme

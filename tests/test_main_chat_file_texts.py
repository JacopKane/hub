"""The texts for the main chat file, a part that adds a file of the user's own to each main chat's start text.

The main chat file PR adds the part, its path option and its `does` strings.
Its doctor prints this line when the part is on and the file cannot be read.
These scenarios pin what the line and the README row say, so the words can be
reviewed before the logic.
"""
import os
import re

from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then, when

LINE = os.path.join(PLUGIN, "parts", "main_chat_file", "text", "doctor_missing.md")
FILLED = ("The main chat file is on, but ~/.claude/main-chat.md is missing or cannot be read, so main chats start "
          "without it. Create the file, set main_chat_file.path to another file, or turn the part off.")
ROW = ("| main_chat_file | Adds a file of your own to the start text of each main chat, `~/.claude/main-chat.md` "
       "unless you set another path. Agents never get it, so rules that only the main chat needs stay out of their "
       "context | off | \"turn on the main chat file\" |")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern. The line names no path of its own, since {path} fills it in.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def test_the_doctor_line_names_the_missing_file_and_three_ways_out():
    with when("the doctor's line for a missing main chat file is read"):
        line = read(LINE)
    with then("it is one line that fills in only the path"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == ["path"]
    with and_("it has no em dash and no home or temp folder path, so a push of it passes the scan"):
        assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("it says what the user loses and names the option that sets another file"):
        assert "main chats start without it" in line and "main_chat_file.path" in line
    with and_("filled in, it reads as the agreed line"):
        assert line.strip().format(path="~/.claude/main-chat.md") == FILLED


def test_the_readme_lists_the_main_chat_file_after_the_working_rules_and_says_it_starts_off():
    with given("the README"):
        readme = read(os.path.join(REPO, "README.md"))
    with when("the feature flags table is read"):
        rows = [row for row in readme.splitlines() if row.startswith("| ")]
    with then("the main_chat_file row comes right after the working_rules row and says it starts off"):
        names = [row.split(" | ")[0] for row in rows]
        assert rows[names.index("| working_rules") + 1] == ROW
    with and_("the row has no em dash, and the table's summary counts the new part"):
        assert DASH not in ROW
        assert "Core, 31 parts and one planned part" in readme

"""The words that describe the status band.

The band's top row holds the other chats and features. Below it are the newest
event with its buttons and every chat's tasks, and those rows fold away after a
few minutes. One more row sits under the prompt and lists the pages the chats
published. These scenarios pin the words in the picker, the README and the mod
fixtures, so the three never drift apart.
"""
import json
import os
import re

from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then, when

DOES = ("Rows above the prompt, and one row under it. The top row shows your other chats and the features button. "
        "Below it come a question from another chat or the newest change or offer with its buttons, "
        "then every chat's rows, with the rows that wait on you first. Later rows never show here. Done rows stay for a day. These rows fold away after a few minutes, unless you are away. "
        "The row under the prompt lists the pages your chats published in the last two days, newest first.")
README_CELL = ("Rows above the prompt with your other chats, every chat's tasks, unread notes, recent changes and offers, "
               "and one row under the prompt with the pages your chats published")
FIXTURES = ("day9.ts", "picker-day9.ts")
NO_ROOM = os.path.join(PLUGIN, "parts", "chat_board", "text", "pages_no_room.md")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def readme_cells(name):
    rows = [line for line in read(os.path.join(REPO, "README.md")).split("\n")
            if line.startswith("| ") and line.count("|") == 5]
    return next([cell.strip() for cell in row.split("|")[1:-1]] for row in rows
                if row.split("|")[1].strip() == name)


def test_the_status_band_says_what_its_rows_show_in_the_picker_the_readme_and_the_mod_fixtures():
    with given("the status band's part file"):
        part = json.loads(read(os.path.join(PLUGIN, "parts", "status_band", "part.json")))
    with then("its description says what each row shows, that the rows fold away, and that the pages row sits under the prompt"):
        assert part["does"] == DOES
        assert "A line above the prompt" not in part["does"]
        assert not part["does"].startswith("Rows above the prompt. ")
    with and_("the README row and both mod fixtures carry the same words, with no em dash"):
        assert readme_cells("status_band")[1] == README_CELL
        for name in FIXTURES:
            fixture = read(os.path.join(PLUGIN, "mod", "tests", name))
            assert f'"does": {json.dumps(DOES)}' in fixture, name
            assert "A line above the prompt" not in fixture, name
        assert DASH not in DOES + README_CELL


def test_the_pages_row_texts_tell_where_the_row_sits_why_it_can_be_missing_and_how_to_hide_it():
    with given("the note the doctor shows when the pages row had no room"):
        note = read(NO_ROOM)
    with then("it is one line, and the logic fills only when it happened"):
        assert note.count("\n") == 1 and note.endswith("\n")
        assert set(VALUE.findall(note)) == {"when"}
    with when("the logic fills it for a row that had no room three hours ago"):
        line = note.strip().format(when="3h ago")
    with then("it names the status line as the cause and says how to make room, with no private path or em dash"):
        assert line == ("the pages row last had no room under the prompt 3h ago, because your status line took every row "
                        "Claude Code gives it. A shorter status line makes room for it.")
        assert not PRIVATE_PATH.search(line) and DASH not in line
    with given("the README"):
        readme = read(os.path.join(REPO, "README.md"))
    with then("the chat board row says it keeps the pages for two days"):
        assert "keeps the claude.ai pages (artifacts) that your chats and their agents publish, for two days" \
            in readme_cells("chat_board")[1]
    with and_("the status band section says where the row sits, when it shows, and how to hide it before a screen share"):
        assert "Under the prompt, one more row lists the claude.ai pages (artifacts)" in readme
        assert "The row shows only when your own status line leaves room for it." in readme
        assert 'say "turn off the pages row" before you share your screen' in readme

"""The words that describe the status band.

The band's top row holds the other chats and features. Below it are the newest
event with its buttons and every chat's tasks, and those rows fold away after a
few minutes. These scenarios pin the words in the picker, the README and the mod
fixtures, so the three never drift apart.
"""
import json
import os

from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then

DOES = ("Rows above the prompt. The top row shows your other chats and the features button. "
        "Below it come a question from another chat or the newest change or offer with its buttons, "
        "then every chat's rows, with the rows that wait on you first. Later rows never show here. Done rows stay for a day. These rows fold away after a few minutes, unless you are away.")
README_CELL = "Rows above the prompt with your other chats, every chat's tasks, unread notes, recent changes and offers"
FIXTURES = ("day9.ts", "picker-day9.ts")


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
    with then("its description says what each row shows, and that the rows fold away"):
        assert part["does"] == DOES
        assert "A line above the prompt" not in part["does"]
    with and_("the README row and both mod fixtures carry the same words, with no em dash"):
        assert readme_cells("status_band")[1] == README_CELL
        for name in FIXTURES:
            fixture = read(os.path.join(PLUGIN, "mod", "tests", name))
            assert f'"does": {json.dumps(DOES)}' in fixture, name
            assert "A line above the prompt" not in fixture, name
        assert DASH not in DOES + README_CELL

"""The words for the notes bridge, written before the logic that uses them.

A later change shows each project's ledger and memory notes as pages in one Anytype space named Hub, so the user can
read and edit them on the phone. Its commands print a status, the list of what would go before the first sync, the
line about a phone copy page and one mail note to the coordinator. Nothing reads these files yet. These scenarios pin
each text, filled with a made-up example, and the doc lines that say what goes across.
"""
import os
import re

from conftest import DASH, FLAGS_PAGE, PLUGIN, REPO
from steps import and_, given, then, when

TEXT = os.path.join(PLUGIN, "parts", "notes_bridge", "text")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
# A sentence that opens with a short label and a colon, such as "Note: text", which the writing rules refuse.
LABEL_COLON = re.compile(r"(?:^|[.!?] )[A-Za-z][A-Za-z ]{0,30}: ")
# Each text and the values it takes. None of them takes a line of the user's text, so a status or a mail note can
# name files, sections and counts but never what a line says.
VALUES = {
    "not_connected": [],
    "connect_list": ["files", "held"],
    "connect_file": ["file", "sections", "held"],
    "status_connected": ["files", "when", "held", "left_out"],
    "status_closed": ["when"],
    "key_refused": [],
    "space_count": ["spaces"],
    "phone_copy": ["file", "page"],
    "phone_copy_heading": ["file", "page"],
    "phone_copy_refused": ["file", "page"],
    "phone_copy_title": ["page", "when"],
    "page_name": ["project", "file"],
    "mail_title": ["file"],
    "mail_body": ["lines", "file", "sections"],
    "mail_body_note": ["lines", "file"],
    "run_done": ["files", "lines", "copies"],
    "left_out": ["name"],
    "off": [],
}


# A count goes in as a phrase from counts.md, so one thing and many things both read right.
COUNTS = {"file": "files", "line": "lines", "copy": "phone copies", "name": "files or sections", "space": "spaces"}


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


def text(file_name, /, **values):
    return read(TEXT, file_name + ".md").strip().format(**values)


def counted(kind, count):
    rows = dict(line.split("=", 1) for line in read(TEXT, "counts.md").strip().split("\n"))
    return rows[kind] if count == 1 else rows[kind + "_many"].format(count=count)


def clean(value):
    return DASH not in value and not PRIVATE_PATH.search(value) and not LABEL_COLON.search(value)


def test_every_text_is_one_clean_line_that_takes_names_and_counts_but_never_the_users_words():
    with given("the notes bridge's text folder"):
        names = sorted(name[:-3] for name in os.listdir(TEXT) if name.endswith(".md") and name != "counts.md")
    with then("it holds exactly the texts the bridge will print"):
        assert names == sorted(VALUES)
    with and_("each is one line with no em dash, no home or temp folder path and no label with a colon"):
        for name in names:
            raw = read(TEXT, name + ".md")
            assert raw.endswith("\n") and "\n" not in raw[:-1] and clean(raw), name
    with and_("each takes only its own values, which are file and section names, counts and times"):
        for name in names:
            assert VALUE.findall(read(TEXT, name + ".md")) == VALUES[name], name
    with and_("the count phrases have one form for one thing and one for many, and only the many form takes a count"):
        rows = [line.split("=", 1) for line in read(TEXT, "counts.md").strip().split("\n")]
        assert [key for key, _ in rows] == [key for kind in COUNTS for key in (kind, kind + "_many")]
        for key, value in rows:
            assert VALUE.findall(value) == (["count"] if key.endswith("_many") else []) and clean(value), key
        assert [counted(kind, 1) for kind in COUNTS] == ["1 file", "1 line", "1 phone copy", "1 file or section",
                                                       "1 space"]
        assert [counted(kind, 3) for kind in COUNTS] == [f"3 {plural}" for plural in COUNTS.values()]


def test_the_first_connect_lists_what_would_go_and_how_many_lines_stay_behind():
    with when("the list for the user's yes is filled with a made-up ledger"):
        row = text("connect_file", file="GARDEN / ledger.md", sections="GARDEN and SHED", held=counted("line", 2))
        listed = text("connect_list", files=row, held=counted("line", 3))
    with then("it names the file, its sections and the count held back, and asks for the user's yes"):
        assert row == "GARDEN / ledger.md with GARDEN and SHED, 2 lines held back"
        assert listed.startswith("These files would go to the Hub space in Anytype, each with its sections: "
                                 "GARDEN / ledger.md with GARDEN and SHED, 2 lines held back. ")
        assert ("The line check holds back 3 lines with the shape of a key, a code, a card number or a bank "
                "account, and keeps them only in the files.") in listed
        assert listed.endswith("Your yes to this list starts the sync.")
    with and_("it says instruction files stay off, and asks which sections stay off and whether plans go"):
        assert "Instruction files in your Claude folder stay off" in listed
        assert "such as one with health or bank notes" in listed
        assert "Name your plans folder too if it should go." in listed
    with and_("a left-out name says why it stays off the phone"):
        assert text("left_out", name="SHED") == "SHED stays off the phone, because it is on the notes_bridge.leave_out list."


def test_a_phone_copy_keeps_both_texts_and_the_coordinator_hears_counts_only():
    with when("a page name, a phone copy title and the two phone copy lines are filled"):
        page = text("page_name", project="GARDEN", file="ledger.md")
        title = text("phone_copy_title", page=page, when="Mon 09:00")
        same_line = text("phone_copy", file="ledger.md", page=title)
        heading = text("phone_copy_heading", file="ledger.md", page=title)
        refused = text("phone_copy_refused", file="ledger.md", page=title)
    with then("the page is named by project and file, and the copy by its page and time"):
        assert (page, title) == ("GARDEN / ledger.md", "GARDEN / ledger.md (phone copy, Mon 09:00)")
    with and_("each line says what the file keeps and that the phone's version is a page of its own"):
        assert same_line == ("hub and the phone changed the same line of ledger.md at the same time. The file keeps "
                             "hub's text, and the phone's whole version is saved as the page "
                             "\"GARDEN / ledger.md (phone copy, Mon 09:00)\".")
        assert heading.startswith("The phone changed a heading of ledger.md, or a line above its first section, "
                                  "and the ledger command can not make that change. The file stays as it was")
        assert refused == ("The ledger command refused a line from the phone in ledger.md, so the file does not have "
                           "it. The phone's whole version is saved as the page "
                           "\"GARDEN / ledger.md (phone copy, Mon 09:00)\".")
    with when("the mail note for the coordinator is filled"):
        subject = text("mail_title", file="GARDEN / ledger.md")
        body = text("mail_body", lines=counted("line", 1), file="GARDEN / ledger.md", sections="GARDEN")
    with then("it says it comes from hub, and names the file, the section and the count, never the text"):
        assert subject == "Phone edits in GARDEN / ledger.md"
        assert body == ("From hub's notes bridge, not typed by the user. 1 line from the phone landed in "
                        "GARDEN / ledger.md, under GARDEN. Read the file for their text.")
    with and_("a memory note, which has no sections, gets the same mail note without a section"):
        note = text("mail_body_note", lines=counted("line", 2), file="GARDEN / memory/garden-note.md")
        assert note == ("From hub's notes bridge, not typed by the user. 2 lines from the phone landed in "
                        "GARDEN / memory/garden-note.md. Read the file for their text.")


def test_the_status_lines_say_what_to_do_from_the_coordinator_chat():
    with when("each status line is filled"):
        lines = {
            "not_connected": text("not_connected"),
            "connected": text("status_connected", files=counted("file", 3), when="Mon 09:00",
                              held=counted("line", 2), left_out=counted("name", 1)),
            "closed": text("status_closed", when="Mon 09:00"),
            "refused": text("key_refused"),
            "spaces": text("space_count", spaces=counted("space", 2)),
            "done": text("run_done", files=counted("file", 1), lines=counted("line", 2), copies=counted("copy", 0)),
            "off": text("off"),
        }
    with then("a line that needs the user names the words to say to the coordinator chat"):
        for name in ("not_connected", "refused"):
            assert "Say \"connect my notes\" to the coordinator chat" in lines[name], name
        assert "Say \"turn on the notes bridge\" to the coordinator chat" in lines["off"]
    with and_("a closed app loses nothing, and a key that reaches more spaces is a status, not a refusal"):
        assert lines["closed"] == "Anytype was closed at the last run, at Mon 09:00. Your files wait, and nothing is lost."
        assert lines["spaces"].startswith("hub's notes key reaches 2 spaces, and hub writes only in the space named Hub.")
    with and_("the connected status and a run give counts only"):
        assert lines["connected"] == ("The notes bridge sends 3 files to the Hub space in Anytype. Its last run was at "
                                      "Mon 09:00. It holds back 2 lines and leaves out 1 file or section.")
        assert lines["done"] == "The notes bridge sent 1 file, took in 2 lines from the phone and saved 0 phone copies."


def test_the_docs_say_the_bridge_starts_on_with_no_notes_app_yet_and_what_goes_across():
    with when("the feature flags page, the features page and the privacy page are read"):
        flags = read(FLAGS_PAGE)
        features = read(REPO, "docs", "features.md")
        privacy = read(REPO, "docs", "privacy.md")
    with then("the flags page has a row for the notes bridge that starts on"):
        row = next(line for line in flags.split("\n") if line.startswith("| notes_bridge |"))
        assert row.endswith('| on | "turn off the notes bridge" |') and clean(row)
        assert "Core, 40 parts and one planned part" in flags
        assert "The notes bridge starts on, but it moves nothing until a later version connects it to a notes app." in flags
    with and_("the features page says it is on but cannot reach Anytype yet"):
        assert "- The notes bridge shows " in features and "It is on, but it cannot reach Anytype yet." in features
    with and_("the privacy page names the one connection, what goes, the line check and where the key stays"):
        assert "opens no network connection of its own" not in privacy
        assert ("The one network connection it opens of its own is the planned notes bridge, which talks only to "
                "the Anytype app on your own computer, and only after you connect it.") in privacy
        for words in ("each project's ledger and memory notes", "instruction files in your Claude folder stay off",
                      "a card number or a bank account", "cuts every web address at its first ? or #",
                      "you can leave any of them out", "The Anytype key stays in hub's key store"):
            assert words in privacy, words
        new_lines = [line for line in privacy.split("\n") if "notes bridge" in line]
        assert len(new_lines) == 2 and all(clean(line.replace("~/.config/claude-hub/profile.json", ""))
                                           for line in new_lines)

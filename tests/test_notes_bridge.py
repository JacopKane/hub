"""The notes bridge moves edits both ways between hub's md files and pages in a notes app, and never loses text.

`notes run` reads each allowed file and its page, merges the two line by line against the base of the last run, and
writes back only what changed. The scenarios use the test-only target that HUB_TEST_NOTES_TARGET names: a JSON file
that stands in for the notes app's pages, with switches that refuse the connection, answer one write with a conflict
or lose the reply of a write that landed. No scenario reaches a real notes app.

GARDEN and SHED are chats with sections in the made-up project's ledger. Ledger edits from the phone land only through
the real `ledger append` and `ledger remove`, which put a new line at the end of its section or list and add "- " in
front of a line without one. That is how a scenario sees the ledger command was used.
"""
import json
import os

import pytest

from steps import and_, given, then, when

PROJECT = "-work-demo"
PAGE = "work-demo / ledger.md"
NOTE_PAGE = "work-demo / memory/garden-note.md"
CLOSED_PAGE = "work-demo / memory/shed-note.md"
LEDGER = ["# Ledger", "", "## GARDEN", "### Open", "- 29 Dec: water the beds.", "- 29 Dec: sam asks for seeds.",
          "", "## SHED", "- 29 Dec: fix the door.", "- 29 Dec: paint the wall.", "", "## Findings",
          "- 28 Dec: a finding."]
# A key with a known token shape, written in pieces so the repo's own privacy scan does not find it here.
TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
HELD = [f"- 29 Dec: the shop key is {TOKEN}", "- 29 Dec: sign-in code 482913 for the shop.",
        "- 29 Dec: paid with 4111 1111 1111 1111", "- 29 Dec: rent to GB82 WEST 1234 5698 7654 32"]
LINK = "- 29 Dec: reset at https://example.com/reset?token=abc#top for sam."
NOW = "2026-12-30T09:00:00Z"
# A line typed with a line break inside it, as a phone keeps in one block. The ledger command takes one line only.
BROKEN = "- 30 Dec: buy soil\nand seeds"


def project_folder(home):
    return os.path.join(home.root, ".claude", "projects", PROJECT)


def write(path, lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def target_file(home):
    return home.env["HUB_TEST_NOTES_TARGET"]


def target(home):
    with open(target_file(home), encoding="utf-8") as handle:
        return json.load(handle)


def put_target(home, data):
    with open(target_file(home), "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def switch(home, **values):
    """Turn a switch of the test target on, such as closed, conflicts or lose_replies."""
    put_target(home, dict(target(home), **values))


def pages(home):
    return {page["name"]: page for page in target(home)["pages"].values()}


def page_lines(home, name=PAGE):
    return pages(home)[name]["lines"]


def phone_edit(home, change, name=PAGE):
    """The phone edits the page: change gets its lines and returns the new ones, and the etag moves on."""
    data = target(home)
    page = next(page for page in data["pages"].values() if page["name"] == name)
    page["lines"] = change(list(page["lines"]))
    page["etag"] += 1
    put_target(home, data)


def replaced(lines, old, new):
    return [new if line == old else line for line in lines]


def notes(home, *words):
    return home.step("notes", *words, check=False)


def bridge(home, target_data=None):
    """hub installed in a made-up HOME with the bridge on by default, a ledger, and the test target in place."""
    home.install()
    home.env["HUB_TEST_NOW"] = NOW
    home.env["HUB_TEST_NOTES_TARGET"] = os.path.join(home.root, "notes-target.json")
    put_target(home, target_data or {"pages": {}})
    return write(os.path.join(project_folder(home), "ledger.md"), LEDGER)


def mail_notes(home):
    folder = os.path.join(home.state, "mail")
    if not os.path.isdir(folder):
        return []
    found = []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            found.append(json.load(handle))
    return found


@pytest.fixture
def ledger(home):
    return bridge(home)


def test_hub_and_the_phone_change_the_same_line_at_once_and_both_texts_stay_through_a_409(home, ledger):
    with given("the bridge has sent the ledger once"):
        first = notes(home, "run")
        assert first.returncode == 0, first.stderr
        assert page_lines(home) == LEDGER
    with when("hub changes the seeds line, the phone changes it too and also changes a line in SHED"):
        write(ledger, replaced(LEDGER, "- 29 Dec: sam asks for seeds.", "- 29 Dec: sam asks for tulip seeds."))
        phone_edit(home, lambda lines: replaced(replaced(
            lines, "- 29 Dec: sam asks for seeds.", "- 29 Dec: sam asks for rose seeds."),
            "- 29 Dec: paint the wall.", "- 29 Dec: paint the wall green."))
    and_("the notes app answers the first write with a conflict, as when the phone saved again meanwhile")
    switch(home, conflicts=["stale"])
    with when("the next run merges"):
        run = notes(home, "run")
        assert run.returncode == 0, run.stderr
    with then("the file keeps hub's seeds line, and the SHED change from the phone landed too"):
        text = read(ledger)
        assert "- 29 Dec: sam asks for tulip seeds." in text and "rose seeds" not in text
        assert "- 29 Dec: paint the wall green." in text and "- 29 Dec: paint the wall.\n" not in text
    and_("the page matches the file again")
    assert page_lines(home) == read(ledger).rstrip("\n").split("\n")
    and_("a phone copy page holds the phone's whole version, and the run names it")
    copies = [page for name, page in pages(home).items() if name.startswith(PAGE + " (phone copy")]
    assert len(copies) == 1
    assert "- 29 Dec: sam asks for rose seeds." in copies[0]["lines"]
    assert copies[0]["name"] in run.stdout and "same line" in run.stdout
    with then("a second run changes nothing"):
        before_text, before_target = read(ledger), target(home)
        again = notes(home, "run")
        assert again.returncode == 0, again.stderr
        assert read(ledger) == before_text and target(home) == before_target


def test_a_write_whose_reply_is_lost_then_a_rerun_adds_no_second_line(home, ledger):
    with given("the bridge has sent the ledger once"):
        assert notes(home, "run").returncode == 0
    with when("hub adds a line, and the notes app stores the write but its reply never comes back"):
        write(ledger, LEDGER[:6] + ["- 30 Dec: order more soil."] + LEDGER[6:])
        switch(home, lose_replies=1)
        lost = notes(home, "run")
    with then("the run ends quietly, and the page holds the line once"):
        assert lost.returncode == 0, lost.stderr
        assert page_lines(home).count("- 30 Dec: order more soil.") == 1
    with when("the next run goes through"):
        assert notes(home, "run").returncode == 0
    with then("the page and the file each hold the line once, and the file is as hub wrote it"):
        assert page_lines(home).count("- 30 Dec: order more soil.") == 1
        assert read(ledger).count("- 30 Dec: order more soil.") == 1
    with when("the phone puts a line in the middle of GARDEN's list, and the reply of the page write is lost"):
        phone_edit(home, lambda lines: lines[:5] + ["- 30 Dec: rake the leaves."] + lines[5:])
        switch(home, lose_replies=1)
        assert notes(home, "run").returncode == 0
        assert notes(home, "run").returncode == 0
    then("the ledger got the line once, at the end of the list, as the ledger command puts it")
    assert read(ledger).count("- 30 Dec: rake the leaves.") == 1
    assert page_lines(home).count("- 30 Dec: rake the leaves.") == 1
    assert page_lines(home) == read(ledger).rstrip("\n").split("\n")


def test_ledger_edits_from_the_phone_go_through_append_and_remove_and_the_coordinator_hears_of_them(home, ledger):
    with given("the bridge has sent the ledger once"):
        assert notes(home, "run").returncode == 0
    with when("the phone adds a line with no dash to GARDEN's open list, removes one in SHED and changes a heading"):
        phone_edit(home, lambda lines: [line for line in lines[:6] + ["30 Dec: sam's order shipped"] + lines[6:]
                                        if line != "- 29 Dec: fix the door."])
        run = notes(home, "run")
        assert run.returncode == 0, run.stderr
    with then("the line lands at the end of GARDEN's open list with a dash, as ledger append writes it"):
        lines = read(ledger).rstrip("\n").split("\n")
        assert lines[lines.index("### Open") + 3] == "- 30 Dec: sam's order shipped"
    and_("the SHED line is gone, as ledger remove takes it out")
    assert "- 29 Dec: fix the door." not in lines
    and_("the coordinator gets one mail note that names GARDEN, SHED and the count, without the text")
    found = mail_notes(home)
    assert len(found) == 1 and found[0]["to"] == "coordinator"
    assert "GARDEN" in found[0]["body"] and "SHED" in found[0]["body"] and "2 lines" in found[0]["body"]
    assert "shipped" not in found[0]["body"] + found[0]["title"]
    with when("the phone renames the SHED heading"):
        phone_edit(home, lambda lines: replaced(lines, "## SHED", "## TOOL SHED"))
        before = read(ledger)
        heading = notes(home, "run")
    with then("the file stays as it was, the page gets the heading back, and a phone copy keeps the new one"):
        assert read(ledger) == before
        assert "## SHED" in page_lines(home)
        copies = [page for name, page in pages(home).items() if name.startswith(PAGE + " (phone copy")]
        assert len(copies) == 1 and "## TOOL SHED" in copies[0]["lines"]
        assert "heading" in heading.stdout


def test_a_phone_line_the_ledger_command_refuses_stays_in_a_phone_copy_and_a_cut_run_tries_it_again(home, ledger):
    with given("the bridge has sent the ledger once"):
        assert notes(home, "run").returncode == 0
    with when("the phone adds a line with a line break inside it to GARDEN, which ledger append refuses, "
              "and puts a line in the middle of SHED's list"):
        phone_edit(home, lambda lines: lines[:6] + [BROKEN] + lines[6:9] + ["- 30 Dec: oil the hinge."] + lines[9:])
        run = notes(home, "run")
        assert run.returncode == 0, run.stderr
    with then("the SHED line lands once at the end of SHED's list, and the refused line is not in the file"):
        lines = read(ledger).rstrip("\n").split("\n")
        assert lines.count("- 30 Dec: oil the hinge.") == 1
        assert lines[lines.index("- 29 Dec: paint the wall.") + 1] == "- 30 Dec: oil the hinge."
        assert "and seeds" not in read(ledger)
    and_("the page matches the file again")
    assert page_lines(home) == lines
    and_("a phone copy page holds the refused line, and the run names it and says the ledger command refused it")
    copies = [page for name, page in pages(home).items() if name.startswith(PAGE + " (phone copy")]
    assert len(copies) == 1 and BROKEN in copies[0]["lines"]
    assert copies[0]["name"] in run.stdout and "refused" in run.stdout
    and_("the coordinator hears of the SHED line only")
    found = mail_notes(home)
    assert len(found) == 1 and "SHED" in found[0]["body"] and "1 line " in found[0]["body"]
    assert "GARDEN" not in found[0]["body"]
    with when("a second run goes through"):
        before_text, before_target = read(ledger), target(home)
        assert notes(home, "run").returncode == 0
    with then("it changes nothing"):
        assert read(ledger) == before_text and target(home) == before_target
    with when("the phone adds the refused line again and a line in the middle of SHED's list, "
              "and the notes app stores the phone copy but its reply never comes back"):
        phone_edit(home, lambda lines: lines[:6] + [BROKEN] + lines[6:9] + ["- 30 Dec: sweep the floor."] + lines[9:])
        switch(home, lose_replies=1)
        cut = notes(home, "run")
        assert cut.returncode == 0, cut.stderr
    with when("the next run goes through"):
        assert notes(home, "run").returncode == 0
    with then("the SHED line is in the file once, and the run tried the refused line again and saved it again"):
        assert read(ledger).count("- 30 Dec: sweep the floor.") == 1 and "and seeds" not in read(ledger)
        copies = [page for page in target(home)["pages"].values() if page["name"].startswith(PAGE + " (phone copy")]
        assert len(copies) == 3 and all(BROKEN in copy["lines"] for copy in copies)
        assert page_lines(home) == read(ledger).rstrip("\n").split("\n")


def test_a_phone_edit_to_a_memory_note_is_written_in_place_and_the_coordinator_hears_counts_only(home, ledger):
    with given("a memory note that the bridge has sent once"):
        note = write(os.path.join(project_folder(home), "memory", "garden-note.md"),
                     ["# Garden", "- beds face south.", "- water at dawn.", "- seeds in the shed."])
        assert notes(home, "run").returncode == 0
        assert page_lines(home, NOTE_PAGE) == ["# Garden", "- beds face south.", "- water at dawn.",
                                               "- seeds in the shed."]
    with when("the phone changes a line, adds one in the middle and removes one"):
        phone_edit(home, lambda lines: ["# Garden", "- beds face south east.", "- compost in spring.",
                                        "- seeds in the shed."], name=NOTE_PAGE)
        run = notes(home, "run")
        assert run.returncode == 0, run.stderr
    with then("the note reads as the phone wrote it, in the phone's order, without the ledger command"):
        assert read(note) == "# Garden\n- beds face south east.\n- compost in spring.\n- seeds in the shed.\n"
    and_("the page matches the note, and the ledger is untouched")
    assert page_lines(home, NOTE_PAGE) == read(note).rstrip("\n").split("\n")
    assert read(ledger) == "\n".join(LEDGER) + "\n"
    and_("the coordinator gets one mail note that names the note and the count, without the text or a section")
    found = mail_notes(home)
    assert len(found) == 1 and found[0]["to"] == "coordinator"
    assert "memory/garden-note.md" in found[0]["title"] and "2 lines" in found[0]["body"]
    assert "under" not in found[0]["body"] and "compost" not in found[0]["body"] + found[0]["title"]
    with then("a second run changes nothing"):
        before_text, before_target = read(note), target(home)
        assert notes(home, "run").returncode == 0
        assert read(note) == before_text and target(home) == before_target


def test_a_left_out_file_never_goes_across_and_held_lines_stay_only_in_the_file(home, ledger):
    with given("a ledger with a key, a code, a card number, a bank account and a sign-in link, and two notes"):
        write(ledger, LEDGER[:6] + HELD + [LINK] + LEDGER[6:])
        write(os.path.join(project_folder(home), "memory", "garden-note.md"), ["# Garden", "- beds face south."])
        closed_note = write(os.path.join(project_folder(home), "memory", "shed-note.md"), ["# Shed", "- private."])
    and_("the user leaves out the shed note and the SHED section")
    home.step_from_mod("set", "notes_bridge.leave_out", closed_note, "## SHED")
    with when("the bridge runs"):
        run = notes(home, "run")
        assert run.returncode == 0, run.stderr
    with then("the shed note has no page, and the garden note has one"):
        assert CLOSED_PAGE not in pages(home) and NOTE_PAGE in pages(home)
    and_("the ledger page lacks the held lines and the SHED section, and the link is cut at its ?")
    shown = page_lines(home)
    assert not any(line in shown for line in HELD)
    assert "## SHED" not in shown and "- 29 Dec: fix the door." not in shown
    assert "- 29 Dec: reset at https://example.com/reset for sam." in shown
    everything_sent = json.dumps(target(home))
    assert not any(secret in everything_sent for secret in ("482913", TOKEN, "token=", "4111", "GB82", "private."))
    with when("the phone edits another word on the link's line"):
        phone_edit(home, lambda lines: replaced(lines, "- 29 Dec: reset at https://example.com/reset for sam.",
                                                "- 29 Dec: reset at https://example.com/reset for alex."))
        assert notes(home, "run").returncode == 0
    with then("the file keeps the full link, the held lines and the SHED section"):
        text = read(ledger)
        assert "- 29 Dec: reset at https://example.com/reset?token=abc#top for alex." in text
        assert all(line in text for line in HELD) and "- 29 Dec: fix the door." in text
    with then("the status gives counts only, never the text held back"):
        status = notes(home, "status")
        assert status.returncode == 0, status.stderr
        assert "4 lines" in status.stdout and "2 files or sections" in status.stdout
        assert "482913" not in status.stdout and "shop" not in status.stdout


def test_a_run_while_the_notes_app_is_closed_queues_nothing_and_loses_nothing(home, ledger):
    with given("the bridge has sent the ledger once"):
        assert notes(home, "run").returncode == 0
        sent = page_lines(home)
    with when("the notes app is closed while hub edits the ledger twice and the bridge runs each time"):
        switch(home, closed=True)
        write(ledger, LEDGER[:6] + ["- 30 Dec: first edit."] + LEDGER[6:])
        first = notes(home, "run")
        write(ledger, LEDGER[:6] + ["- 30 Dec: first edit.", "- 30 Dec: second edit."] + LEDGER[6:])
        second = notes(home, "run")
    with then("each run ends quietly, the page is untouched, and nothing waits in a queue"):
        assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
        assert page_lines(home) == sent
        assert sorted(os.listdir(os.path.join(home.state, "notes_bridge"))) == ["state.json"]
        assert oct(os.stat(os.path.join(home.state, "notes_bridge", "state.json")).st_mode & 0o777) == "0o600"
    and_("the status says the app was closed and the files wait")
    assert "closed" in notes(home, "status").stdout
    with when("the app opens again and the bridge runs"):
        switch(home, closed=False)
        writes_before = target(home).get("writes", 0)
        assert notes(home, "run").returncode == 0
    with then("one write carries both edits, and the file is as hub wrote it"):
        assert target(home).get("writes", 0) == writes_before + 1
        assert page_lines(home) == read(ledger).rstrip("\n").split("\n")
        assert read(ledger).count("- 30 Dec: first edit.") == 1


def test_without_a_target_the_run_says_it_is_not_connected_and_turned_off_it_does_not_run(home, ledger):
    with given("no notes app is connected"):
        del home.env["HUB_TEST_NOTES_TARGET"]
    with then("the run sends nothing and says how to connect"):
        run = notes(home, "run")
        assert run.returncode == 0 and "not connected" in run.stdout
    with when("the user turns the notes bridge off"):
        home.step_from_mod("off", "notes_bridge")
    with then("the command prints the off text"):
        assert "The notes bridge is off" in (notes(home, "run").stdout + notes(home, "run").stderr)

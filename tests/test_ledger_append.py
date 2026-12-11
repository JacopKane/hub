"""ledger append and ledger remove: chats that share one ledger never lose a line.

Claude Code's Edit tool takes no lock. When two chats write the same ledger a
few milliseconds apart, one line can be lost while Edit reports success. These
scenarios run hub's real step from the installed plugin in a fresh HOME, each
chat as its own process, on a ledger in a project folder. HUB_TEST_LEDGER_GAP
widens the time between the read and the write, so the race the lock stops
shows on every run.

A project gets its ledger with its first item. The step makes a missing ledger
only in the project folder of the chat that runs it, the folder that holds the
chat's transcript, and never at a path in another project.
"""
import os
import stat
import subprocess
import sys
import threading

from steps import and_, given, then, when
from test_mail import start_text

CHATS = ("HUB", "MUSIC", "CAREER", "NEWSIFY")
ROUNDS = 15
LEDGER_LINES = ["# Ledger", "", "## Topic owners", "| Topic | Chat |", "|---|---|", "| hub | HUB |", "",
                "## HUB", "### Open", "- 2026-12-11 hub item.", "### Notes for agents", "- 2026-12-11 hub note.", "",
                "## MUSIC", "### Open", "- 2026-12-11 music item.", "", "## Findings", "- 2026-12-11 a finding."]
HEADER = ("# Ledger\n\nOpen items and notes for agents in this project, one dated line each, in each chat's own "
          "section. Change it only with hub's ledger append and ledger remove.\n")
# Made-up session ids, one per chat, in the shape Claude Code gives them.
SESSIONS = {"HUB": "00000000-0000-4000-8000-000000000001", "WEB": "00000000-0000-4000-8000-000000000002",
            "MUSIC": "00000000-0000-4000-8000-000000000003", "OTHER": "00000000-0000-4000-8000-000000000004"}


def project_folder(home, project="-work-demo"):
    return os.path.join(home.root, ".claude", "projects", project)


def project_ledger(home, project="-work-demo"):
    path = os.path.join(project_folder(home, project), "ledger.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(LEDGER_LINES) + "\n")
    return path


def chat_in(home, name, project="-work-demo"):
    """A chat whose transcript sits in the project's folder, as Claude Code keeps it."""
    folder = project_folder(home, project)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, SESSIONS[name] + ".jsonl"), "w", encoding="utf-8") as handle:
        handle.write('{"type": "user"}\n')
    return SESSIONS[name]


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def ledger(home, *words, gap=None, session=None):
    """hub's step as a chat runs it from a tool call, with Claude Code's session variable when a chat is named."""
    env = dict(home.env, **({"HUB_TEST_LEDGER_GAP": str(gap)} if gap is not None else {}),
               **({"CLAUDE_CODE_SESSION_ID": session} if session else {}))
    return subprocess.run([sys.executable, "-I", os.path.join(home.plugin, "lib", "hub_switch.py"), "ledger", *words],
                          cwd=home.work, env=env, capture_output=True, text=True, timeout=120)


def at_once(*calls):
    """Run each call in its own thread, all at the same moment, and return their results in order."""
    results = [None] * len(calls)

    def run(index):
        results[index] = calls[index]()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_four_chats_write_their_sections_at_the_same_moment_and_no_line_is_lost(home):
    with given("hub is installed, and a ledger holds sections for two of four chats"):
        home.install()
        path = project_ledger(home)
    with and_("each write takes 20 ms from its read to its rename"):
        gap = 0.02
    failures = []

    def chat(name):
        def run():
            for round_number in range(1, ROUNDS + 1):
                done = ledger(home, "append", path, name, f"2026-12-11 {name} line {round_number:02d}",
                              "--list", "Open", gap=gap)
                if done.returncode != 0:
                    failures.append(done.stderr)
        return run

    with when(f"four chats each add {ROUNDS} lines at once"):
        at_once(*(chat(name) for name in CHATS))
    text = read(path)
    written = [line for line in text.splitlines() if " line " in line]
    with then("every write succeeded, and all 60 lines are there, each once"):
        assert failures == []
        assert len(written) == len(CHATS) * ROUNDS, f"{len(CHATS) * ROUNDS - len(written)} lines were lost"
        assert len(set(written)) == len(written)
    with and_("each chat's lines sit under its own Open list, in the order it wrote them"):
        for name in CHATS:
            section = text.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]
            mine = [line for line in section.splitlines() if f" {name} line " in line]
            assert mine == [f"- 2026-12-11 {name} line {number:02d}" for number in range(1, ROUNDS + 1)], name
    with and_("the lines that were there stay, and the new sections went before Findings"):
        assert "- 2026-12-11 hub note." in text and "| hub | HUB |" in text
        assert [line for line in text.splitlines() if line.startswith("## ")][-1] == "## Findings"
    with and_("no temp file is left beside the ledger"):
        assert os.listdir(os.path.dirname(path)) == ["ledger.md"]


def test_the_first_item_makes_the_ledger_and_two_chats_racing_on_a_missing_ledger_both_keep_their_line(home):
    with given("hub is installed, and HUB and WEB run in a project that has no ledger yet"):
        home.install()
        hub, web = chat_in(home, "HUB"), chat_in(home, "WEB")
        path = os.path.join(project_folder(home), "ledger.md")
        assert not os.path.exists(path)
    with and_("every chat's start text says the first append makes the ledger"):
        assert "the first append makes it when the project has none yet" in start_text(home)
    with when("both add their first open item at the same moment, each write taking 300 ms from read to rename"):
        results = at_once(
            lambda: ledger(home, "append", path, "HUB", "2026-12-11 hub first item", "--list", "Open",
                           gap=0.3, session=hub),
            lambda: ledger(home, "append", path, "WEB", "2026-12-11 web first item", "--list", "Open",
                           gap=0.3, session=web))
    text = read(path)
    with then("both writes succeed, and one ledger holds the header once and both lines"):
        assert [result.returncode for result in results] == [0, 0], [result.stderr for result in results]
        assert text.startswith(HEADER) and text.count("# Ledger") == 1
        assert "### Open\n- 2026-12-11 hub first item\n" in text
        assert "### Open\n- 2026-12-11 web first item\n" in text
    with and_("the new ledger is private to the user, and no temp file is left"):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        assert sorted(os.listdir(os.path.dirname(path))) == sorted(["ledger.md", hub + ".jsonl", web + ".jsonl"])
    with when("MUSIC, a later chat in the same project, adds its first item"):
        later = ledger(home, "append", path, "MUSIC", "2026-12-11 music first item", session=chat_in(home, "MUSIC"))
    with then("its section goes at the end of the same ledger, after one blank line"):
        assert later.returncode == 0, later.stderr
        assert read(path) == text + "\n## MUSIC\n- 2026-12-11 music first item\n"


def test_a_chat_makes_no_ledger_in_another_project_by_any_path_and_remove_never_makes_one(home):
    with given("hub is installed, HUB runs in the demo project, and OTHER runs in another project, neither has a ledger"):
        home.install()
        hub = chat_in(home, "HUB")
        chat_in(home, "OTHER", "-work-other")
        own = os.path.join(project_folder(home), "ledger.md")
        other = os.path.join(project_folder(home, "-work-other"), "ledger.md")
        made = os.path.join(project_folder(home, "-work-new"), "ledger.md")
    with when("HUB appends to the other project's missing ledger, by its path and by a ../ path from its own folder"):
        plain = ledger(home, "append", other, "HUB", "x", session=hub)
        climbed = ledger(home, "append", os.path.join(project_folder(home), "..", "-work-other", "ledger.md"),
                         "HUB", "x", session=hub)
    with then("both are refused, and the refusal names the one ledger HUB may make"):
        for refused in (plain, climbed):
            assert refused.returncode == 1
            assert refused.stderr.strip() == (f"There is no ledger at {other}, so nothing was written. This step "
                                              f"makes a new ledger only for this chat's own project, at {own}.")
    with when("HUB appends to a project folder that does not exist"):
        new = ledger(home, "append", made, "HUB", "x", session=hub)
    with then("it is refused, and the folder is not made"):
        assert new.returncode == 1 and not os.path.exists(os.path.dirname(made))
    with when("HUB's own ledger name is a link that points at the other project's missing ledger"):
        os.symlink(other, own)
        linked = ledger(home, "append", own, "HUB", "x", session=hub)
        os.unlink(own)
    with then("it is refused too, because the write would land in the other project"):
        assert linked.returncode == 1 and f"There is no ledger at {other}" in linked.stderr
    with when("a step runs with no chat it can find, on HUB's own ledger path"):
        no_chat = ledger(home, "append", own, "HUB", "x")
    with then("it is refused, because only a known chat's own project gets a new ledger"):
        assert no_chat.returncode == 1
        assert "it could not find that chat" in no_chat.stderr
    with when("HUB removes a line from its own missing ledger"):
        removed = ledger(home, "remove", own, "- x", session=hub)
    with then("it is refused, and remove makes no ledger"):
        assert removed.returncode == 1 and removed.stderr.strip() == f"There is no ledger at {own}, so nothing was written."
    with and_("no ledger was made anywhere"):
        assert not os.path.exists(own) and not os.path.exists(other)


def test_a_chat_adds_a_note_a_plain_line_a_table_row_and_a_finding_in_the_right_places(home):
    with given("hub is installed, and every chat's start text names the two ledger steps"):
        home.install()
        step = "python3 -I " + os.path.join(home.plugin, "lib", "hub_switch.py")
        assert f'{step} ledger append <ledger file> "<section>" "<line>"' in start_text(home)
        assert f'{step} ledger remove <ledger file> "<line>"' in start_text(home)
        path = project_ledger(home)
    with when("MUSIC adds a note to a list its section does not have yet"):
        done = ledger(home, "append", path, "MUSIC", "2026-12-11 rekordbox closed before reads",
                      "--list", "Notes for agents")
    with then("the list is added at the end of the section, before the blank line, and the step says where"):
        assert "### Notes for agents\n- 2026-12-11 rekordbox closed before reads\n\n## Findings" in read(path)
        assert done.stdout.strip() == f"Added to MUSIC / Notes for agents in {path}."
    with when("HUB adds a line with no list, which has its own bullet and a non-ASCII word"):
        ledger(home, "append", path, "HUB", "- 2026-12-11 a line with no list, ünïcode")
    with then("it goes before the section's first list, and keeps its one bullet"):
        assert "## HUB\n- 2026-12-11 a line with no list, ünïcode\n### Open" in read(path)
    with when("a table row goes to Topic owners, and a finding to Findings"):
        ledger(home, "append", path, "Topic owners", "| music | MUSIC |")
        ledger(home, "append", path, "Findings", "2026-12-11 a second finding")
    with then("the row stays a row under the last one, and the finding ends the file"):
        assert "| hub | HUB |\n| music | MUSIC |\n" in read(path)
        assert read(path).rstrip("\n").endswith("\n- 2026-12-11 a finding.\n- 2026-12-11 a second finding")
    with when("a chat adds to a section the ledger does not have, in a ledger with no Findings"):
        other = project_ledger(home, "-work-other")
        with open(other, "w", encoding="utf-8") as handle:
            handle.write("# Ledger\n\n## HUB\n- 2026-12-11 one.\n\n")
        ledger(home, "append", other, "CAREER", "2026-12-11 first career line")
    with then("the new section goes at the end, after one blank line"):
        assert read(other) == "# Ledger\n\n## HUB\n- 2026-12-11 one.\n\n## CAREER\n- 2026-12-11 first career line\n\n"


def test_a_chat_removes_finished_lines_and_a_line_not_there_exactly_once_changes_nothing(home):
    with given("hub is installed with a ledger"):
        home.install()
        path = project_ledger(home)
    with when("a chat removes two finished items in one call"):
        done = ledger(home, "remove", path, "- 2026-12-11 hub item.", "- 2026-12-11 music item.")
    with then("both lines are gone and the rest stays"):
        assert done.returncode == 0, done.stderr
        assert "hub item" not in read(path) and "music item" not in read(path) and "hub note" in read(path)
    with given("the same line now sits in two sections"):
        ledger(home, "append", path, "MUSIC", "2026-12-11 dup", "--list", "Open")
        ledger(home, "append", path, "HUB", "2026-12-11 dup", "--list", "Open")
        before = read(path)
    with when("a chat removes a line that is there once and the line that is there twice, in one call"):
        refused = ledger(home, "remove", path, "- 2026-12-11 hub note.", "- 2026-12-11 dup")
    with then("the call is refused, says why, and the first remove did not happen either"):
        assert refused.returncode == 1
        assert refused.stderr.strip() == ('2 lines read exactly "- 2026-12-11 dup", so nothing was removed. '
                                          "Each line you remove must be in the ledger exactly once.")
        assert read(path) == before
    with when("a chat removes a line that is not there"):
        refused = ledger(home, "remove", path, "- not there")
    with then("it is refused, and the ledger is unchanged"):
        assert refused.returncode == 1 and refused.stderr.startswith('0 lines read exactly "- not there"')
        assert read(path) == before


def test_bad_calls_are_refused_and_change_nothing(home):
    with given("hub is installed with a ledger the owner keeps private"):
        home.install()
        path = project_ledger(home)
        os.chmod(path, 0o600)
        before = read(path)
    with when("a chat sends an empty line, an empty list name, or a line with a line break"):
        empty = ledger(home, "append", path, "HUB", "   ")
        no_list = ledger(home, "append", path, "HUB", "x", "--list", " ")
        two_lines = ledger(home, "append", path, "HUB", "two\nlines")
        remove_two = ledger(home, "remove", path, "two\nlines")
    with then("each is refused with its reason, and the ledger is unchanged"):
        assert [empty.returncode, no_list.returncode, two_lines.returncode, remove_two.returncode] == [1, 1, 1, 1]
        assert "need some text" in empty.stderr and "need some text" in no_list.stderr
        assert "no line break" in two_lines.stderr and "no line break" in remove_two.stderr
        assert read(path) == before
    with when("a chat names a folder as the ledger, or leaves out the line"):
        folder = ledger(home, "append", os.path.dirname(path), "HUB", "x")
        short = ledger(home, "append", path, "HUB")
    with then("the folder is refused, the short call shows how to call the step, and nothing changes"):
        assert folder.returncode == 1 and "There is no ledger at" in folder.stderr
        assert short.returncode == 2 and "usage: ledger append" in short.stderr
        assert read(path) == before
    with when("a good line goes in"):
        ledger(home, "append", path, "HUB", "keeps mode")
    with then("the ledger keeps its private mode"):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    with when("the user turns the coordinator off"):
        home.step("off", "coordinator")
        off = ledger(home, "append", path, "HUB", "while off")
    with then("the step does not run and says how to turn it back on"):
        assert off.returncode == 1 and "coordinator is off" in off.stderr
        assert "while off" not in read(path)

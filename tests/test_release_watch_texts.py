"""The texts for restart's release watch.

When a newer Claude Code is on disk while older chats still run, the watch
leaves the user one note, a line for the coordinator or for every running
chat, and a desktop notification. hub doctor says which install it reads, or
why it stays off. These scenarios pin what each line says, so the words can be
reviewed before the logic.
"""
import os
import re

from conftest import DASH, PLUGIN
from steps import and_, given, then, when

TEXT = os.path.join(PLUGIN, "parts", "restart", "text")
VALUES = {"version": "2.1.346", "count": 3, "shape": "cask", "name": "claude-code@latest", "seen": "2.1.345",
          "why": "claude is not on PATH"}
NOTICES = {
    "release_note_title.md": "Claude Code 2.1.346 is installed",
    "release_note_body_one.md": ('One running chat still uses an older Claude Code. Say "restart all chats" to move '
                                 'it to 2.1.346.'),
    "release_note_body_many.md": ('3 running chats still use an older Claude Code. Say "restart all chats" to move '
                                  'them to 2.1.346.'),
    "release_notice_one.md": ("Claude Code 2.1.346 is installed, but one running chat still uses an older version. "
                              'Tell the user once in your next reply, and say that "restart all chats" moves it to '
                              "the new version."),
    "release_notice_many.md": ("Claude Code 2.1.346 is installed, but 3 running chats still use an older version. "
                               'Tell the user once in your next reply, and say that "restart all chats" moves them '
                               "to the new version."),
}
# While a coordinator runs, the restart is a step it takes itself, so these name the restart skill and its run
# option instead of the words the user would say.
REFUSED = "If the restart is refused, tell the user in one line and do not try it another way."
COORDINATOR_STEPS = (" Moving {} is a step you take yourself, so do not ask the user. At your next safe point, "
                     "restart all chats with the restart skill, and pass `--not-ordered` to its run. Each other chat "
                     "that could lose something is asked for ready or hold first, and is stopped only after its "
                     "ready. With `--not-ordered` the run never ends a turn of yours, and it stops you only after a "
                     "finished turn. If it holds you instead, a notice tells you why. Then tell the user in one line "
                     "which chats moved and which were held. " + REFUSED)
COORDINATOR = {
    "release_note_body_coordinator_one.md": ("One running chat still uses an older Claude Code. hub restarts it on "
                                             "2.1.346 at a safe point."),
    "release_note_body_coordinator_many.md": ("3 running chats still use an older Claude Code. hub restarts them on "
                                              "2.1.346 at a safe point."),
    "release_notice_coordinator_one.md": ("Claude Code 2.1.346 is installed, but one running chat still uses an older "
                                          "version." + COORDINATOR_STEPS.format("it")),
    "release_notice_coordinator_many.md": ("Claude Code 2.1.346 is installed, but 3 running chats still use an older "
                                           "version." + COORDINATOR_STEPS.format("them")),
}
# While the check moves the topic chats by itself, the coordinator restarts only itself, and only when it is older.
SELF = {
    "release_notice_coordinator_self.md": ("Claude Code 2.1.346 is installed, and this chat still uses an older "
                                           "version. The other chats move by themselves. At your next safe point, "
                                           "restart this chat alone with the restart skill, and start its run with "
                                           "`--not-ordered`, without asking the user first. Then tell the user in one "
                                           "line that this chat moved to 2.1.346. " + REFUSED),
}
DOCTOR = {
    "release_doctor.md": ("Claude Code 2.1.346 is on disk, from the cask install claude-code@latest. The release "
                          "watch last saw 2.1.345."),
    "release_doctor_first.md": ("Claude Code 2.1.346 is on disk, from the cask install claude-code@latest. The "
                                "release watch has not seen a version yet."),
    "release_doctor_no_key.md": ("Claude Code does not upgrade this Homebrew install by itself, because "
                                 "CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE is not 1. A new version comes only with a "
                                 "restart round. brew_update sets the key."),
    "release_doctor_off.md": "claude is not on PATH, so the release watch stays off.",
}
FIELDS = {
    "release_note_title.md": ["version"], "release_note_body_one.md": ["version"],
    "release_note_body_many.md": ["count", "version"], "release_notice_one.md": ["version"],
    "release_notice_many.md": ["version", "count"], "release_doctor.md": ["version", "shape", "name", "seen"],
    "release_doctor_first.md": ["version", "shape", "name"], "release_doctor_no_key.md": [],
    "release_doctor_off.md": ["why"], "release_note_body_coordinator_one.md": ["version"],
    "release_note_body_coordinator_many.md": ["count", "version"], "release_notice_coordinator_one.md": ["version"],
    "release_notice_coordinator_many.md": ["version", "count"],
    "release_notice_coordinator_self.md": ["version", "version"],
}
# The title is a notification heading, so it alone ends without a period.
NO_PERIOD = ("release_note_title.md",)
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")


def read(name):
    with open(os.path.join(TEXT, name), encoding="utf-8") as handle:
        return handle.read()


def fill(name):
    """As release_watch.py's text() fills a line: one line, single spaces, values put in."""
    return " ".join(read(name).split()).format(**VALUES)


def reads_cleanly(name, line):
    ending = not line.endswith(".") if name in NO_PERIOD else line.endswith(".")
    return "  " not in line and ".." not in line and ending


def test_a_new_release_tells_the_user_once_and_counts_one_chat_or_many_in_plain_words():
    with given("the note title and body, and the line the coordinator or each running chat shows"):
        lines = {name: read(name) for name in NOTICES}
    with then("each is one line that fills in only what the logic knows"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with and_("one older chat reads as one chat, with no number, and more read as a number of chats"):
        assert lines["release_note_body_one.md"].startswith("One running chat still uses")
        assert lines["release_note_body_many.md"].startswith("{count} running chats still use")
        assert "one running chat still uses" in lines["release_notice_one.md"]
        assert "{count} running chats still use" in lines["release_notice_many.md"]
    with and_("every body and line names the exact words that restart the chats"):
        for name in NOTICES:
            if name != "release_note_title.md":
                assert '"restart all chats"' in lines[name], name
    with and_("the chat line asks for one mention only, so the user is not told twice"):
        for name in ("release_notice_one.md", "release_notice_many.md"):
            assert "Tell the user once in your next reply" in lines[name], name
    with when("each is filled in"):
        filled = {name: fill(name) for name in NOTICES}
    with then("each reads cleanly, and they read as the agreed lines"):
        assert all(reads_cleanly(name, line) for name, line in filled.items())
        assert filled == NOTICES


def test_with_a_coordinator_the_release_hands_it_the_restart_and_asks_the_user_for_nothing():
    with given("the note body and the line for a coordinator, for one older chat and for more"):
        lines = {name: read(name) for name in COORDINATOR}
    with then("each is one line that fills in only what the logic knows"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with and_("none hands the user the words that restart the chats"):
        for name, line in lines.items():
            assert "restart all chats\"" not in line and "Say " not in line, name
    with and_("the line names the restart skill, the run option and what to do when the restart is refused"):
        for name in ("release_notice_coordinator_one.md", "release_notice_coordinator_many.md"):
            assert "the restart skill" in lines[name] and "`--not-ordered`" in lines[name], name
            assert lines[name].strip().endswith(REFUSED), name
    with when("each is filled in"):
        filled = {name: fill(name) for name in COORDINATOR}
    with then("each reads cleanly, and they read as the agreed lines"):
        assert all(reads_cleanly(name, line) for name, line in filled.items())
        assert filled == COORDINATOR


def test_an_older_coordinator_restarts_only_itself_while_the_other_chats_move_by_themselves():
    with given("the coordinator's line for when it is among the older chats"):
        lines = {name: read(name) for name in SELF}
    with then("it is one line that fills in only the version"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with and_("it asks the user for nothing and hands the coordinator a restart of itself alone"):
        for name, line in lines.items():
            assert "restart all chats" not in line and "Say " not in line, name
            assert "restart this chat alone with the restart skill" in line and "`--not-ordered`" in line, name
            assert line.strip().endswith(REFUSED), name
    with when("it is filled in"):
        filled = {name: fill(name) for name in SELF}
    with then("it reads cleanly, as the agreed line"):
        assert all(reads_cleanly(name, line) for name, line in filled.items())
        assert filled == SELF


def test_the_doctor_says_which_install_the_watch_reads_or_why_it_stays_off():
    with given("the doctor lines for the install, the missing key and a watch that stays off"):
        lines = {name: read(name) for name in DOCTOR}
    with then("each is one line that fills in only what the logic knows"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with and_("the missing key line names the exact key and the part that sets it"):
        assert "CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE is not 1" in lines["release_doctor_no_key.md"]
        assert lines["release_doctor_no_key.md"].strip().endswith("brew_update sets the key.")
    with when("each is filled in"):
        filled = {name: fill(name) for name in DOCTOR}
    with then("each reads cleanly, and they read as the agreed lines"):
        assert all(reads_cleanly(name, line) for name, line in filled.items())
        assert filled == DOCTOR


def test_no_release_watch_text_has_a_dash_a_private_path_or_a_chat_name():
    for name in FIELDS:
        line = read(name)
        with then(f"{name} has no em dash and no home or temp folder path, so a push of it passes the scan"):
            assert DASH not in line and not PRIVATE_PATH.search(line)
        with and_(f"{name} names no chat, so the coordinator's name comes from the user's settings"):
            assert "HUB" not in line and "SETUP" not in line

"""Slice 10: what hub doctor says about the chat parts.

For each of the coordinator, chat_names, live_notes and restart that is on,
the doctor says whether the chat listing it reads works.
When the restart looks for tmux panes, it asks a private tmux server that
does not run, so no test reads the user's own panes.
"""
import os

import pytest

from chats import Chats
from steps import and_, given, then, when

PARTS = ["chat_names", "coordinator", "live_notes", "restart"]


@pytest.fixture
def chats(home):
    home.env["HUB_TMUX_SERVER"] = f"zztest{os.getpid()}none"
    chats = Chats(home)
    yield chats
    chats.close()


def doctor(home):
    return home.step("doctor").stdout.splitlines()


def lines_about(lines, part):
    return [line for line in lines if line.split(": ", 2)[1:2] == [part]]


def every_part_on(home):
    for part in PARTS:
        home.step("on", part)
    home.step("set", "coordinator.name", "LOBBY")


def test_the_doctor_names_each_chat_part_and_whether_the_listing_works(home, chats):
    with given("hub is installed with the chat parts at their defaults, where only the coordinator is on, and no "
               "chat runs"):
        home.install()
        chats.set_listing([])
    with then("the doctor says nothing about the parts that are off"):
        lines = doctor(home)
        assert all(not lines_about(lines, part) for part in PARTS if part != "coordinator")
    with and_("its one note on the coordinator says that no chat named HUB runs now"):
        assert len(lines_about(lines, "coordinator")) == 1
        assert "no chat named HUB runs now" in lines_about(lines, "coordinator")[0]
    with given("the coordinator, chat_names, live_notes and restart are on, and the listing shows a live LOBBY"):
        every_part_on(home)
        chats.set_listing([chats.row("LOBBY", pid=os.getpid()), chats.row("WEB", pid=os.getpid())])
    with when("the user runs hub doctor"):
        lines = doctor(home)
    with then("each part has one note, and the coordinator's names LOBBY as running"):
        for part in PARTS:
            assert len(lines_about(lines, part)) == 1, (part, lines)
            assert lines_about(lines, part)[0].startswith("note: ")
        assert "LOBBY" in lines_about(lines, "coordinator")[0]
        assert "runs now" in lines_about(lines, "coordinator")[0]
        assert "listing works" in lines_about(lines, "chat_names")[0]
        assert "{transcript_folder}/{session}/live_notes.md" in lines_about(lines, "live_notes")[0]
        assert "listing works" in lines_about(lines, "restart")[0]
    with when("no chat named LOBBY runs"):
        chats.set_listing([chats.row("WEB", pid=os.getpid())])
        coordinator = lines_about(doctor(home), "coordinator")[0]
    with then("the coordinator's note says so"):
        assert "no chat named LOBBY runs now" in coordinator
    with when("the listing exits with an error"):
        chats.set_listing([], exit_code=3)
        lines = doctor(home)
    with then("the coordinator, chat_names and restart lines are warnings that name the failed listing and its exit code"):
        for part in ("coordinator", "chat_names", "restart"):
            line = lines_about(lines, part)[0]
            assert line.startswith("warning: ") and "claude agents --json" in line and "exited with 3" in line
    with and_("the doctor's own check leaves the hooks' doctor log alone"):
        assert chats.doctor_log() == []
    with when("the user typed in LOBBY, so the hooks wake, and a hook logged a failed listing"):
        chats.set_listing([chats.row("LOBBY", pid=os.getpid())])
        chats.send("LOBBY", "UserPromptSubmit", prompt="carry on", session_title="LOBBY")
        chats.set_listing([], exit_code=3)
        chats.send("API", "UserPromptSubmit", prompt="carry on")
        logged = chats.doctor_log()
        lines = doctor(home)
    with then("the doctor names the log, how many lines it has, and the last one"):
        assert len(logged) == 1
        log_lines = [line for line in lines if "doctor.log" in line]
        assert len(log_lines) == 1 and "1 line" in log_lines[0] and logged[0] in log_lines[0]

"""The in-place resume of an interactive chat: no orphaned shell left in its tab.

A restart resumes an interactive chat in place: after /exit its tab drops to a
shell, and the resume command is typed back into that same tab. Anything that
fails between the two used to leave the tab at a bare shell, neither resumed
nor closed. This slice covers the fix:

- the resume is typed only once the tab is at an idle shell prompt, never while
  it is still printing the exit line;
- after an upgrade the wait for the chat to come back is doubled, since the
  first launch of a freshly upgraded binary is slow;
- a resume that does not come back is typed once more before it is given up;
- a resume that still does not come back has its tab closed the safe way, so
  the outcome is always one of two, resumed or closed, and never a dead shell;
- a tab is closed only when nothing is launching in it, so a slow cold-start
  resume is never closed as if it were an orphan.

The heavy scenario drives the real restart against the terminal fakes from
test_restart.py. The focused checks drive the resume path directly with a stub
terminal and scripted screen states and process rows, so the timing is exact.
"""
import argparse
import importlib.util
import os

import pytest

from chats import SESSIONS
from conftest import PLUGIN
from steps import and_, given, then, when
from test_restart import REAL_TMUX, World, run_log, wait_for  # noqa: F401

RESTART_FILE = os.path.join(PLUGIN, "parts", "restart", "restart.py")
IDLE = f"chat WEB\n\n{'-' * 30}\n❯ \n{'-' * 30}\n? for shortcuts\n"
BUSY = f"chat WEB\n\n{'-' * 30}\n❯ \n{'-' * 30}\n✻ Working (esc to interrupt)\n"


def load():
    spec = importlib.util.spec_from_file_location("restart_resume_under_test", RESTART_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# the heavy scenario, against the real terminal fakes

@pytest.fixture
def world(home, tmp_path):
    made = World(home, tmp_path)
    yield made
    made.close()


def closes(world):
    return [call for call in world.osascript_calls() if "close each_session" in call]


def test_a_non_caller_chats_failed_resume_closes_its_tab_so_no_bare_shell_is_left(world):
    with given("WEB runs in tmux and DOCS in an iTerm tab, DOCS's resume will fail, and both answered ready"):
        world.home.env.update(HUB_RESTART_RESUME_WAIT="2", HUB_RESTART_RESUME_IDLE_WAIT="3",
                              HUB_RESTART_CLOSE_SETTLE="0.5")
        world.start("WEB", "tmux")
        world.start("DOCS", "iterm")
        world.status("DOCS", "", ".resume-fails")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
    with when("the restart runs"):
        started, report, results = world.run_to_end("--wait", "0.1")
    with then("WEB comes back"):
        assert results["WEB"] == "back"
    with and_("the resume was typed into DOCS twice, the first try and the one retry"):
        failed = [line for line in world.events(started) if line["event"] == "resume-failed"
                  and line["name"] == "DOCS"]
        assert len(failed) == 2
    with and_("DOCS is named NOT BACK with its by-hand resume command, and its tab was closed"):
        assert results["DOCS"].startswith("NOT BACK") and "--resume " + SESSIONS["DOCS"] in results["DOCS"]
        assert "its tab was closed after the resume did not bring it back" in results["DOCS"]
        assert "- DOCS (interactive): NOT BACK" in report
    with and_("DOCS's iTerm tab is gone, closed by its own id, and no bare shell is left"):
        assert not world.tab_open("DOCS")
        [close] = closes(world)
        assert 'if id of each_session is "ITERM-DOCS"' in close


# the focused checks, with a stub terminal and scripted screens and rows

class StubTerminal:
    """Records type_into and close calls and hands back scripted screens."""

    def __init__(self, screens=IDLE):
        self.screens = screens  # a string, or a zero-argument callable returning one
        self.typed = []
        self.closed = []
        self.calls = []  # "screen", "type" or "close", in the order they came

    def screen(self, _location):
        self.calls.append("screen")
        return self.screens() if callable(self.screens) else self.screens

    def type_into(self, _location, text, enter=True):
        self.calls.append("type")
        self.typed.append(text)
        return True

    def close(self, location, tty):
        self.calls.append("close")
        self.closed.append((location, tty))
        return True


def a_row(**extra):
    row = {"name": "WEB", "session": SESSIONS["WEB"], "pid": 111, "kind": "interactive",
           "location": {"kind": "tmux", "pane": "%1"}, "tty": "ttys001", "flags": [], "caller": False}
    row.update(extra)
    return row


def make_run(monkeypatch, tmp_path, *, terminal=None, row_now, upgrade=False, other=None, front=None, job=None):
    """A Run with the resume path's neighbours stubbed, so only the code under test runs."""
    restart = load()
    monkeypatch.setattr(restart, "POLL", 0.01)
    monkeypatch.setattr(restart, "RESUME_WAIT", 0.1)
    monkeypatch.setattr(restart, "RESUME_IDLE_WAIT", 1)
    monkeypatch.setattr(restart, "CLOSE_SETTLE", 0.1)
    monkeypatch.setattr(restart, "terminal", terminal or StubTerminal())
    monkeypatch.setattr(restart, "resume_command", lambda row, prompt=None: "claude --resume " + row["session"])
    monkeypatch.setattr(restart, "other_chat_in_tab", other if callable(other) else (lambda row: other))
    monkeypatch.setattr(restart, "program_in_front", front if callable(front) else (lambda row: front))
    monkeypatch.setattr(restart, "shell_job_in_tab", lambda row: job)
    run = restart.Run(argparse.Namespace(upgrade=upgrade, shutdown=False), str(tmp_path), {})
    run.prompt = lambda row, note: "the resume prompt"
    run.row_now = row_now
    run.where_now = lambda row: row["location"]
    return restart, run


def test_the_upgrade_resume_wait_is_double_the_normal_one(monkeypatch, tmp_path):
    with given("the normal resume wait"):
        _restart, plain = make_run(monkeypatch, tmp_path, row_now=lambda row: None, upgrade=False)
        _restart2, upgrading = make_run(monkeypatch, tmp_path, row_now=lambda row: None, upgrade=True)
    with then("a plain round waits the normal time, and an upgrade round waits double it"):
        assert plain.resume_wait() == 0.1
        assert upgrading.resume_wait() == 0.2


def test_the_resume_is_typed_only_once_the_tab_is_at_an_idle_prompt(monkeypatch, tmp_path):
    with given("a tab that is still printing the exit line for its first few reads, then reaches an idle prompt"):
        reads = {"count": 0}

        def screen():
            reads["count"] += 1
            return BUSY if reads["count"] <= 3 else IDLE

        terminal = StubTerminal(screens=screen)
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 222, "name": "WEB"})
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("the resume is typed once, only after the busy screens were read and an idle prompt was seen"):
        assert result == "back"
        assert terminal.typed == ["claude --resume " + SESSIONS["WEB"]]
        before_type = terminal.calls[:terminal.calls.index("type")]
        assert before_type.count("screen") >= 3


def test_a_resume_that_misses_the_first_time_is_typed_once_more_and_comes_back(monkeypatch, tmp_path):
    with given("a chat whose new process shows only after the resume has been typed a second time"):
        terminal = StubTerminal()

        def row_now(row):
            return {"pid": 222, "name": "WEB"} if len(terminal.typed) >= 2 else {"pid": 111, "name": "WEB"}

        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=row_now)
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("the resume is typed twice and the chat comes back, with no tab closed"):
        assert result == "back"
        assert terminal.typed == ["claude --resume " + SESSIONS["WEB"]] * 2
        assert terminal.closed == []


def test_a_resume_that_never_comes_back_closes_the_tab_the_safe_way(monkeypatch, tmp_path):
    with given("a chat whose resume never confirms a new process, with a bare shell and nothing launching"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "WEB"})
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("it is named NOT BACK with its command, the retry was made, and its tab was closed"):
        assert result.startswith("NOT BACK") and "--resume " + SESSIONS["WEB"] in result
        assert terminal.typed == ["claude --resume " + SESSIONS["WEB"]] * 2
        assert "its tab was closed after the resume did not bring it back" in result
        assert terminal.closed == [({"kind": "tmux", "pane": "%1"}, "ttys001")]


def test_a_slow_cold_start_resume_is_not_closed_as_an_orphan(monkeypatch, tmp_path):
    with given("a resume that was typed but has not confirmed, while a claude is starting in the tab"):
        terminal = StubTerminal()
        # No other chat is in the tab when the resume is typed; a claude shows up only once it starts to launch.
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "WEB"},
                                other=lambda row: {"title": "pid 999", "session": ""} if len(terminal.typed) >= 2
                                else None)
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("it is named NOT BACK but its tab is left open, since a chat may still be coming up in it"):
        assert result.startswith("NOT BACK")
        assert "a chat may still be coming up in it" in result
        assert terminal.closed == []


def test_a_tab_with_another_program_in_front_is_left_open_after_a_failed_resume(monkeypatch, tmp_path):
    with given("a resume that never confirms, with a program other than a shell running in front in the tab"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "WEB"},
                                front=["/usr/bin/vim", "notes.txt"])
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("its tab is left open, named with the program that runs in front, and no close was sent"):
        assert result.startswith("NOT BACK")
        assert "vim runs in front in it" in result
        assert terminal.closed == []


def test_the_calling_chats_failed_resume_never_closes_its_tab(monkeypatch, tmp_path):
    with given("the calling chat, whose resume never confirms a new process"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "HUB"})
    with when("the calling chat's resume is given up"):
        result = run.resume_failed(a_row(name="HUB", session=SESSIONS["HUB"], caller=True), "it did not come back")
    with then("it is named NOT BACK and its tab is left open, since its shell may be in use"):
        assert result.startswith("NOT BACK")
        assert "its tab was closed" not in result
        assert terminal.closed == []

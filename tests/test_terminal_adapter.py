"""Slice 10: the terminal adapter.

It tells which terminal a chat runs in, finds that chat's tmux pane or iTerm
tab from the tty in its session record, and types a command there, as a
restart does to resume a chat. tmux is real, on a private server that the
test starts and ends. iTerm is reached through osascript, which is the
recording fake in tests/fakes/os_tools.py, because driving the real app is
unsafe. A fake tmux that says no server runs stands in wherever a scenario
must not reach a tmux server.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import time

import pytest

from conftest import PLUGIN, REPO
from steps import and_, given, then, when
from tmux_servers import server_name

sys.path.insert(0, os.path.join(PLUGIN, "lib"))
from hub import sessions  # noqa: E402
from hub.adapters import terminal  # noqa: E402

FAKE = os.path.join(REPO, "tests", "fakes", "os_tools.py")
REAL_TMUX = shutil.which("tmux")


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    """Recording osascript first on PATH; real_tmux=False also puts the fake tmux there."""
    tools, folder = tmp_path / "fake-tools", tmp_path / "fake-bin"
    tools.mkdir()
    folder.mkdir()
    monkeypatch.setenv("HUB_FAKE_TOOLS", str(tools))
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")

    def add(*names):
        for name in names:
            shutil.copy(FAKE, folder / name)
            os.chmod(folder / name, 0o755)

    def calls(tool):
        path = tools / "calls.jsonl"
        if not path.exists():
            return []
        return [entry for entry in map(json.loads, path.read_text().splitlines()) if entry["tool"] == tool]

    def iterm(rows):
        (tools / "iterm.json").write_text(json.dumps(rows))

    add("osascript")
    return {"add": add, "calls": calls, "iterm": iterm}


@pytest.fixture
def tmux_server():
    if REAL_TMUX is None:
        pytest.fail("tmux is missing; the test image and macOS CI both install it")
    name = server_name("t")
    yield name
    subprocess.run([REAL_TMUX, "-L", name, "kill-server"], capture_output=True)


def tmux(server, *args):
    return subprocess.run([REAL_TMUX, "-L", server, *args], capture_output=True, text=True, check=True).stdout.strip()


def test_the_terminal_is_tmux_inside_any_app_then_iterm_then_plain():
    with then("TMUX set means tmux, even inside iTerm, because the pane is what a restart reopens"):
        assert terminal.detect({"TMUX": "/tmp/tmux-1/default,1,0", "TERM_PROGRAM": "iTerm.app"}) == "tmux"
    with and_("iTerm alone is iterm, and anything else is plain"):
        assert terminal.detect({"TERM_PROGRAM": "iTerm.app"}) == "iterm"
        assert terminal.detect({"TERM_PROGRAM": "Apple_Terminal"}) == "plain"
        assert terminal.detect({}) == "plain"


def test_a_chat_in_a_tmux_pane_is_found_by_its_tty_and_gets_the_resume_command(tmp_path, fakes, tmux_server):
    with given("a shell runs in a pane of a private tmux server"):
        tmux(tmux_server, "new-session", "-d", "-x", "100", "-y", "20", "sh")
        pane_pid = int(tmux(tmux_server, "display-message", "-p", "#{pane_pid}"))
    with and_("the chat's session record holds that shell's tty, as sessions.note writes it"):
        record = {"session": "WEB", "pid": pane_pid, "tty": sessions.process_info(pane_pid)["tty"]}
        assert record["tty"]
    with when("the adapter locates the chat"):
        location = terminal.locate(record, tmux_server=tmux_server)
    with then("it names the tmux pane on that server"):
        assert location == {"kind": "tmux", "server": tmux_server, "pane": tmux(tmux_server, "display-message", "-p",
                                                                                 "#{pane_id}")}
    with when("a command with quotes and spaces is typed into it"):
        out = tmp_path / "resumed.txt"
        assert terminal.type_into(location, f"echo 'resumed \"WEB\"' > {out}") is True
    with then("the shell in that pane ran it"):
        deadline = time.time() + 10
        while time.time() < deadline and not out.exists():
            time.sleep(0.05)
        assert out.read_text().strip() == 'resumed "WEB"'
    with and_("focus selects that pane"):
        assert terminal.focus(location) is True
    with and_("iTerm was never asked"):
        assert fakes["calls"]("osascript") == []
    with when("a record has a tty no pane holds"):
        lost = terminal.locate({"session": "DOCS", "tty": "ttys999"}, tmux_server=tmux_server, kinds=("tmux",))
    with then("there is no location"):
        assert lost is None


def test_a_chat_in_an_iterm_tab_is_found_and_typed_into_through_osascript_only(fakes):
    with given("no tmux server runs, and iTerm has two sessions"):
        fakes["add"]("tmux")
        fakes["iterm"]([["A1B2-WEB", "/dev/ttys004"], ["C3D4-DOCS", "/dev/ttys007"]])
    with when("the adapter locates the chat whose record holds ttys007"):
        location = terminal.locate({"session": "DOCS", "tty": "ttys007"})
    with then("it names DOCS's iTerm session"):
        assert location == {"kind": "iterm", "session": "C3D4-DOCS"}
    with when("the resume command is typed there, with a quote and a backslash in it"):
        assert terminal.type_into(location, 'claude --resume "DOCS" --name D\\x') is True
    with then("osascript got one script that writes the escaped text to that session only"):
        script = " ".join(fakes["calls"]("osascript")[-1]["args"])
        assert 'if id of each_session is "C3D4-DOCS" then' in script
        assert 'write text "claude --resume \\"DOCS\\" --name D\\\\x"' in script
    with when("focus is asked for"):
        assert terminal.focus(location) is True
    with then("the script selects that session"):
        assert "select" in " ".join(fakes["calls"]("osascript")[-1]["args"])


def test_an_iterm_tab_is_found_from_the_lines_iterm_really_prints(fakes, tmp_path):
    tools = tmp_path / "fake-tools"
    docs = {"session": "DOCS", "tty": "ttys007"}
    with given("no tmux server runs, and iTerm has two sessions"):
        fakes["add"]("tmux")
        fakes["iterm"]([["A1B2-WEB", "/dev/ttys004"], ["C3D4-DOCS", "/dev/ttys007"]])
    with when("the adapter asks iTerm for its sessions"):
        location = terminal.locate(docs)
    with then("the script joins id and tty with a sign iTerm prints as it is, and DOCS is found"):
        script = fakes["calls"]("osascript")[-1]["args"][-1]
        assert '(id of each_session) & "|" & (tty of each_session)' in script
        assert location == {"kind": "iterm", "session": "C3D4-DOCS"}
    with when("iTerm prints the lines an older script got, where the word tab stands between id and tty"):
        (tools / "iterm-output.txt").write_text("A1B2-WEBtab/dev/ttys004\nC3D4-DOCStab/dev/ttys007\n")
    with then("no line can be split, so nothing is found and nothing wrong is matched"):
        assert terminal.locate(docs, kinds=("iterm",)) is None
    with when("iTerm prints the lines the script gets now"):
        (tools / "iterm-output.txt").write_text("A1B2-WEB|/dev/ttys004\nC3D4-DOCS|/dev/ttys007\n")
    with then("DOCS is found"):
        assert terminal.locate(docs, kinds=("iterm",)) == {"kind": "iterm", "session": "C3D4-DOCS"}
    with and_("a line split by a real tab character is read too"):
        (tools / "iterm-output.txt").write_text("A1B2-WEB\t/dev/ttys004\nC3D4-DOCS\t/dev/ttys007\n")
        assert terminal.locate(docs, kinds=("iterm",)) == {"kind": "iterm", "session": "C3D4-DOCS"}
    with when("osascript fails, as when iTerm is not installed"):
        (tools / "iterm-output.txt").unlink()
        (tools / "osascript-error.txt").write_text("execution error: Can't get application \"iTerm2\". (-2700)")
    with then("there is no location"):
        assert terminal.locate(docs, kinds=("iterm",)) is None
    with and_("an error that says iTerm is missing or that macOS refused the look is an answer, and only a timeout "
              "is not"):
        for error, answered in (("Can't get application \"iTerm2\". (-1728)", True),
                                ("Can't get application \"iTerm2\". (-10814)", True),
                                ("Not authorized to send Apple events to iTerm2. (-1743)", True),
                                ("iTerm2 got an error: AppleEvent timed out. (-1712)", False)):
            (tools / "osascript-error.txt").write_text(f"execution error: {error}")
            assert terminal.find(docs, kinds=("iterm",)) == (None, answered), error


def test_a_new_tmux_window_opens_next_to_a_pane_and_gets_the_line_typed(tmux_server):
    with given("a private tmux server whose windows run cat, so a typed line is shown and never run"):
        tmux(tmux_server, "new-session", "-d", "-x", "100", "-y", "20", "cat")
        tmux(tmux_server, "set-option", "-g", "default-command", "cat")
        pane = tmux(tmux_server, "display-message", "-p", "#{pane_id}")
    with when("a tab is opened next to that pane with a line"):
        assert terminal.open_tab({"kind": "tmux", "server": tmux_server, "pane": pane}, "claude --resume WEB") is True
    with then("a second window exists and shows the line"):
        windows = tmux(tmux_server, "list-windows", "-F", "#{window_id}").split()
        assert len(windows) == 2
        deadline = time.time() + 10
        shown = ""
        while time.time() < deadline and "claude --resume WEB" not in shown:
            shown = tmux(tmux_server, "capture-pane", "-p", "-t", windows[-1])
            time.sleep(0.05)
        assert "claude --resume WEB" in shown
    with and_("no location opens nothing"):
        assert terminal.open_tab(None, "claude") is False


def test_a_new_window_whose_shell_reads_one_key_first_still_runs_the_whole_line(tmp_path, tmux_server):
    with given("a private tmux server whose new windows read one key before the shell starts, as a start-up question does"):
        tmux(tmux_server, "new-session", "-d", "-x", "200", "-y", "20", "cat")
        tmux(tmux_server, "set-option", "-g", "default-command",
             "dd bs=1 count=1 >/dev/null 2>&1; exec sh")
        pane = tmux(tmux_server, "display-message", "-p", "#{pane_id}")
        folder, written = tmp_path / "chat folder", tmp_path / "where.txt"
        folder.mkdir()
    with when("a tab is opened with a line that moves to the chat's folder and writes where it runs"):
        line = f"cd {shlex.quote(str(folder))} && pwd > {shlex.quote(str(written))}"
        assert terminal.open_tab({"kind": "tmux", "server": tmux_server, "pane": pane}, line) is True
    with then("the line ran whole, in the chat's folder, and not as d instead of cd"):
        deadline = time.time() + 10
        while time.time() < deadline and not written.exists():
            time.sleep(0.05)
        assert written.read_text().strip() == str(folder)


def test_a_key_typed_into_a_new_iterm_tab_before_the_line_does_not_break_the_line(fakes, tmp_path, tmux_server):
    with given("an iTerm session whose tabs are shells in a private tmux server"):
        tmux(tmux_server, "new-session", "-d", "-x", "200", "-y", "20", "sh")
        tmux(tmux_server, "set-option", "-g", "default-command", "sh")
        pane = tmux(tmux_server, "display-message", "-p", "#{pane_id}")
        fakes["iterm"]([["C3D4-DOCS", "/dev/ttys007", {"tmux": tmux_server, "pane": pane}]])
        folder, written = tmp_path / "chat folder", tmp_path / "where.txt"
        folder.mkdir()
    with and_("the user types u while the new tab is in front, before hub types its line"):
        (tmp_path / "fake-tools" / "stray-keys.txt").write_text("u")
    with when("a tab is opened with a line that moves to the chat's folder and writes where it runs"):
        line = f"cd {shlex.quote(str(folder))} && pwd > {shlex.quote(str(written))}"
        assert terminal.open_tab({"kind": "iterm", "session": "C3D4-DOCS"}, line) is True
    with then("the line ran whole, in the chat's folder, and not as u cd"):
        deadline = time.time() + 10
        while time.time() < deadline and not written.exists():
            time.sleep(0.05)
        new_tab = tmux(tmux_server, "list-windows", "-F", "#{window_id}").split()[-1]
        assert written.exists(), tmux(tmux_server, "capture-pane", "-p", "-t", new_tab)
        assert written.read_text().strip() == str(folder)


def test_a_new_iterm_tab_opens_next_to_a_session_through_osascript(fakes):
    with given("iTerm has one session"):
        fakes["iterm"]([["C3D4-DOCS", "/dev/ttys007"]])
    with when("a tab is opened next to it with a line holding quotes"):
        assert terminal.open_tab({"kind": "iterm", "session": "C3D4-DOCS"}, 'claude --resume "DOCS"') is True
    with then("one script creates the tab in that session's window and returns the new tab's id and tty"):
        made, written = [call["args"][-1] for call in fakes["calls"]("osascript")]
        assert 'if id of each_session is "C3D4-DOCS" then' in made
        assert "create tab with default profile" in made and "write text" not in made
        assert 'return (id of current session of new_tab) & "|" & (tty of current session of new_tab)' in made
    with and_("the next script writes the escaped line into that new tab alone"):
        assert 'if id of each_session is "ITERM-NEW2" then' in written
        assert 'write text ((character id 21) & " claude --resume \\"DOCS\\"")' in written
    with and_("a session iTerm does not have opens nothing"):
        assert terminal.open_tab({"kind": "iterm", "session": "E5F6-GONE"}, "claude") is False


def test_a_new_tab_that_answers_too_late_counts_as_unsure_and_one_that_is_refused_does_not(
        fakes, tmp_path, tmux_server, monkeypatch):
    slow_tmux = tmp_path / "slow-tmux"
    with given("a short time limit, and a tmux that sends the Enter of a typed line and then gives no answer"):
        monkeypatch.setattr(terminal, "TIMEOUT", 1)
        slow_tmux.mkdir()
        (slow_tmux / "tmux").write_text(
            "#!/bin/sh\n"
            f'{shlex.quote(REAL_TMUX)} "$@"\n'
            'case "$*" in *send-keys*Enter) exec sleep 30 ;; esac\n')
        os.chmod(slow_tmux / "tmux", 0o755)
        monkeypatch.setenv("PATH", f"{slow_tmux}{os.pathsep}{os.environ['PATH']}")
        tmux(tmux_server, "new-session", "-d", "-x", "100", "-y", "20", "cat")
        tmux(tmux_server, "set-option", "-g", "default-command", "cat")
        pane = tmux(tmux_server, "display-message", "-p", "#{pane_id}")
    with when("a tmux window is opened next to that pane with a line"):
        opened = terminal.open_tab_result({"kind": "tmux", "server": tmux_server, "pane": pane}, "claude --resume SHED")
    with then("the window holds the line, and hub can not tell whether it ran, so it is unsure"):
        assert opened == "unsure"
        windows = tmux(tmux_server, "list-windows", "-F", "#{window_id}").split()
        assert len(windows) == 2 and "claude --resume SHED" in tmux(tmux_server, "capture-pane", "-p", "-t",
                                                                    windows[-1])
        assert terminal.open_tab({"kind": "tmux", "server": tmux_server, "pane": pane}, "claude") is False
    with given("iTerm makes a tab and types the line into it, but answers that only after the time limit"):
        fakes["iterm"]([["C3D4-SHED", "/dev/ttys007"]])
        (tmp_path / "fake-tools" / "slow-tab").write_text("")
    with when("a tab is opened next to its session"):
        opened = terminal.open_tab_result({"kind": "iterm", "session": "C3D4-SHED"}, "claude --resume SHED")
    with then("that is unsure too"):
        assert opened == "unsure"
        written = fakes["calls"]("osascript")[-1]["args"][-1]
        assert 'if id of each_session is "ITERM-NEW2" then' in written and "claude --resume SHED" in written
    with when("the new tab's shell takes longer to start than the time limit for a typed line"):
        (tmp_path / "fake-tools" / "slow-tab").unlink()
        fakes["iterm"]([["C3D4-SHED", "/dev/ttys007"]])
        (tmp_path / "fake-tools" / "slow-create").write_text("2")
        opened = terminal.open_tab_result({"kind": "iterm", "session": "C3D4-SHED"}, "claude --resume SHED")
    with then("the line is still typed, since making a tab has its own longer limit"):
        assert opened == "typed"
        assert "claude --resume SHED" in fakes["calls"]("osascript")[-1]["args"][-1]
    with when("iTerm makes no tab and gives no answer within that longer limit"):
        (tmp_path / "fake-tools" / "slow-create").unlink()
        (tmp_path / "fake-tools" / "create-tab-silent").write_text("")
        monkeypatch.setattr(terminal, "NEW_TAB_SECONDS", 1)
        silent = terminal.open_tab_result({"kind": "iterm", "session": "C3D4-SHED"}, "claude")
    with then("that is refused, since no line was typed anywhere, so the chat can start elsewhere"):
        assert silent == "refused"
        assert "write text" not in fakes["calls"]("osascript")[-1]["args"][-1]
    with when("iTerm makes the tab but answers only after that longer limit"):
        (tmp_path / "fake-tools" / "create-tab-silent").unlink()
        fakes["iterm"]([["C3D4-SHED", "/dev/ttys007"]])
        (tmp_path / "fake-tools" / "slow-create").write_text("3")
        monkeypatch.setattr(terminal, "NEW_TAB_SECONDS", 1)
        sent_before = len(fakes["calls"]("osascript"))
        late = terminal.open_tab_result({"kind": "iterm", "session": "C3D4-SHED"}, "claude --resume SHED")
    with then("that is refused too, and no line is sent to any tab"):
        assert late == "refused"
        sent = [call["args"][-1] for call in fakes["calls"]("osascript")[sent_before:]]
        assert sent and not any("write text" in script for script in sent)
    with and_("the late tab stays open, since hub never learned its id"):
        rows = json.loads((tmp_path / "fake-tools" / "iterm.json").read_text())
        assert [row[0] for row in rows] == ["C3D4-SHED", "ITERM-NEW2"]
    with when("iTerm refuses the tab at once, has no such session, or there is no location"):
        (tmp_path / "fake-tools" / "slow-create").unlink()
        (tmp_path / "fake-tools" / "create-tab-error.txt").write_text("execution error: made up (-10000)")
        refused = terminal.open_tab_result({"kind": "iterm", "session": "C3D4-SHED"}, "claude")
        gone = terminal.open_tab_result({"kind": "iterm", "session": "E5F6-GONE"}, "claude")
        nowhere = terminal.open_tab_result(None, "claude")
    with then("each is refused, since no tab can hold the line"):
        assert (refused, gone, nowhere) == ("refused", "refused", "refused")


def test_a_plain_terminal_has_no_location_so_nothing_is_typed(fakes):
    with given("no tmux server runs and iTerm has no session with the chat's tty"):
        fakes["add"]("tmux")
        fakes["iterm"]([["A1B2-WEB", "/dev/ttys004"]])
    with when("the adapter locates a chat in a plain terminal"):
        location = terminal.locate({"session": "API", "tty": "ttys012"})
    with then("there is no location, and typing or focusing without one does nothing"):
        assert location is None
        assert terminal.type_into(None, "claude --resume API") is False
        assert terminal.focus(None) is False
    with and_("a record without a tty is never matched"):
        assert terminal.locate({"session": "API", "tty": ""}) is None


def test_a_tab_counts_as_gone_only_when_the_terminal_says_so(fakes, tmux_server, monkeypatch):
    with given("one shell in a private tmux server and one iTerm session"):
        tmux(tmux_server, "new-session", "-d", "-x", "100", "-y", "20", "sh")
        pane = tmux(tmux_server, "list-panes", "-F", "#{pane_id}")
        fakes["iterm"]([["A1B2-WEB", "/dev/ttys004"]])
        here = [{"kind": "tmux", "server": tmux_server, "pane": pane}, {"kind": "iterm", "session": "A1B2-WEB"}]
        closed = [{"kind": "tmux", "server": tmux_server, "pane": "%99"}, {"kind": "iterm", "session": "E5F6-GONE"}]
    with then("only the pane and the session that are not there are gone"):
        assert [terminal.gone(location) for location in here + closed] == [False, False, True, True]
    with when("the terminal gives no answer in time"):
        monkeypatch.setattr(terminal, "_run", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(terminal, "_tmux", lambda *_args, **_kwargs: None)
    with then("no tab is called gone"):
        assert not any(terminal.gone(location) for location in here + closed)


def test_a_close_shuts_only_the_pane_or_tab_that_still_holds_the_chats_terminal(fakes, tmux_server):
    with given("two shells run in panes of a private tmux server"):
        tmux(tmux_server, "new-session", "-d", "-x", "100", "-y", "20", "sh")
        tmux(tmux_server, "split-window", "sh")
        panes = dict(line.split() for line in tmux(tmux_server, "list-panes", "-F", "#{pane_id} #{pane_tty}")
                     .splitlines())
        (first, first_tty), (second, second_tty) = sorted(panes.items())
    with when("a close names the first pane with the second pane's terminal"):
        closed = terminal.close({"kind": "tmux", "server": tmux_server, "pane": first}, second_tty)
    with then("nothing is closed"):
        assert closed is False
        assert sorted(tmux(tmux_server, "list-panes", "-F", "#{pane_id}").split()) == sorted(panes)
    with when("it names the first pane with its own terminal"):
        closed = terminal.close({"kind": "tmux", "server": tmux_server, "pane": first}, first_tty)
    with then("only that pane is gone"):
        assert closed is True
        assert tmux(tmux_server, "list-panes", "-F", "#{pane_id}").split() == [second]

    with given("iTerm has two sessions"):
        fakes["iterm"]([["A1B2-WEB", "/dev/ttys004"], ["C3D4-DOCS", "/dev/ttys007"]])
    with when("a close names a session id iTerm does not have, or DOCS's id with WEB's terminal"):
        unknown = terminal.close({"kind": "iterm", "session": "E5F6-GONE"}, "ttys007")
        moved = terminal.close({"kind": "iterm", "session": "C3D4-DOCS"}, "ttys004")
    with then("neither closes a tab"):
        assert unknown is False and moved is False
        assert "C3D4-DOCS" in (fakes["calls"]("osascript")[-1]["args"][-1])
    with when("it names DOCS's id with DOCS's terminal"):
        assert terminal.close({"kind": "iterm", "session": "C3D4-DOCS"}, "ttys007") is True
    with then("one script found the session by its id, checked its terminal and closed it, all in one call"):
        script = fakes["calls"]("osascript")[-1]["args"][-1]
        assert script.index('if id of each_session is "C3D4-DOCS" then') < \
            script.index('if tty of each_session is not "/dev/ttys007" then return "CHANGED"') < \
            script.index("close each_session")
        assert terminal.locate({"session": "DOCS", "tty": "ttys007"}, kinds=("iterm",)) is None
    with and_("a close with no location or no terminal does nothing"):
        assert terminal.close(None, "ttys004") is False
        assert terminal.close({"kind": "iterm", "session": "A1B2-WEB"}, "") is False


def test_the_processes_in_a_terminal_come_with_their_parents_when_asked(tmux_server):
    with given("a shell in a tmux pane started a job in the background"):
        tmux(tmux_server, "new-session", "-d", "-x", "100", "-y", "20", "sh")
        shell, tty = tmux(tmux_server, "display-message", "-p", "#{pane_pid} #{pane_tty}").split()
        tmux(tmux_server, "send-keys", "sleep 300 &", "Enter")
        deadline = time.time() + 10
        while time.time() < deadline and not [words for _pid, words in terminal.processes_on(tty)
                                               if os.path.basename(words[0]) == "sleep"]:
            time.sleep(0.1)
    try:
        with when("the processes on its terminal are read with their parents"):
            listed = terminal.processes_on(tty, parents=True)
        with then("the job is there with a shell on that terminal as its parent"):
            [(_job, parent, words)] = [entry for entry in listed if os.path.basename(entry[2][0]) == "sleep"]
            shells_on_terminal = [pid for pid, _parent, command in listed if os.path.basename(command[0]) == "sh"]
            assert parent in shells_on_terminal and words[1:] == ["300"]
        with and_("the shell is there too, and the plain listing keeps its two fields"):
            assert int(shell) in [pid for pid, _parent, _words in listed]
            assert all(len(entry) == 2 for entry in terminal.processes_on(tty))
    finally:
        for pid, words in terminal.processes_on(tty):
            if os.path.basename(words[0]) == "sleep":
                os.kill(pid, 15)

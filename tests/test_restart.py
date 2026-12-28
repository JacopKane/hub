"""Slice 10: the restart part.

A restart asks each chat first, stops a chat only when it is idle with
nothing to lose, and brings it back in its own terminal under its own name
and flags. Chats that are not safe are held, untouched, and one report names
each with its reason. The calling chat restarts last.

The chats are tests/fakes/claude_restart.py, a stand-in for `claude` that
draws an input box in a real terminal and exits on /exit. tmux is real, on
private servers the test starts and ends. iTerm is the recording osascript
in tests/fakes/os_tools.py, whose sessions are panes of a second private
tmux server, because driving the real app is unsafe. No real chat, terminal
or tmux session is touched.
"""
import builtins
import fcntl
import glob
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time

import pytest

from chats import SESSIONS
from conftest import FIXTURES, REPO, load_fixture
from steps import and_, given, then, when
from tmux_servers import server_name

FAKES = os.path.join(REPO, "tests", "fakes")
REAL_TMUX = shutil.which("tmux")
TIMINGS = {"HUB_RESTART_POLL": "0.2", "HUB_RESTART_EXIT_WAIT": "8", "HUB_RESTART_RESUME_WAIT": "15",
           "HUB_RESTART_STILL": "1", "HUB_RESTART_CALLER_WAIT": "8", "HUB_RESTART_RENAME_WAIT": "3",
           "HUB_RESTART_SETTLE": "2", "HUB_RESTART_WATCH": "0.5", "HUB_RESTART_RECHECK": "60",
           "HUB_RESTART_CLOSE_WAIT": "1", "HUB_RESTART_DIALOG_GRACE": "1"}


def wait_for(check, what, seconds=30):
    deadline = time.time() + seconds
    while time.time() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError(f"waited {seconds} s for {what}")


class World:
    """hub with restart on, chats in private tmux servers, and the fakes on PATH."""

    def __init__(self, home, tmp_path):
        if REAL_TMUX is None:
            pytest.fail("tmux is missing; the test image and macOS CI both install it")
        self.home = home
        self.folder = str(tmp_path)
        home.install()
        home.step("on", "restart")
        self.chats = str(tmp_path / "chats")
        self.tools = str(tmp_path / "fake-tools")
        tool_bin = str(tmp_path / "fake-bin")
        for folder in (self.chats, os.path.join(self.chats, "status"), self.tools, tool_bin):
            os.makedirs(folder)
        for name in ("osascript", "caffeinate"):
            shutil.copy(os.path.join(FAKES, "os_tools.py"), os.path.join(tool_bin, name))
            os.chmod(os.path.join(tool_bin, name), 0o755)
        replay_bin = os.path.join(home.root, "replay-bin")
        shutil.copy(os.path.join(FIXTURES, "claude_replay.py"), os.path.join(replay_bin, "claude-replay"))
        shutil.copy(os.path.join(FAKES, "claude_restart.py"), os.path.join(replay_bin, "claude"))
        os.chmod(os.path.join(replay_bin, "claude"), 0o755)
        with open(os.path.join(self.chats, "session_start.json"), "w") as handle:
            json.dump(load_fixture("claude_code", "SessionStart.json"), handle)
        self.servers = {kind: server_name(kind) for kind in ("r", "i", "p")}
        home.env.update(TIMINGS, HUB_FAKE_CHATS=self.chats, HUB_FAKE_TOOLS=self.tools,
                        HUB_FAKE_DISPATCH=os.path.join(home.plugin, "lib", "hub", "dispatch.py"),
                        HUB_TMUX_SERVER=self.servers["r"],
                        PATH=tool_bin + os.pathsep + home.env["PATH"])
        self.panes = {}
        self.iterm = []
        # a link named login to sleep: ps shows it as login, like the login program on every iTerm tab
        self.login = os.path.join(tool_bin, "login")
        os.symlink(shutil.which("sleep"), self.login)
        self.leftover_pids = str(tmp_path / "leftover-pids")
        self.mods = []  # the FakeMod threads of the scenario, stopped first in close()

    # terminals

    def tmux(self, server, *words):
        return subprocess.run([REAL_TMUX, "-L", self.servers[server], "-f", os.devnull, *words], env=self.home.env,
                              capture_output=True, text=True, check=True).stdout.strip()

    def open_pane(self, name, where, shell="sh"):
        """A shell in a new pane: "tmux" on the server restart looks at, "iterm" for an iTerm tab, "plain"."""
        server = {"tmux": "r", "iterm": "i", "plain": "p"}[where]
        try:
            self.tmux(server, "has-session")
            self.tmux(server, "new-window", "-t", "main", shell)
        except subprocess.CalledProcessError:
            self.tmux(server, "new-session", "-d", "-s", "main", "-x", "120", "-y", "30", shell)
            # Windows that hub opens, as chats resume does, run sh too. tmux would start a login shell there,
            # and Debian's /etc/profile sets PATH from scratch, which drops the fake claude.
            self.tmux(server, "set-option", "-g", "default-command", "sh")
        pane, tty = self.tmux(server, "display-message", "-p", "-t", "main", "#{pane_id} #{pane_tty}").split()
        self.panes[name] = (server, pane, tty)
        if where == "iterm":
            self.iterm.append([f"ITERM-{name}", tty, {"tmux": self.servers["i"], "pane": pane}])
            with open(os.path.join(self.tools, "iterm.json"), "w") as handle:
                json.dump(self.iterm, handle)
        return server, pane

    def screen(self, name):
        server, pane, _tty = self.panes[name]
        return self.tmux(server, "capture-pane", "-p", "-t", pane)

    def type(self, name, text, enter=True):
        server, pane, _tty = self.panes[name]
        self.tmux(server, "send-keys", "-t", pane, "-l", text)
        if enter:
            self.tmux(server, "send-keys", "-t", pane, "Enter")

    def erase(self, name, count):
        server, pane, _tty = self.panes[name]
        self.tmux(server, "send-keys", "-t", pane, *["BSpace"] * count)

    def close_tab(self, name):
        server, pane, _tty = self.panes[name]
        self.tmux(server, "kill-pane", "-t", pane)

    def tab_open(self, name):
        """Whether the chat's pane, or the pane that stands in for its iTerm tab, still exists."""
        server, pane, _tty = self.panes[name]
        try:
            return pane in self.tmux(server, "list-panes", "-a", "-F", "#{pane_id}").split()
        except subprocess.CalledProcessError:  # its server ended with its last pane
            return False

    def box(self, name):
        return [line for line in self.screen(name).splitlines() if line.startswith("❯")]

    # chats

    def status(self, name, value, suffix=""):
        with open(os.path.join(self.chats, "status", name + suffix), "w") as handle:
            handle.write(value)

    def start(self, name, where="tmux", flags=("--model", "opus", "--effort", "high"), cwd=None, leftovers=False,
              before="", after="", launcher="", shell="sh"):
        """leftovers: a program named login and a sleep run in the background of the tab first, as in iTerm.

        before: shell words typed before the chat's command, such as a job its shell starts in the background.
        after: shell words typed right after the chat's command. They run in its tab once the chat exits.
        launcher: words in front of the chat's command. With "exec" the chat takes the place of its shell and is
        the tab's own command, as after `tmux new-window 'claude'`.
        shell: the shell in the chat's tab, such as sh or bash.
        """
        session = SESSIONS[name]
        if where == "background":
            self.home.run(["claude", "--bg", "--session-id", session, "-n", name], cwd=cwd)
        else:
            self.open_pane(name, where, shell)
            words = ["claude", "--session-id", session, "-n", name, *flags]
            left = "".join(f"{program} 300 & echo $! >> {self.leftover_pids}; "
                           for program in (self.login, "sleep")) if leftovers else ""
            self.type(name, left + before + f"cd {cwd or self.home.work} && {launcher} " + " ".join(words) + after)
        wait_for(lambda: self.row(name) and (where == "background" or self.record(name)), f"{name} to run")
        return session

    def row(self, name):
        path = os.path.join(self.chats, "rows", SESSIONS[name] + ".json")
        try:
            with open(path) as handle:
                row = json.load(handle)
        except (OSError, ValueError):
            return None
        try:
            os.kill(row["pid"], 0)
        except OSError:
            return None
        return row

    def record(self, name):
        path = os.path.join(self.home.state, "sessions", SESSIONS[name] + ".json")
        if not os.path.exists(path):
            return None
        with open(path) as handle:
            data = json.load(handle)
        return data if self.row(name) and data.get("pid") == self.row(name)["pid"] else None

    def events(self, since=0):
        path = os.path.join(self.chats, "events.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return [line for line in map(json.loads, handle) if line["time"] >= since]

    def osascript_calls(self):
        path = os.path.join(self.tools, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return [" ".join(line["args"]) for line in map(json.loads, handle) if line["tool"] == "osascript"]

    # the restart

    def restart(self, *words, check=True):
        script = os.path.join(self.home.plugin, "parts", "restart", "restart.py")
        return self.home.run([sys.executable, "-I", script, *words], check=check)

    def run_as(self, session, *args):
        """Run a command as the chat's own child, as its Bash call would. Returns (exit code, stdout, stderr)."""
        with open(os.path.join(self.chats, "rows", session + ".json")) as handle:
            pid = json.load(handle)["pid"]
        folder = os.path.join(self.chats, "commands")
        os.makedirs(folder, exist_ok=True)
        path, out = os.path.join(folder, f"{pid}.json"), os.path.join(folder, f"{pid}.out.json")
        with open(path + ".part", "w") as handle:
            json.dump(list(args), handle)
        os.replace(path + ".part", path)
        wait_for(lambda: os.path.exists(out), f"the chat with pid {pid} to run {args[-1]}")
        with open(out) as handle:
            done = json.load(handle)
        os.unlink(out)
        return done["code"], done["stdout"], done["stderr"]

    def restart_as(self, name, *words, session=None):
        """restart.py run by the chat itself, as its Bash call runs it."""
        script = os.path.join(self.home.plugin, "parts", "restart", "restart.py")
        return self.run_as(session or SESSIONS[name], sys.executable, "-I", script, *words)

    def answer(self, name, *words, session=None):
        """The chat answers ready or hold the way the skill asks it to: by running restart.py itself. A background
        chat has no process that runs commands here, so its answer is written where restart.py writes one."""
        session = session or SESSIONS[name]
        row = self.row(name) if session == SESSIONS[name] else {"kind": "interactive"}
        if row and row.get("kind") == "background":
            return write_answer(self.home, session, *words)
        code, out, err = self.restart_as(name, *words, session=session)
        assert code == 0, f"{name} could not answer {words}: {out}{err}"
        return out

    def run_to_end(self, *words, verb="run"):
        return self.finish(self.begin(*words, verb=verb))

    def begin(self, *words, verb="run"):
        """Start a run, or a shutdown, and return (start time, its report path) at once, while it goes on by itself."""
        started = time.time()
        printed = self.restart(verb, *words).stdout
        return started, printed.split("Report: ", 1)[1].split()[0]

    def finish(self, begun):
        started, report = begun
        result = os.path.join(os.path.dirname(report), "result.json")
        wait_for(lambda: os.path.exists(result), "the run to end", seconds=120)
        # result.json comes last, so a restart started as soon as it appears is not refused as a second run
        lock = os.path.join(self.home.state, "restart", "lock")
        with open(lock, "rb") as handle:  # the lock stays, empty and free
            assert handle.read() == b""
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle, fcntl.LOCK_UN)
        with open(report) as handle:
            text = handle.read()
        with open(result) as handle:
            return started, text, json.load(handle)["results"]

    def leftovers_on(self, name):
        """The command lines of the background programs start(leftovers=True) left in the chat's tab."""
        pids = open(self.leftover_pids).read().split() if os.path.exists(self.leftover_pids) else []
        tty = self.panes[name][2]
        listed = subprocess.run(["ps", "-ww", "-t", os.path.basename(tty), "-o", "pid=,stat=,command="],
                                capture_output=True, text=True).stdout.splitlines()
        return [line.split(None, 2)[1:] for line in listed if line.split()[0] in pids]

    def socket(self, server):
        """The path of a private tmux server's socket. tmux leaves this file behind when the server ends."""
        return os.path.join(self.home.env.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server)

    def close(self):
        """End everything the scenario started, also when it failed halfway through a restart.

        The run is ended first, because a run that is still going would resume chats after the rest is
        gone. The run and a background chat each leave their terminal, so ending the tmux servers does not
        end them. Each of them runs a program from the scenario's own folder, and that is how they are found.
        """
        for mod in self.mods:
            mod.stop()
        for _sweep in range(50):
            pids = processes_mentioning(self.folder + os.sep)
            if not pids:
                break
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            time.sleep(0.1)
        for server in self.servers.values():
            subprocess.run([REAL_TMUX, "-L", server, "kill-server"], capture_output=True)
            try:
                os.unlink(self.socket(server))
            except OSError:
                pass
        for pid in open(self.leftover_pids).read().split() if os.path.exists(self.leftover_pids) else []:
            try:
                os.kill(int(pid), 15)
            except OSError:
                pass


def write_answer(home, session, verb, *words):
    """A ready or hold stored as restart.py stores it, for a chat whose own process can not run it in a test."""
    kind = words[words.index("--for") + 1] if "--for" in words else "restart"
    data = {"answer": "ready", "for": kind, "jobs_may_stop": "--jobs-may-stop" in words, "time": time.time()} \
        if verb == "ready" else {"answer": "hold", "why": " ".join(words), "time": time.time()}
    folder = os.path.join(home.state, "restart", "answers")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, session + ".json"), "w") as handle:
        json.dump(data, handle)


@pytest.fixture
def world(home, tmp_path):
    made = World(home, tmp_path)
    yield made
    made.close()


def load_restart():
    """restart.py itself, for the checks that only read text."""
    path = os.path.join(REPO, "plugins", "hub", "parts", "restart", "restart.py")
    spec = importlib.util.spec_from_file_location("hub_restart_text_checks", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def steps_of(events, names):
    return [(line["event"], line.get("name")) for line in events
            if line["event"] in ("stop", "upgrade", "resume") and line.get("name") in names | {None}]


def test_restart_asks_first_and_resumes_each_chat_in_its_own_terminal(world):
    with given("WEB and HUB run in tmux panes, DOCS in an iTerm tab, and API has an open question"):
        for name, where in (("WEB", "tmux"), ("DOCS", "iterm"), ("API", "tmux"), ("HUB", "tmux")):
            world.start(name, where)
        world.status("API", "waiting")
        before = {name: world.record(name) for name in ("WEB", "DOCS", "API", "HUB")}
    with when("HUB plans the restart"):
        plan = json.loads(world.restart("plan", "--json", "--caller", SESSIONS["HUB"]).stdout)
    with then("every chat is listed in its own terminal with its flags, and HUB comes last"):
        assert [row["name"] for row in plan] == ["API", "DOCS", "WEB", "HUB"]
        assert {row["name"]: row["terminal"] for row in plan} == {"API": "tmux", "DOCS": "iterm", "WEB": "tmux",
                                                                   "HUB": "tmux"}
        assert plan[-1]["caller"] is True
        assert plan[2]["flags"] == ["--model", "opus", "--effort", "high"]
        assert all(row["action"] == "restart" for row in plan)
    with and_("planning typed nothing into any chat"):
        assert not [line for line in world.events() if line["event"] in ("stop", "sent")]
    with when("WEB, DOCS and API each answer ready, as the skill asks them to"):
        for name in ("WEB", "DOCS", "API"):
            world.answer(name, "ready")
    with and_("the restart runs with --upgrade"):
        started, report, results = world.run_to_end("--upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.1")
    with then("the upgrade runs once, between the last stop and the first resume, and HUB restarts last"):
        assert steps_of(world.events(started), {"WEB", "DOCS", "API", "HUB"}) == [
            ("stop", "DOCS"), ("stop", "WEB"), ("upgrade", None), ("resume", "DOCS"), ("resume", "WEB"),
            ("stop", "HUB"), ("resume", "HUB")]
    with and_("WEB and DOCS come back under their names and with their flags"):
        for name in ("WEB", "DOCS"):
            resumed = [line for line in world.events(started) if line["event"] == "resume" and line["name"] == name]
            assert resumed[0]["args"][:8] == ["--resume", SESSIONS[name], "-n", name, "--model", "opus",
                                              "--effort", "high"]
            assert "saved" in resumed[0]["prompt"] and name + "-screen.txt" in resumed[0]["prompt"]
            assert results[name] == "back"
    with and_("each came back in the same pane or tab it ran in"):
        for name in ("WEB", "DOCS", "HUB"):
            now = wait_for(lambda name=name: world.record(name), f"{name}'s new record")
            assert now["pid"] != before[name]["pid"]
            assert now["tty"] == before[name]["tty"]
        assert any('if id of each_session is "ITERM-DOCS"' in call and "claude --resume" in call
                   for call in world.osascript_calls())
    with and_("API is held untouched, and the report names it with the reason"):
        assert results["API"].startswith("HELD") and "a question dialog is open" in results["API"]
        assert world.record("API")["pid"] == before["API"]["pid"]
        assert "/exit" not in world.screen("API")
        assert "- API (interactive): HELD, not restarted: a question dialog is open" in report
    with and_("the report gives the version change, and the answers are cleared for the next run"):
        assert "2.1.319 -> 2.1.320" in report
        assert "the restart run is done" in [line for line in world.events(started)
                                             if line["event"] == "resume" and line["name"] == "HUB"][0]["prompt"]
        assert os.listdir(os.path.join(world.home.state, "restart", "answers")) == []
    with and_("no chat was marked as restarting, since nothing holds a message for a chat that stops"):
        assert not os.path.exists(os.path.join(world.home.state, "sessions", "restarting"))


def prompt_input(home, name, path=None, **fields):
    """The prompt hook's input for the chat. It names the file the fake chat saves at its start, as Claude Code
    names the chat's saved file, since the fixture's path never exists and restart holds a chat with no file."""
    prompt = load_fixture("claude_code", "UserPromptSubmit.json")
    prompt.update(dict({"session_id": SESSIONS[name], "cwd": home.work}, **fields))
    prompt["transcript_path"] = path or os.path.join(home.env["HUB_FAKE_CHATS"], "saved", SESSIONS[name] + ".jsonl")
    return prompt


def move_shell(world, name, folder):
    """The chat's shell moves into the folder: its next prompt's hook input names that folder as its cwd."""
    world.home.send("claude_code", "UserPromptSubmit", prompt_input(world.home, name, cwd=folder))


def write_transcript(world, name, project, *folders):
    """The chat's transcript as Claude Code files it, under the project folder named after the folder it
    started in, with one prompt line per folder its shell was in."""
    folder = os.path.join(world.home.root, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", project))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, SESSIONS[name] + ".jsonl")
    with open(path, "w") as handle:
        for cwd in folders:
            handle.write(json.dumps({"type": "user", "sessionId": SESSIONS[name], "cwd": cwd,
                                     "message": {"role": "user", "content": "Go on."}}) + "\n")
    return path


def test_a_chat_comes_back_in_the_folder_it_started_in_not_the_one_its_shell_moved_to(world):
    sub = os.path.join(world.home.work, "sub")
    gone = os.path.join(world.home.root, "work", "gone")
    os.makedirs(sub)
    with given("DOCS, WEB and LOBBY start in the work folder in tmux, and then each one's shell moves into sub"):
        for name in ("DOCS", "WEB", "LOBBY"):
            world.start(name, "tmux")
            move_shell(world, name, sub)
        assert {world.record(name)["cwd"] for name in ("DOCS", "WEB", "LOBBY")} == {sub}
        before = {name: world.record(name)["pid"] for name in ("DOCS", "WEB", "LOBBY")}
    with and_("DOCS's transcript is filed under the work folder's project, its last line from sub"):
        write_transcript(world, "DOCS", world.home.work, world.home.work, sub)
    with and_("an older copy of it sits under the project of another folder that still exists"):
        archive = os.path.join(world.home.root, "work", "archive")
        os.makedirs(archive)
        older = write_transcript(world, "DOCS", archive, archive)
        os.utime(older, (time.time() - 3600, time.time() - 3600))
    with and_("WEB has no transcript, and LOBBY's names only a folder that is gone"):
        write_transcript(world, "LOBBY", gone, gone)
    with when("the restart is planned"):
        planned = {row["name"]: row["cwd"] for row in json.loads(world.restart("plan", "--json").stdout)}
    with then("DOCS is planned in the work folder, and WEB and LOBBY fall back to the folder their record names"):
        assert planned == {"DOCS": world.home.work, "WEB": sub, "LOBBY": sub}
    with when("each chat answers ready and the restart runs"):
        for name in ("DOCS", "WEB", "LOBBY"):
            world.answer(name, "ready")
        _started, _report, results = world.run_to_end("--wait", "0.1")
    with then("each chat is back, DOCS in the work folder and WEB and LOBBY in sub"):
        assert results == {"DOCS": "back", "WEB": "back", "LOBBY": "back"}
        for name, folder in (("DOCS", world.home.work), ("WEB", sub), ("LOBBY", sub)):
            now = wait_for(lambda name=name: (world.record(name) or {}).get("pid") not in (None, before[name])
                           and world.record(name), f"{name}'s new record")
            assert now["cwd"] == folder


def test_a_chat_is_never_brought_back_inside_the_transcripts_folder(world):
    # A short project folder name, so the dashed name of the folder below stays within the file name limit
    transcripts = os.path.join(world.home.root, ".claude", "projects", "-work", SESSIONS["HUB"])
    os.makedirs(transcripts)
    sub = os.path.join(world.home.work, "sub")
    os.makedirs(sub)
    with given("API was started in tmux inside another chat's transcripts folder, and its transcript is filed there"):
        world.start("API", "tmux", cwd=transcripts)
        write_transcript(world, "API", transcripts, transcripts)
        assert world.record("API")["cwd"] == world.row("API")["cwd"] == transcripts
    with and_("WEB runs in sub, and its newest transcript is filed under the transcripts folder from an older resume"):
        world.start("WEB", "tmux")
        move_shell(world, "WEB", sub)
        write_transcript(world, "WEB", transcripts, transcripts)
        assert world.record("WEB")["cwd"] == sub
        before = {name: world.record(name)["pid"] for name in ("API", "WEB")}
    with when("the restart is planned"):
        planned = {row["name"]: row["cwd"] for row in json.loads(world.restart("plan", "--json").stdout)}
    with then("API is planned in home, since a chat in the transcripts folder can reach nothing else, "
              "and WEB in the folder its record names"):
        assert planned == {"API": world.home.root, "WEB": sub}
    with when("both answer ready and the restart runs"):
        for name in ("API", "WEB"):
            world.answer(name, "ready")
        _started, _report, results = world.run_to_end("--wait", "0.1")
    with then("API is back in home, and WEB in sub"):
        assert results == {"API": "back", "WEB": "back"}
        for name, folder in (("API", world.home.root), ("WEB", sub)):
            now = wait_for(lambda name=name: (world.record(name) or {}).get("pid") not in (None, before[name])
                           and world.record(name), f"{name}'s new record")
            assert now["cwd"] == folder


def test_a_chat_keeps_its_flags_and_gets_its_name_back_when_the_resume_drops_it(world):
    with given("WEB runs with --autocompact and --brief, and DOCS and API come back from a resume without a name"):
        world.start("WEB", flags=("--model", "opus", "--autocompact", "80", "--brief"))
        for name in ("DOCS", "API"):
            world.start(name)
            world.status(name, "", suffix=".drops-name")
        world.status(SESSIONS["API"][-8:], "waiting")
        for name in ("WEB", "DOCS", "API"):
            world.answer(name, "ready")
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("WEB comes back with both flags"):
        resumed = [line for line in world.events(started) if line["event"] == "resume" and line["name"] == "WEB"]
        assert resumed[0]["args"][:9] == ["--resume", SESSIONS["WEB"], "-n", "WEB", "--model", "opus",
                                          "--autocompact", "80", "--brief"]
        assert results["WEB"] == "back"
    with and_("DOCS, back at an idle prompt, is renamed to its name"):
        assert results["DOCS"] == "back, renamed"
        assert ("rename", "DOCS") in [(line["event"], line["name"]) for line in world.events(started)]
        assert world.row("DOCS")["name"] == "DOCS"
    with and_("API, back with a dialog open, gets nothing typed, and the report says how to rename it"):
        assert results["API"].startswith("back, but not renamed") and "/rename API" in results["API"]
        assert not [line for line in world.events(started) if line["event"] in ("rename", "sent")
                    and line["name"] in ("API", SESSIONS["API"][-8:])]
        assert "- API (interactive): back, but not renamed" in report


def test_a_chat_with_anything_to_lose_is_held_untouched(world):
    with given("WEB has text typed in its box, DOCS gave no answer, and API runs in a plain terminal, "
               "and every chat is asked first"):
        world.home.step("set", "restart.idle_without_answer", "never")
        world.status("WEB", "half a thought", ".typed")
        for name, where in (("WEB", "tmux"), ("DOCS", "tmux"), ("API", "plain")):
            world.start(name, where)
        pids = {name: world.record(name)["pid"] for name in ("WEB", "DOCS", "API")}
        world.answer("WEB", "ready")
        world.answer("API", "ready")
    with when("the plan is read"):
        plan = {row["name"]: row for row in json.loads(world.restart("plan", "--json").stdout)}
    with then("it already says API's terminal can not be typed into, and DOCS did not answer"):
        assert plan["API"]["terminal"] == "plain"
        assert "it did not answer ready" in plan["DOCS"]["why"] and plan["DOCS"]["action"] == "leave"
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("no chat stopped, and each is named with its reason"):
        assert steps_of(world.events(started), {"WEB", "DOCS", "API"}) == []
        assert all(world.record(name)["pid"] == pid for name, pid in pids.items())
        assert "text is typed in its input box" in results["WEB"] and "taken back" in results["WEB"]
        assert "not an iTerm tab or tmux pane" in results["API"]
        assert "it did not answer ready" in report
    with and_("WEB's typed text is still in its box, without /exit after it"):
        box = [line for line in world.screen("WEB").splitlines() if line.startswith("❯")]
        assert box == ["❯ half a thought"]
    with when("asking first is switched off and only DOCS restarts"):
        world.home.step("off", "restart.ask_first")
        started, report, results = world.run_to_end("--no-upgrade", "--only", "DOCS", "--wait", "0.1")
    with then("DOCS, idle with nothing to lose, restarts without an answer"):
        assert steps_of(world.events(started), {"WEB", "DOCS", "API"}) == [("stop", "DOCS"), ("resume", "DOCS")]
        assert results["DOCS"] == "back"
        assert "- WEB (interactive): not selected" in report
    with when("the upgrade behavior is off and a run asks for --upgrade"):
        world.home.step("off", "restart.upgrade")
        refused = world.restart("run", "--upgrade", check=False)
    with then("nothing runs, and the answer says how to allow it"):
        assert refused.returncode == 1 and "turn on restart.upgrade" in refused.stderr
        assert not [line for line in world.events() if line["event"] == "upgrade"]


def test_a_run_that_can_not_know_its_chats_does_nothing_and_one_that_can_holds_those_that_could_not_come_back(
        world, tmp_path):
    world.home.env["HUB_RESTART_LISTING_WAIT"] = "0.3"
    removed = tmp_path / "removed-project"
    removed.mkdir()
    restarts = os.path.join(world.home.state, "restart")
    answers = os.path.join(restarts, "answers")

    def refused(*words):
        """The error of a command that has to fail before it uses up an answer, stops a chat or starts a run."""
        result = world.restart(*words, check=False)
        assert result.returncode == 1, result.stdout + result.stderr
        assert sorted(os.listdir(answers)) == sorted(SESSIONS[name] + ".json" for name in ("WEB", "DOCS"))
        assert [name for name in os.listdir(restarts) if os.path.isdir(os.path.join(restarts, name))] == ["answers"]
        assert steps_of(world.events(), {"WEB", "DOCS", "API"}) == []
        return result.stderr

    with given("WEB works in its own folder, DOCS is safe, both answered ready, and API's background work has ended"):
        world.start("WEB", "tmux", cwd=str(removed))
        world.start("DOCS", "tmux")
        background_twin(world, "API")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
    with when("the chat listing fails each time it is asked"):
        fails = os.path.join(world.chats, "listing-fails")
        open(fails, "w").close()
        errors = [refused(verb) for verb in ("plan", "run", "shutdown")]
    with then("each command says so and fails, with no upgrade, no run and both answers kept"):
        assert all("The chat listing (claude agents --json) kept failing" in error for error in errors), errors
    with when("the listing works again, and --skip or --only has a name that no chat has"):
        os.unlink(fails)
        errors = [refused(verb, option, "WEB,DOCZ") for verb in ("plan", "run", "shutdown")
                  for option in ("--skip", "--only")]
    with then("each command names the wrong name and does nothing"):
        assert all("No chat has the name DOCZ" in error for error in errors), errors
    with and_("an --only with no name in it is refused too, since it would mean every chat"):
        errors = [refused(verb, "--only", empty) for verb in ("plan", "run", "shutdown") for empty in ("", " , ")]
        assert all("--only names no chat" in error for error in errors), errors
    with when("WEB's folder is removed, and a restart runs that asks nobody first"):
        removed.rmdir()
        world.home.step("off", "restart.ask_first")
        web_pid = world.record("WEB")["pid"]
        shutdown_plan = {row["name"]: row for row in json.loads(world.restart("plan", "--json", "--shutdown")
                                                                .stdout)}
        begun = world.begin("--no-upgrade", "--wait", "0.3")
        started, report, results = world.finish(begun)
    with then("WEB was never stopped, the report says why, and DOCS came back"):
        gone = f"its folder {removed} is gone, so it could not come back"
        assert results == {"WEB": gone, "DOCS": "back", "API": "it has already ended"}, results
        assert world.record("WEB")["pid"] == web_pid and gone in report, report
    with and_("the ended background chat cost no wait"):
        assert steps_of(world.events(started), {"WEB", "DOCS", "API"}) == [("stop", "DOCS"), ("resume", "DOCS")]
        assert "API: waiting" not in run_log(begun)
    with and_("a shutdown may still stop WEB, since it brings no chat back"):
        assert shutdown_plan["WEB"]["action"] != "leave", shutdown_plan["WEB"]


def test_every_restart_round_upgrades_while_the_upgrade_behavior_is_on(world):
    with given("WEB and DOCS run in tmux, answer ready, and restart.upgrade is on, as it is by default"):
        for name in ("WEB", "DOCS"):
            world.start(name, "tmux")
            world.answer(name, "ready")
    with when("the plan is read and the restart runs with no upgrade flag"):
        planned = world.restart("plan").stdout
        started, report, results = world.run_to_end("--wait", "0.1")
    with then("the plan says it upgrades, and the upgrade runs once, between the last stop and the first resume"):
        assert "plan, with Claude Code upgrade" in planned
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [
            ("stop", "DOCS"), ("stop", "WEB"), ("upgrade", None), ("resume", "DOCS"), ("resume", "WEB")]
        assert results["WEB"] == results["DOCS"] == "back"
        assert "Claude Code upgrade: 2.1.319 -> 2.1.320" in report
    with and_("the round saves the new version as seen, so the chats it brought back raise no release notice"):
        assert world.home.state_file(os.path.join("restart", "release.json"))["seen"] == "2.1.320"
    with when("both answer ready again and the next round runs with --no-upgrade"):
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
        planned = world.restart("plan", "--no-upgrade").stdout
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("that round alone skips the upgrade, and each chat comes back as soon as it stopped"):
        assert "plan, no Claude Code upgrade" in planned
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [
            ("stop", "DOCS"), ("resume", "DOCS"), ("stop", "WEB"), ("resume", "WEB")]
        assert results["WEB"] == results["DOCS"] == "back"
        assert "Claude Code upgrade" not in report
    with when("a run asks for both --upgrade and --no-upgrade"):
        refused = world.restart("run", "--upgrade", "--no-upgrade", check=False)
    with then("it is refused before anything is typed"):
        assert refused.returncode != 0 and "--no-upgrade" in refused.stderr
    with when("both answer ready, and a round of WEB alone, or of all but DOCS, is planned and run with no flag"):
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
        planned = world.restart("plan", "--only", "WEB").stdout + world.restart("plan", "--skip", "DOCS").stdout
        started, report, results = world.run_to_end("--only", "WEB", "--wait", "0.1")
    with then("no upgrade runs, since DOCS stays up on the old version, and the plan says why and how to force it"):
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [("stop", "WEB"), ("resume", "WEB")]
        assert results["WEB"] == "back" and "Claude Code upgrade" not in report
        assert planned.count("plan, no Claude Code upgrade: some chats stay up; pass --upgrade to force") == 2
    with when("WEB answers ready again and the round of WEB alone runs with --upgrade"):
        world.answer("WEB", "ready")
        planned = world.restart("plan", "--only", "WEB", "--upgrade").stdout
        started, report, results = world.run_to_end("--only", "WEB", "--upgrade", "--wait", "0.1")
    with then("the asked-for upgrade runs, between WEB's stop and its resume"):
        assert "plan, with Claude Code upgrade" in planned
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [
            ("stop", "WEB"), ("upgrade", None), ("resume", "WEB")]
        assert results["WEB"] == "back" and "Claude Code upgrade: " in report
    with when("restart.upgrade is turned off, and both answer ready and restart with no flag"):
        world.home.step("off", "restart.upgrade")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
        started, report, results = world.run_to_end("--wait", "0.1")
    with then("no round upgrades any more"):
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [
            ("stop", "DOCS"), ("resume", "DOCS"), ("stop", "WEB"), ("resume", "WEB")]
        assert not [line for line in world.events() if line["event"] == "upgrade" and line["time"] >= started]


def test_a_failed_upgrade_still_resumes_every_stopped_chat_and_keeps_the_caller_up(world):
    with given("API runs in the background, WEB and HUB in tmux, and DOCS says its tests must finish"):
        world.start("API", "background")
        for name in ("WEB", "DOCS", "HUB"):
            world.start(name, "tmux")
        for name in ("API", "WEB"):
            world.answer(name, "ready")
        world.answer("DOCS", "hold", "the tests still run")
        hub_pid = world.record("HUB")["pid"]
    with and_("restart.upgrade is on, as it is by default, and the Claude Code upgrade will fail"):
        open(os.path.join(world.chats, "update-fails"), "w").close()
    with when("HUB runs the restart with no upgrade flag"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1")
    with then("API and WEB still come back, each in its own mode"):
        assert steps_of(world.events(started), {"API", "WEB", "DOCS", "HUB"}) == [
            ("stop", "API"), ("stop", "WEB"), ("upgrade", None), ("resume", "API"), ("resume", "WEB")]
        background = [line for line in world.events(started) if line["event"] == "resume" and line["name"] == "API"]
        assert background[0]["args"][:2] == ["--resume", SESSIONS["API"]]
        assert results["API"] == "back" and results["WEB"] == "back"
    with and_("DOCS is left alone with its own reason"):
        assert "- DOCS (interactive): it answered hold: the tests still run" in report
    with and_("HUB stays up to deal with the failure, and the report says the upgrade failed"):
        assert results["HUB"].startswith("HELD") and "upgrade" in results["HUB"]
        assert world.record("HUB")["pid"] == hub_pid
        assert "Claude Code upgrade FAILED" in report


def test_a_background_chat_is_stopped_only_when_its_work_is_done_or_it_let_the_work_stop(world):
    with given("API runs in the background and is still working, and the listing gives LOBBY no status"):
        world.status("API", "working", ".state")
        world.status("LOBBY", "missing")
        for name in ("API", "LOBBY"):
            world.start(name, "background")
            world.answer(name, "ready")
        pids = {name: world.row(name)["pid"] for name in ("API", "LOBBY")}
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("neither chat is stopped, and each is named with its reason"):
        assert steps_of(world.events(started), {"API", "LOBBY"}) == []
        assert all(world.row(name)["pid"] == pid for name, pid in pids.items())
        assert results["API"].startswith("HELD") and "still working" in results["API"]
        assert results["LOBBY"].startswith("HELD") and "no status" in results["LOBBY"]
        assert "- LOBBY (background): HELD" in report
    with when("API says its work may stop, LOBBY's row shows it idle with its work done, and the restart runs"):
        world.answer("API", "ready", "--jobs-may-stop")
        world.answer("LOBBY", "ready")
        world.status("LOBBY", "idle")
        wait_for(lambda: world.row("LOBBY").get("status") == "idle", "LOBBY's row to show a status")
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("both are stopped and come back in the background"):
        assert steps_of(world.events(started), {"API", "LOBBY"}) == [
            ("stop", "API"), ("resume", "API"), ("stop", "LOBBY"), ("resume", "LOBBY")]
        assert results["API"] == "back" and results["LOBBY"] == "back"


CRASHED = "00000000-0000-4000-8000-00000000d004"  # a private chat whose process is gone, which no run counts
PRIVATE_LEFT_OPEN = "1 private chat left open, because hub never stops or restarts a private chat."


def write_private_record(home, session, pid):
    """hub's record of a chat that is private now, as the launcher's arm writes it, naming the chat's process."""
    home.write_json(os.path.join(home.state, "private_chats", session + ".json"),
                    {"id": session, "state": "running", "pid": pid,
                     "claude_dir": os.path.realpath(os.path.join(home.root, ".claude"))})


def test_a_restart_and_a_shutdown_leave_a_private_chat_open_and_say_so_and_a_crashed_one_does_not_count(world):
    with given("WEB and DOCS run in tmux panes, DOCS is private now, and a crashed private chat left its record"):
        for name in ("WEB", "DOCS"):
            world.start(name, "tmux")
        docs_pid = world.row("DOCS")["pid"]
        write_private_record(world.home, SESSIONS["DOCS"], docs_pid)
        crashed = subprocess.Popen(["true"])
        crashed.wait()
        write_private_record(world.home, CRASHED, crashed.pid)
    with when("the restart is planned"):
        plan = json.loads(world.restart("plan", "--json").stdout)
    with then("the plan names only WEB, since hub's listing hides DOCS"):
        assert [row["name"] for row in plan] == ["WEB"]
    with when("WEB answers ready and the restart runs"):
        world.answer("WEB", "ready")
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("WEB is back, and the report says one private chat was left open and why, without naming it"):
        assert results == {"WEB": "back"}
        assert PRIVATE_LEFT_OPEN in report and "It ends when you close it." in report
        assert "DOCS" not in report and SESSIONS["DOCS"] not in report
    with and_("DOCS still runs as it was, and got no stop"):
        assert world.row("DOCS")["pid"] == docs_pid
        assert steps_of(world.events(started), {"DOCS"}) == []
    with when("the crashed chat's record says running again, since WEB's new start swept it, and the shutdown runs "
              "after WEB answers ready for it"):
        write_private_record(world.home, CRASHED, crashed.pid)
        world.answer("WEB", "ready", "--for", "shutdown")
        started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("WEB is stopped, DOCS still runs, and the report says the same about the private chat"):
        assert results["WEB"].startswith("stopped, not resumed")
        assert world.row("DOCS")["pid"] == docs_pid
        assert PRIVATE_LEFT_OPEN in report and "DOCS" not in report


def test_a_restart_brings_back_a_background_chat_whose_last_reply_ended_with_a_question(world):
    with given("DOCS runs in the background and answered ready, and its last reply ended with a question, so the "
               "listing shows it idle and blocked"):
        world.status("DOCS", "blocked", ".state")
        world.start("DOCS", "background")
        world.answer("DOCS", "ready")
        wait_for(lambda: world.row("DOCS").get("state") == "blocked", "DOCS's row to show blocked")
    with when("the restart of DOCS alone runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--only", "DOCS", "--wait", "0.1")
    with then("DOCS is stopped and resumed in the background with no flags, and the report says back"):
        assert steps_of(world.events(started), {"DOCS"}) == [("stop", "DOCS"), ("resume", "DOCS")]
        resumed = [line for line in world.events(started) if line["event"] == "resume" and line["name"] == "DOCS"]
        words = resumed[0]["args"]
        assert words[:words.index("--")] == ["--resume", SESSIONS["DOCS"]]  # after "--" comes the resume prompt
        assert results["DOCS"] == "back" and "- DOCS (background): back" in report


def age_answer(world, name, seconds):
    path = os.path.join(world.home.state, "restart", "answers", SESSIONS[name] + ".json")
    with open(path) as handle:
        data = json.load(handle)
    with open(path, "w") as handle:
        json.dump(dict(data, time=data["time"] - seconds), handle)


def test_an_answer_from_an_earlier_round_counts_for_nothing(world):
    with given("WEB and DOCS run in tmux, and WEB answered ready with --jobs-may-stop 20 minutes ago, "
               "and every chat is asked first"):
        world.home.step("set", "restart.idle_without_answer", "never")
        for name in ("WEB", "DOCS"):
            world.start(name, "tmux")
        pids = {name: world.record(name)["pid"] for name in ("WEB", "DOCS")}
        world.answer("WEB", "ready", "--jobs-may-stop")
        age_answer(world, "WEB", 20 * 60)
    with when("the plan is read"):
        plan = {row["name"]: row for row in json.loads(world.restart("plan", "--json").stdout)}
    with then("the old answer does not count, so WEB is still to be asked and may not stop its work"):
        assert plan["WEB"]["why"] == "it is asked first" and plan["WEB"]["jobs_may_stop"] is False
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("WEB is left running, because it did not answer ready in this round"):
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == []
        assert results["WEB"] == "it did not answer ready" and world.record("WEB")["pid"] == pids["WEB"]
    with given("WEB answers hold now, and a restart of WEB alone is cut off during its upgrade"):
        world.answer("WEB", "hold", "the tests still run")
        hangs = os.path.join(world.chats, "update-hangs")
        open(hangs, "w").close()
        started = time.time()
        world.restart("run", "--upgrade", "--only", "WEB", "--wait", "0.1")
        wait_for(lambda: [line for line in world.events(started) if line["event"] == "upgrade"], "the upgrade")
        run_pid = int(open(os.path.join(world.home.state, "restart", "lock")).read())
        os.kill(run_pid, 9)
        wait_for(lambda: has_ended(run_pid), "the run to be gone")
        os.unlink(hangs)
    with when("the next restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("WEB's answer went with the run that was cut off, so WEB is left running as a chat that did not answer"):
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == []
        assert results["WEB"] == "it did not answer ready" and world.record("WEB")["pid"] == pids["WEB"]
    with when("WEB answers ready in this round, and the restart runs"):
        world.answer("WEB", "ready")
        started, report, results = world.run_to_end("--no-upgrade", "--only", "WEB", "--wait", "0.1")
    with then("WEB restarts"):
        assert steps_of(world.events(started), {"WEB"}) == [("stop", "WEB"), ("resume", "WEB")]
        assert results["WEB"] == "back"
    with and_("the skill's ask starts with the urgent mark, so a message hook on the asking side sends it at once"):
        with open(os.path.join(REPO, "plugins", "hub", "parts", "restart", "skill", "SKILL.md")) as handle:
            step = next(line for line in handle if line.startswith("2. "))
        with open(os.path.join(REPO, "plugins", "hub", "parts", "restart", "text", "restart_ask.md")) as handle:
            ask = handle.read()
        assert "Start the message with `[urgent] `" in step and "`<part>/text/restart_ask.md`" in step
        assert ask.startswith("May I restart you?")
    with and_("the ask and the answer rules hold only for what can not be continued after the restart, say that "
              "anything else is no reason, and send a watcher such as a CI wait to ready, stopped and started again "
              "after the restart"):
        with open(os.path.join(REPO, "plugins", "hub", "parts", "restart", "skill", "SKILL.md")) as handle:
            skill = handle.read()
        answers = skill.split("## When you are asked whether you may be restarted or shut down", 1)[1]
        until = ("If you know when it will be safe, run `python3 <part>/restart.py hold --until <time> <why>`, such as "
                 "`--until 18:00`, so the hold counts only until then.")
        assert ("If stopping now would lose something that you could not continue after the restart, run "
                "`python3 <part>/restart.py hold <why>` instead. " + until + " Anything else is no reason to hold. "
                "Files and other apps stay as they are when you stop.") in ask
        assert "started again after the restart" in ask and until in answers
        assert "ready` when you or a later chat could continue everything after a stop." in answers
        assert ("hold <why>` only when a stop would lose something that you could not continue after the restart, or, "
                "for a shutdown, that a later chat could not continue from your notes.") in answers
        assert "Anything else is no reason to hold. Files and other apps stay as they are when you stop." in answers
        for words in (ask, answers):
            assert not re.search(r"\btabs?\b|unsent form|page's title", words, re.IGNORECASE)
        assert "loop that waits for CI" in answers and "It is no reason to hold." in answers
        assert "answer ready with `--jobs-may-stop`, and start it again after the restart" in answers


def processes_named(path):
    """Pids of the processes whose program is path, from /proc on Linux (the test image has no ps), else ps."""
    if os.path.isdir("/proc/self"):
        found = []
        for name in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{name}/cmdline", "rb") as handle:
                    if handle.read().split(b"\0")[:1] == [path.encode()]:
                        found.append(int(name))
            except OSError:
                continue
        return found
    listed = subprocess.run(["ps", "-ax", "-o", "pid=,command="], capture_output=True, text=True).stdout
    return [int(line.split()[0]) for line in listed.splitlines() if line.split()[1:2] == [path]]


def processes_mentioning(text):
    """The pids of processes whose command line contains text, except this one. Reads /proc on Linux, else ps."""
    if os.path.isdir("/proc/self"):
        found = []
        for name in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{name}/cmdline", "rb") as handle:
                    if text.encode() in handle.read():
                        found.append(int(name))
            except OSError:
                continue
    else:
        listed = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True, text=True).stdout
        found = [int(line.split()[0]) for line in listed.splitlines() if text in line]
    return [pid for pid in found if pid != os.getpid()]


def test_a_resume_that_fails_never_leaves_a_later_chat_down(world, tmp_path):
    with given("API runs in the background in its own folder, DOCS and WEB run in tmux, and all answered ready"):
        folder = str(tmp_path / "api-folder")
        os.makedirs(folder)
        world.start("API", "background", cwd=folder)
        for name in ("DOCS", "WEB"):
            world.start(name, "tmux")
        for name in ("API", "DOCS", "WEB"):
            world.answer(name, "ready")
    with and_("the Claude Code upgrade will wait until the test lets it go"):
        hangs = os.path.join(world.chats, "update-hangs")
        open(hangs, "w").close()
    with when("the restart runs with --upgrade and stops both chats"):
        started = time.time()
        printed = world.restart("run", "--upgrade", "--wait", "0.1").stdout
        report_path = printed.split("Report: ", 1)[1].split()[0]
        wait_for(lambda: [line for line in world.events(started) if line["event"] == "upgrade"], "the upgrade")
    with and_("API's folder turns into a file before the resume, so its resume fails"):
        shutil.rmtree(folder)
        open(folder, "w").close()
    with and_("a Claude program that hub has no record of starts in DOCS's tab"):
        other = str(tmp_path / "other-bin" / "claude")
        os.makedirs(os.path.dirname(other))
        os.symlink(shutil.which("sleep"), other)
        wait_for(lambda: not world.row("DOCS"), "DOCS to exit")
        world.type("DOCS", f"{other} 600")
        wait_for(lambda: processes_named(other), "the other Claude program to run")
        os.unlink(hangs)
        result = os.path.join(os.path.dirname(report_path), "result.json")
        wait_for(lambda: os.path.exists(result), "the run to end", seconds=120)
        with open(result) as handle:
            results = json.load(handle)["results"]
        with open(report_path) as handle:
            report = handle.read()
    with then("nothing is typed into DOCS's tab, and DOCS is named NOT BACK with the reason"):
        assert results["DOCS"].startswith("NOT BACK") and "another chat runs in its tab" in results["DOCS"]
        assert "claude --resume" not in world.screen("DOCS")
        assert ("resume", "DOCS") not in steps_of(world.events(started), {"DOCS"})
    with and_("WEB, after API and DOCS in the order, still comes back"):
        assert results["WEB"] == "back"
        assert ("resume", "WEB") in steps_of(world.events(started), {"WEB"})
    with and_("API is named NOT BACK with the command that resumes it, in the results and in the report"):
        assert results["API"].startswith("NOT BACK") and "--resume " + SESSIONS["API"] in results["API"]
        assert "- API (background): NOT BACK" in report
        assert "not back yet" in report and "- API: cd " in report


def has_ended(pid):
    """Whether pid has exited. In docker pytest is PID 1 and never reaps, so a zombie counts as ended."""
    try:
        os.kill(pid, 0)
    except OSError:
        return True
    if os.path.exists(f"/proc/{pid}/stat"):
        with open(f"/proc/{pid}/stat") as handle:
            stat = handle.read()
        return stat[stat.rindex(")") + 2:].split()[0] == "Z"
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True,
                          text=True).stdout.strip().startswith("Z")


# how hub reads a process that has exited but is not reaped yet

FAKE_PS = '#!/bin/sh\necho "$* LC_ALL=$LC_ALL TZ=$TZ" >> "$HUB_FAKE_PS_CALLS"\nprintf "%s\\n" "$HUB_FAKE_PS_STAT"\n' \
          'exit "$HUB_FAKE_PS_EXIT"\n'


def proc_stat(pid, state, threads):
    """A /proc/<pid>/stat line as Linux writes it, for a process whose name holds a space and a bracket."""
    fields = ["0"] * 50
    fields[0], fields[17] = state, str(threads)
    return f"{pid} (garden) sensor) " + " ".join(fields) + "\n"


def fake_proc(patch, stats):
    """A /proc that is a folder, where /proc/<pid>/stat reads as stats gives it, and a pid it does not hold cannot be
    read."""
    real_isdir, real_open = os.path.isdir, builtins.open

    def opened(path, *args, **options):
        found = re.fullmatch(r"/proc/(\d+)/stat", str(path))
        if not found:
            return real_open(path, *args, **options)
        if int(found.group(1)) not in stats:
            raise FileNotFoundError(path)
        return io.StringIO(stats[int(found.group(1))])

    patch.setattr(os.path, "isdir", lambda path: path == "/proc/self" or real_isdir(path))
    patch.setattr(builtins, "open", opened)


def no_proc(patch):
    """No /proc, as on macOS."""
    real_isdir = os.path.isdir
    patch.setattr(os.path, "isdir", lambda path: not str(path).startswith("/proc") and real_isdir(path))


def fake_ps(patch, folder, stat, code):
    """A ps first on PATH that prints stat and exits with code, and notes its arguments and settings in
    <folder>/calls."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "ps"), "w") as handle:
        handle.write(FAKE_PS)
    os.chmod(os.path.join(folder, "ps"), 0o755)
    patch.setenv("PATH", folder + os.pathsep + os.environ["PATH"])
    patch.setenv("HUB_FAKE_PS_CALLS", os.path.join(folder, "calls"))
    patch.setenv("HUB_FAKE_PS_STAT", stat)
    patch.setenv("HUB_FAKE_PS_EXIT", str(code))


def ps_calls(folder):
    path = os.path.join(folder, "calls")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return handle.read().splitlines()


def test_hub_counts_a_process_as_a_zombie_only_when_a_read_that_works_shows_nothing_of_it_left_running(
        monkeypatch, tmp_path):
    sessions = load_restart().sessions
    with given("a /proc with one stat line for each state, and a ps first on PATH that would say Z"):
        stats = {4201: proc_stat(4201, "Z", 1), 4202: proc_stat(4202, "Z", 3), 4203: proc_stat(4203, "R", 1),
                 4204: "4204 (garden"}
        with monkeypatch.context() as patch:
            fake_proc(patch, stats)
            fake_ps(patch, str(tmp_path / "proc-bin"), "Z", 0)
            with then("only state Z with one thread left is a zombie"):
                assert sessions.is_zombie(4201)
            with and_("Z with threads that still run, as ps shows Zl, a running process, a cut-off line and a pid "
                      "whose stat cannot be read are not, and ps is never asked"):
                assert [sessions.is_zombie(pid) for pid in (4202, 4203, 4204, 4205)] == [False] * 4
                assert ps_calls(str(tmp_path / "proc-bin")) == []
    with given("no /proc, as on macOS, and a ps first on PATH"):
        answers = {}
        for name, stat, code in (("zombie", "Z", 0), ("stopped", "T", 0), ("sleeping", "Ss", 0),
                                 ("failed with Z", "Z", 1), ("failed", "", 1)):
            folder = str(tmp_path / name.replace(" ", "-"))
            with monkeypatch.context() as patch:
                no_proc(patch)
                fake_ps(patch, folder, stat, code)
                answers[name] = (sessions.is_zombie(4301), ps_calls(folder))
    with then("a ps that exits 0 with a stat that starts with Z is a zombie, read once in C and UTC"):
        assert answers["zombie"] == (True, ["-o stat= -p 4301 LC_ALL=C TZ=UTC"]), answers
    with and_("a stopped or sleeping process is not, and neither is a ps that fails, even when it printed Z"):
        assert [answers[name][0] for name in ("stopped", "sleeping", "failed with Z", "failed")] == [False] * 4, \
            answers
    with and_("a pid that is not a number above 0 is never a zombie"):
        assert [sessions.is_zombie(pid) for pid in (0, -1, None, "4301", True)] == [False] * 5


def test_restart_counts_a_zombie_child_as_ended_and_a_stopped_one_or_one_whose_main_thread_alone_ended_as_running(
        monkeypatch):
    restart = load_restart()
    with given("a child that has exited and that nothing reaps yet, and a child stopped with SIGSTOP"):
        zombie = subprocess.Popen(["true"])
        stopped = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        os.kill(stopped.pid, signal.SIGSTOP)
        wait_for(lambda: process_state(zombie.pid).startswith("Z"), "the child to exit")
        wait_for(lambda: process_state(stopped.pid).startswith("T"), "the child to stop")
        with then("hub's zombie check and restart both count the zombie as ended"):
            assert restart.sessions.is_zombie(zombie.pid)
            assert not restart.runs(zombie.pid)
        with and_("restart counts the stopped child as running"):
            assert not restart.sessions.is_zombie(stopped.pid)
            assert restart.runs(stopped.pid)
        with when("/proc shows the stopped child as Z with three threads, as for a process whose main thread alone "
                  "ended"):
            with monkeypatch.context() as patch:
                fake_proc(patch, {stopped.pid: proc_stat(stopped.pid, "Z", 3)})
                with then("restart still counts it as running"):
                    assert restart.runs(stopped.pid)
    finally:
        os.kill(stopped.pid, signal.SIGKILL)
        stopped.wait()
        zombie.wait()


def process_state(pid):
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def restart_lines(world):
    lines = world.home.step("doctor").stdout.splitlines()
    return [line for line in lines if line.split(": ", 2)[1:2] == ["restart"]]


def test_the_doctor_says_what_a_restart_would_do_and_names_the_chats_a_cut_off_run_left_down(world):
    with given("WEB runs in a tmux pane and API in a plain terminal, and every chat is asked first"):
        world.home.step("set", "restart.idle_without_answer", "never")
        world.start("WEB", "tmux")
        world.start("API", "plain")
    with when("the user runs hub doctor"):
        [line, release_line] = restart_lines(world)
    with then("one note says the listing works, WEB could come back in tmux, and API would be left with its reason"):
        assert line.startswith("note: restart: the chat listing works.")
        assert release_line.startswith("note: ") and "release watch" in release_line
        assert "WEB (tmux). Each one is asked first." in line
        assert "It leaves API, because its terminal is not an iTerm tab or tmux pane" in line
    with given("WEB answered ready, and the Claude Code upgrade will hang"):
        world.answer("WEB", "ready")
        hangs = os.path.join(world.chats, "update-hangs")
        open(hangs, "w").close()
    with when("the restart runs with --upgrade and stops WEB"):
        printed = world.restart("run", "--upgrade", "--wait", "0.1").stdout
        report = printed.split("Report: ", 1)[1].split()[0]
        wait_for(lambda: [line for line in world.events() if line["event"] == "upgrade"], "the upgrade to start")
        lock = os.path.join(world.home.state, "restart", "lock")
        run_pid = int(open(lock).read())
    with then("the doctor says a restart runs now, and where its report goes"):
        [line] = [line for line in restart_lines(world) if "runs now" in line]
        assert line.startswith("note: ") and f"pid {run_pid}" in line and report in line
    with when("the run is cut off before it brings WEB back"):
        os.kill(run_pid, 9)
        wait_for(lambda: not world.row("WEB") and has_ended(run_pid), "the run and WEB to be gone")
        os.unlink(hangs)
    with then("the doctor warns that WEB is down, and gives the file with its resume command"):
        [line] = [line for line in restart_lines(world) if "did not bring" in line]
        stopped = os.path.join(os.path.dirname(report), "stopped.json")
        assert line.startswith("warning: ") and "WEB" in line and stopped in line
        with open(stopped) as handle:
            command = json.load(handle)["WEB"]
        assert "--resume " + SESSIONS["WEB"] in command
    with when("the user resumes WEB with that command in a new pane"):
        world.open_pane("WEB", "tmux")
        world.type("WEB", command)
        wait_for(lambda: world.record("WEB"), "WEB to run again")
    with then("the doctor no longer warns, and says the run was cut off with every chat back"):
        lines = restart_lines(world)
        assert not [line for line in lines if line.startswith("warning: ")]
        [line] = [line for line in lines if "cut off" in line]
        assert line.startswith("note: ") and "restart.log" in line
    with when("the next restart runs to its end"):
        world.answer("WEB", "ready")
        _started, _report, results = world.run_to_end("--wait", "0.1")
        assert results["WEB"] == "back"
    with then("the doctor names the newest report"):
        lines = restart_lines(world)
        assert not [line for line in lines if line.startswith("warning: ") or "cut off" in line]
        assert [line for line in lines if "the last restart ended" in line and "report.md" in line]


def run_log(begun):
    with open(os.path.join(os.path.dirname(begun[1]), "restart.log")) as handle:
        return handle.read()


def set_busy(world, name):
    world.status(name, "busy")
    wait_for(lambda: (world.row(name) or {}).get("status") == "busy", f"{name} to be busy")


def end_turn(world, name):
    """Let the chat's turn end, which runs hub's Stop hook check in it. Returns when the hook has run."""
    since = time.time()
    world.status(name, "idle")
    wait_for(lambda: [line for line in world.events(since) if line["event"] == "turn-end" and line["name"] == name],
             f"{name}'s turn to end")
    return time.time()


def end_turn_and_wake(world, name):
    """Let the chat's turn end, and let a new one start by itself a second later, well inside the settle window.

    The chat wakes itself. Setting it busy from here would come too late on a slow machine."""
    world.status(name, "1", ".next-turn")
    end_turn(world, name)
    wait_for(lambda: (world.row(name) or {}).get("status") == "busy", f"{name} to wake")


def touched(world, name):
    """The stop, sent and resume events of a chat."""
    return [line["event"] for line in world.events() if line["event"] in ("stop", "sent", "resume")
            and line.get("name") == name]


class FakeMod(threading.Thread):
    """hub's mod in one fake chat, as far as a restart can see it: the chat's status in the listing.

    It looks at the chat's stopping marker, state/restart/stopping/<session>.json, every 0.1 s, and records each
    marker it sees with the time it first saw it (marks). While a marker is live and the mod's own dialog is open,
    it closes the dialog after closes_after seconds, which turns the chat idle (closed). With reopens, it opens its
    dialog at each new turn end of the chat unless a live marker is there, which turns the chat waiting (opened).
    closes_after None stands for a dialog the mod did not open, such as the model's own question: it is never
    closed.
    """

    def __init__(self, world, name, closes_after=0.3, reopens=False):
        super().__init__(daemon=True)
        self.world, self.name, self.closes_after, self.reopens = world, name, closes_after, reopens
        self.marker = os.path.join(world.home.state, "restart", "stopping", SESSIONS[name] + ".json")
        self.marks, self.opened, self.closed = [], [], []
        self.dialog_open = False
        self.turn_ends = len(self.turn_end_events())
        self.halt = threading.Event()
        world.mods.append(self)
        self.start()

    def turn_end_events(self):
        return [line for line in self.world.events() if line["event"] == "turn-end" and line["name"] == self.name]

    def read_marker(self):
        try:
            with open(self.marker) as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def run(self):
        live_since = None
        while not self.halt.wait(0.1):
            data = self.read_marker()
            if data and (not self.marks or self.marks[-1][1] != data):
                self.marks.append((time.time(), data))
            live = bool(data) and float(data.get("until") or 0) > time.time()
            live_since = (live_since or time.time()) if live else None
            if live and self.dialog_open and self.closes_after is not None and \
                    time.time() - live_since >= self.closes_after:
                self.world.status(self.name, "idle")
                self.dialog_open = False
                self.closed.append(time.time())
            if self.reopens:
                ends = len(self.turn_end_events())
                if ends > self.turn_ends and not live:
                    self.world.status(self.name, "waiting")
                    self.dialog_open = True
                    self.opened.append(time.time())
                self.turn_ends = ends

    def stop(self):
        self.halt.set()
        self.join(timeout=5)


def test_the_calling_chat_restarts_at_a_safe_turn_end_and_never_loses_its_text(world):
    pending = os.path.join(world.home.state, "restart", "pending")
    world.home.env["HUB_RESTART_SETTLE"] = "6"
    with given("HUB runs busy in tmux, and an earlier run that died left a turn-end mark and a waiting file"):
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        os.makedirs(pending)
        dead = subprocess.Popen(["true"])
        dead.wait()
        with open(os.path.join(pending, "old-session.json"), "w") as handle:
            json.dump({"pid": dead.pid, "session": "old-session", "started": 1}, handle)
        stale = os.path.join(pending, SESSIONS["HUB"] + ".turn_end")
        open(stale, "w").close()
        os.utime(stale, (time.time() - 600, time.time() - 600))
        hub_pid = world.record("HUB")["pid"]
    with when("HUB starts a restart of itself"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "1.9")
        wait_for(lambda: "HUB: not now, busy" in run_log(begun), "the run to look at HUB")
    with then("the old marks are gone, the run waits for HUB's turn, and nothing reached HUB"):
        assert sorted(os.listdir(pending)) == [SESSIONS["HUB"] + ".json"]
        with open(os.path.join(pending, SESSIONS["HUB"] + ".json")) as handle:
            assert handle.read().count('"pid"') == 1
        assert touched(world, "HUB") == []

    with when("HUB's turn ends, and another hook wakes it within the settle window"):
        end_turn_and_wake(world, "HUB")
        time.sleep(7)
    with then("the turn end was marked, but HUB woke up, so no key reached it"):
        assert os.path.exists(stale)
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == hub_pid
        assert "it is checked again when its turn ends" in run_log(begun)

    with when("the user types a draft into HUB's box, and its turn ends with the draft still there"):
        world.type("HUB", "draft words", enter=False)
        end_turn(world, "HUB")
        wait_for(lambda: "taken back" in run_log(begun), "the /exit check to find real text")
        time.sleep(1)
    with then("the draft stays in the box with no /exit after it, and HUB still runs"):
        assert world.box("HUB") == ["❯ draft words"]
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == hub_pid

    with when("the user clears the box, and HUB's next turn ends with the box empty"):
        world.erase("HUB", len("draft words"))
        set_busy(world, "HUB")
        end_turn(world, "HUB")
        started, report, results = world.finish(begun)
    with then("HUB exits and comes back in its pane, and the waiting file is gone"):
        assert touched(world, "HUB") == ["stop", "resume"]
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid
        assert os.listdir(pending) == []

    with given("HUB, back, is busy, and a shell it started runs the tests"):
        world.status("HUB", "npm test", ".jobs")
        set_busy(world, "HUB")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself again, and its turn ends"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "1")
        wait_for(lambda: "HUB: not now, busy" in run_log(begun), "the run to look at HUB")
        ended = end_turn(world, "HUB")
        started, report, results = world.finish(begun)
    with then("HUB is held at once, with its background work named, and only the held line reached its empty box"):
        assert time.time() - ended < 15
        assert results["HUB"].startswith("HELD") and "npm test still running" in results["HUB"]
        assert touched(world, "HUB") == ["stop", "resume", "sent"] and world.record("HUB")["pid"] == hub_pid
        held_line = os.path.join(world.home.plugin, "parts", "restart", "text", "held_line.md")
        with open(held_line, encoding="utf-8") as handle:
            assert [event["text"] for event in world.events(started) if event["event"] == "sent"
                    and event.get("name") == "HUB"] == [" ".join(handle.read().split())]


def test_a_turn_end_marks_a_waiting_restart_without_starting_python(home):
    from test_dispatch_order import AWAKE_PARTS, EveryToolGroup
    with given("restart is on, the other parts that answer every call are off, and a run waits for HUB's turn to end"):
        home.install_without(*AWAKE_PARTS)
        home.step("on", "restart")
        group = EveryToolGroup(home, "Stop", 0)
        pending = os.path.join(home.state, "restart", "pending")
        os.makedirs(pending)
        open(os.path.join(pending, SESSIONS["HUB"] + ".json"), "w").close()
        stop = load_fixture("claude_code", "Stop.json")
        stop.update(cwd=home.work, stop_hook_active=False)
    with when("a reply ends in HUB, and one in WEB"):
        for name in ("HUB", "WEB"):
            result, _seconds = group.send(dict(stop, session_id=SESSIONS[name]))
            assert result.output == {}
    with then("only HUB's turn end is marked, and only the shell and cat started"):
        assert sorted(os.listdir(pending)) == [SESSIONS["HUB"] + ".json", SESSIONS["HUB"] + ".turn_end"]
        assert group.python_starts() == 0 and group.fast_path()


def test_a_dialog_or_text_being_typed_holds_a_chat_at_once_so_the_others_come_back_soon(world):
    with given("API has a question open, DOCS has text in its box, WEB is idle, and HUB has a dialog open"):
        world.status("DOCS", "half", ".typed")
        for name in ("API", "DOCS", "WEB", "HUB"):
            world.start(name, "tmux")
        world.status("API", "waiting")
        world.status("HUB", "waiting")
        for name in ("API", "DOCS", "WEB"):
            world.answer(name, "ready")
        pids = {name: world.record(name)["pid"] for name in ("API", "DOCS", "HUB")}
    with when("HUB runs a restart with an upgrade and a one-minute wait, while the user goes on typing in DOCS"):
        begun = world.begin("--upgrade", "--caller", SESSIONS["HUB"], "--wait", "1")
        for _ in range(15):
            world.type("DOCS", "x", enter=False)
            time.sleep(0.2)
    with then("WEB is back within 20 seconds, as API and DOCS were held at once"):
        resumed = wait_for(lambda: [line for line in world.events(begun[0])
                                    if line["event"] == "resume" and line["name"] == "WEB"], "WEB to come back")
        assert resumed[0]["time"] - begun[0] < 20
    with and_("HUB's own dialog does not hold it: it waits, and restarts once the dialog closes"):
        wait_for(lambda: "HUB: not now, a question dialog is open" in run_log(begun), "the run to wait on HUB")
        world.status("HUB", "idle")
        started, report, results = world.finish(begun)
        assert results["HUB"] == "restarted last (the calling chat): back"
    with and_("API and DOCS were not touched, and the report names each with its reason"):
        assert "a question dialog is open" in results["API"] and results["API"].startswith("HELD")
        assert "text is being typed in its input box" in results["DOCS"]
        assert touched(world, "API") == [] and touched(world, "DOCS") == []
        assert all(world.record(name)["pid"] == pids[name] for name in ("API", "DOCS"))
        assert "/exit" not in world.screen("DOCS")
        assert results["WEB"] == "back"


def stopping_folder(world):
    return os.path.join(world.home.state, "restart", "stopping")


def test_the_coordinator_s_own_job_dialog_closes_for_a_restart_and_the_job_stays_proposed(world):
    with given("API answered ready and takes 2 seconds to exit, HUB is busy, and a timed job waits for the "
               "user's Add"):
        for name in ("API", "HUB"):
            world.start(name, "tmux")
        world.answer("API", "ready")
        world.status("API", "2", ".exit-lag")
        set_busy(world, "HUB")
        event = os.path.join(world.home.state, "schedule", "events", "job-tidy.json")
        os.makedirs(os.path.dirname(event))
        with open(event, "w") as handle:
            json.dump({"id": "job-tidy", "title": "Tidy the notes", "target": "HUB", "session": SESSIONS["HUB"],
                       "work": "tidy the notes", "cron": "0 9 * * *", "proposed": True}, handle)
        with open(event, "rb") as handle:
            saved = handle.read()
        hub_pid = world.record("HUB")["pid"]
    with and_("hub's mod in HUB opens the job dialog at each turn end and closes it for a live marker"):
        mod = FakeMod(world, "HUB", reopens=True)
    with when("HUB runs a restart, and its turn ends while API stops, so the dialog is open before HUB's marker"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "1")
        wait_for(lambda: "API: stopping" in run_log(begun), "the run to stop API")
        end_turn(world, "HUB")
        wait_for(lambda: mod.opened, "the job dialog to open in HUB")
        _started, _report, results = world.finish(begun)
    with then("HUB restarted last and came back, and API came back"):
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert results["API"] == "back"
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid
    with and_("the mod saw HUB's marker while its dialog was open, and closed that dialog"):
        assert mod.marks and mod.opened[0] < mod.marks[0][0] <= mod.closed[0]
        assert "HUB: not now, hub's own dialog may be closing" in run_log(begun)
    with and_("the job is still proposed, byte for byte, and no marker is left"):
        with open(event, "rb") as handle:
            assert handle.read() == saved
        assert os.listdir(stopping_folder(world)) == []


def test_turn_ends_while_the_coordinator_waits_for_its_restart_open_no_new_job_dialog(world):
    with given("HUB is busy, hub's mod in HUB opens its job dialog at each turn end unless a live marker is there, "
               "and HUB's next turn starts by itself a second after its turn ends"):
        world.start("HUB", "tmux")
        set_busy(world, "HUB")
        mod = FakeMod(world, "HUB", reopens=True)
    with when("HUB runs a restart, and two of its turns end while the run waits for it"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "1")
        wait_for(lambda: "HUB: not now, busy" in run_log(begun), "the run to look at HUB")
        world.status("HUB", "1", ".next-turn")
        end_turn(world, "HUB")
        wait_for(lambda: (world.row("HUB") or {}).get("status") == "busy", "HUB to wake")
        end_turn(world, "HUB")
        _started, _report, results = world.finish(begun)
    with then("no dialog opened, so HUB stopped at its second turn end and came back"):
        assert "HUB: not now, a question dialog is open" not in run_log(begun)
        assert mod.opened == [] and mod.marks
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert os.listdir(stopping_folder(world)) == []


def test_the_model_s_own_question_still_holds_a_chat_and_its_marker_goes_as_soon_as_it_is_held(world):
    api_marker = os.path.join(stopping_folder(world), SESSIONS["API"] + ".json")
    with given("API answered ready but its model asks a question, and HUB's model asks one too"):
        for name in ("API", "HUB"):
            world.start(name, "tmux")
        world.answer("API", "ready")
        for name in ("API", "HUB"):
            world.status(name, "waiting")
        pids = {name: world.record(name)["pid"] for name in ("API", "HUB")}
    with and_("hub's mod in each chat has no dialog of its own to close"):
        mods = {name: FakeMod(world, name, closes_after=None) for name in ("API", "HUB")}
    with when("HUB runs a restart with a short wait"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.1")
        wait_for(lambda: "API: held" in run_log(begun), "API to be held")
        marker_left = os.path.exists(api_marker)
        _started, _report, results = world.finish(begun)
    with then("API waited out the short grace for hub's own dialog, then was held with its question untouched"):
        lines = run_log(begun)
        grace = "API: waiting, hub's own dialog may be closing"
        assert grace in lines and lines.index(grace) < lines.index("API: held")
        assert results["API"].startswith("HELD") and "a question dialog is open" in results["API"]
        assert touched(world, "API") == [] and world.record("API")["pid"] == pids["API"]
    with and_("API's marker was there while it was checked, and gone once it was held"):
        assert mods["API"].marks and not marker_left
    with and_("HUB is held when its wait ends, as before, and no marker is left"):
        assert results["HUB"].startswith("HELD") and "a question dialog is open" in results["HUB"]
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == pids["HUB"]
        assert mods["HUB"].marks and os.listdir(stopping_folder(world)) == []


def test_a_failed_or_killed_restart_hides_no_dialog_for_good(world):
    api_marker = os.path.join(stopping_folder(world), SESSIONS["API"] + ".json")
    fails = os.path.join(world.chats, "listing-fails")
    with given("API answered ready but is busy, and hub's mod in API records the markers it sees"):
        world.start("API", "tmux")
        world.answer("API", "ready")
        set_busy(world, "API")
        mod = FakeMod(world, "API", closes_after=None)
    with when("a restart runs, and the chat listing starts failing once API's marker is there"):
        begun = world.begin("--no-upgrade", "--wait", "0.1")
        wait_for(lambda: mod.marks, "API's marker")
        open(fails, "w").close()
        _started, _report, results = world.finish(begun)
        os.unlink(fails)
    with then("API is held, and no marker file is left"):
        assert results["API"].startswith("HELD")
        assert os.listdir(stopping_folder(world)) == []
    with when("the next restart is killed while it waits on busy API"):
        world.answer("API", "ready")
        world.begin("--no-upgrade", "--wait", "0.1")
        wait_for(lambda: os.path.exists(api_marker), "API's marker")
        run_pid = int(open(os.path.join(world.home.state, "restart", "lock")).read())
        os.kill(run_pid, signal.SIGKILL)
        wait_for(lambda: has_ended(run_pid), "the run to be gone")
    with then("its marker stays, but it ends by the end of API's wait plus the stop's margin"):
        with open(api_marker) as handle:
            data = json.load(handle)
        assert data["pid"] == run_pid
        margin = float(TIMINGS["HUB_RESTART_SETTLE"]) * 2 + float(TIMINGS["HUB_RESTART_EXIT_WAIT"])
        assert data["written"] + 6 <= data["until"] <= data["written"] + 6 + margin


def test_a_chat_that_is_down_shows_its_command_at_once_and_one_back_by_hand_is_left_alone(world):
    with given("DOCS and LOBBY are idle, WEB is busy, and HUB runs the restart, each in tmux"):
        for name in ("DOCS", "LOBBY", "WEB", "HUB"):
            world.start(name, "tmux")
        set_busy(world, "WEB")
        for name in ("DOCS", "LOBBY", "WEB"):
            world.answer(name, "ready")
        hub_pid = world.record("HUB")["pid"]
    with when("the restart with an upgrade has stopped DOCS and LOBBY and waits on busy WEB"):
        begun = world.begin("--upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        assert touched(world, "DOCS") == ["stop"] and touched(world, "LOBBY") == ["stop"]
    with and_("the user closes LOBBY's tab"):
        world.close_tab("LOBBY")
    with then("the log and report.md give LOBBY's resume command before the run ends"):
        command = f"claude --resume {SESSIONS['LOBBY']} -n LOBBY"
        wait_for(lambda: os.path.exists(begun[1]) and command in open(begun[1]).read(), "LOBBY's command")
        assert "LOBBY: its tab was not found this time" in run_log(begun)
        assert not os.path.exists(os.path.join(os.path.dirname(begun[1]), "result.json"))
    with when("the user resumes DOCS by hand in its pane, exits HUB by hand, and then WEB too"):
        world.type("DOCS", f"cd {world.home.work} && claude --resume {SESSIONS['DOCS']} -n DOCS")
        wait_for(lambda: "DOCS: back, resumed by hand" in run_log(begun), "the run to see DOCS back")
        world.type("HUB", "/exit")
        world.type("WEB", "/exit")
        started, report, results = world.finish(begun)
    with then("DOCS is left as it is, with no second copy started"):
        assert results["DOCS"] == "back, resumed by hand"
        assert touched(world, "DOCS") == ["stop", "resume"]
    with and_("WEB's command is in the report, with nothing typed for it"):
        assert results["WEB"].startswith("it exited by hand") and \
            f"claude --resume {SESSIONS['WEB']} -n WEB" in results["WEB"]
        assert touched(world, "WEB") == ["stop"]
    with and_("LOBBY, whose tab never came back, is named NOT BACK with its command, once the normal resume tried"):
        assert results["LOBBY"].startswith("NOT BACK, nothing was typed because its tab is gone") \
            and command in results["LOBBY"]
    with and_("HUB, which exited by hand, is resumed in its pane although a step failed"):
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid


def test_typed_text_does_not_hide_background_work_from_the_calling_chat(world):
    with given("HUB runs in tmux with grey suggestion text in its box and a shell still running"):
        world.status("HUB", "a grey suggestion", ".typed")
        world.status("HUB", "npm test", ".jobs")
        world.start("HUB", "tmux")
        hub_pid = world.record("HUB")["pid"]
    with when("HUB restarts itself without saying its work may stop"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.3")
    with then("it is held for the background work and never gets /exit"):
        assert results["HUB"].startswith("HELD") and "npm test still running" in results["HUB"]
        assert touched(world, "HUB") == [] and world.record("HUB")["pid"] == hub_pid
        assert "/exit" not in world.screen("HUB")


def test_a_chat_listed_busy_for_work_it_released_is_stopped_only_once_its_turn_is_over(world):
    chats = ("WEB", "API", "DOCS", "LOBBY", "MAIL", "HUB")
    with given("six chats whose own work still runs, so the listing says busy for each, also after its turn"):
        for name in chats:
            world.status(name, "4 background tasks" if name == "WEB" else "3 shells", ".own-work")
            world.start(name, "tmux")
            wait_for(lambda name=name: (world.row(name) or {}).get("status") == "busy", f"{name} to be listed busy")
        before = {name: world.record(name)["pid"] for name in chats}
    with and_("WEB's turn is over, API is in the middle of one, DOCS did not release its shells, LOBBY's terminal "
              "cuts the footer before the place of esc to interrupt, and MAIL and HUB wake up while /exit is typed, "
              "one by a message and one with a reply that streams with no spinner"):
        world.status("API", "busy")
        world.status("LOBBY", "32", ".footer-cut")
        world.status("MAIL", "› Message from WEB", ".wakes")
        world.status("HUB", "● The build is done.", ".wakes")
        wait_for(lambda: "esc to interrupt" in world.screen("API"), "API's turn on its screen")
        wait_for(lambda: "3 shells · …" in world.screen("LOBBY"), "LOBBY's cut footer")
    with when("each answers ready, all but DOCS with --jobs-may-stop, and the restart runs"):
        for name in chats:
            world.answer(name, "ready", *(() if name == "DOCS" else ("--jobs-may-stop",)))
        started, report, results = world.run_to_end("--wait", "0.05")
    with then("WEB is restarted"):
        assert results["WEB"] == "back"
        assert touched(world, "WEB") == ["stop", "resume"]
    with and_("API, DOCS and LOBBY are held, and no key reached them"):
        for name in ("API", "DOCS", "LOBBY"):
            assert results[name] == "HELD, not restarted: busy", name
            assert world.record(name)["pid"] == before[name] and world.box(name) == ["❯"], name
    with and_("MAIL and HUB got no Return, and /exit was taken back from each box"):
        for name in ("MAIL", "HUB"):
            assert results[name].startswith("HELD") and "(busy); /exit was taken back" in results[name], name
            assert touched(world, name) == [] and world.record(name)["pid"] == before[name], name
            assert world.box(name) == ["❯"], name

    with given("API and HUB are each in the middle of a turn, and release their shells for a shutdown"):
        os.unlink(os.path.join(world.chats, "status", "HUB.wakes"))
        wait_for(lambda: "esc to interrupt" in world.screen("HUB"), "HUB's turn on its screen")
        for name in ("API", "HUB"):
            world.answer(name, "ready", "--for", "shutdown", "--jobs-may-stop")
    with when("HUB starts the shutdown, which waits for API until its turn ends and then for HUB"):
        begun = world.begin("--only", "API,HUB", "--caller", SESSIONS["HUB"], "--wait", "1", verb="shutdown")
        wait_for(lambda: "API: waiting, busy" in run_log(begun), "the run to look at API")
        assert touched(world, "API") == []
        end_turn(world, "API")
        wait_for(lambda: "HUB: not now, busy" in run_log(begun), "the run to look at HUB")
        assert touched(world, "HUB") == []
        end_turn(world, "HUB")
        started, report, results = world.finish(begun)
    with then("both were stopped after their turns, although the listing said busy to the end"):
        assert results["API"].startswith("stopped, not resumed"), results
        assert results["HUB"].startswith("stopped last (the calling chat), not resumed"), results
        assert touched(world, "API") == ["stop"] and touched(world, "HUB") == ["stop"]


def test_one_failed_tab_lookup_does_not_stop_a_chat_from_being_resumed(world):
    with given("DOCS runs in an iTerm tab, HUB in tmux calls the restart, and WEB is busy"):
        for name, where in (("DOCS", "iterm"), ("WEB", "tmux"), ("HUB", "tmux")):
            world.start(name, where)
        set_busy(world, "WEB")
        for name in ("DOCS", "WEB"):
            world.answer(name, "ready")
        iterm_file = os.path.join(world.tools, "iterm.json")
        listing = open(iterm_file).read()
    with when("DOCS is stopped, and the next look at iTerm finds nothing, as when osascript fails"):
        begun = world.begin("--upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        assert touched(world, "DOCS") == ["stop"]
        open(iterm_file, "w").write("[]")
        wait_for(lambda: "DOCS: its tab was not found this time" in run_log(begun), "the failed lookup")
        open(iterm_file, "w").write(listing)
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    with then("DOCS is still resumed at the end, and was not marked as not back"):
        assert touched(world, "DOCS") == ["stop", "resume"]
        assert results["DOCS"] in ("back", "back, renamed")


def test_the_plan_finds_iterm_tabs_from_what_iterm_prints_and_leaves_them_to_a_restart_by_hand_when_iterm_is_missing(
        world):
    with given("DOCS runs in an iTerm tab, WEB in a tmux pane that iTerm also lists, and HUB in tmux"):
        for name, where in (("DOCS", "iterm"), ("WEB", "tmux"), ("HUB", "tmux")):
            world.start(name, where)
        listed = world.iterm + [["ITERM-WEB", world.panes["WEB"][2]]]
        with open(os.path.join(world.tools, "iterm.json"), "w") as handle:
            json.dump(listed, handle)

    def planned():
        rows = json.loads(world.restart("plan", "--json", "--caller", SESSIONS["HUB"]).stdout)
        return {row["name"]: (row["terminal"], row["action"], row["why"]) for row in rows}

    with when("HUB plans the restart"):
        found = planned()
    with then("DOCS is an iTerm tab to restart in place, and WEB stays in tmux, which is looked at first"):
        assert found["DOCS"][:2] == ("iterm", "restart")
        assert found["WEB"][:2] == ("tmux", "restart")
    with when("osascript says iTerm is missing"):
        error = os.path.join(world.tools, "osascript-error.txt")
        with open(error, "w") as handle:
            handle.write("execution error: Can't get application \"iTerm2\". (-2700)")
        failed = planned()
    with then("DOCS is left to a restart by hand, since it is not in an iTerm tab or tmux pane hub can find"):
        assert failed["DOCS"][:2] == ("plain", "leave") and failed["DOCS"][2] == load_restart().NOT_TYPABLE
    with and_("WEB is still found in tmux"):
        assert failed["WEB"][:2] == ("tmux", "restart")
    with when("iTerm runs no sessions"):
        os.remove(error)
        with open(os.path.join(world.tools, "iterm.json"), "w") as handle:
            json.dump([], handle)
        empty = planned()
    with then("DOCS is held for the same reason"):
        assert empty["DOCS"][:2] == ("plain", "leave") and "iTerm tab" in empty["DOCS"][2]


def test_the_calling_chat_is_not_typed_into_when_something_else_runs_in_its_tab(world):
    with given("WEB is busy, HUB runs the restart, and the user exits HUB by hand and starts a command there"):
        for name in ("WEB", "HUB"):
            world.start(name, "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.type("HUB", "cat - made-up-password")
        server, pane, _tty = world.panes["HUB"]
        wait_for(lambda: world.tmux(server, "display-message", "-p", "-t", pane, "#{pane_current_command}") == "cat",
                 "the command to run in HUB's tab")
        world.status("WEB", "idle")
    with when("the run ends"):
        started, report, results = world.finish(begun)
    with then("nothing was typed after the command, and report.md gives the resume line"):
        assert results["HUB"].startswith("NOT RESUMED") and f"claude --resume {SESSIONS['HUB']}" in results["HUB"]
        assert results["HUB"] in report
        assert "claude --resume" not in world.screen("HUB")
    with and_("the log names the command, but not its arguments, which can hold a password"):
        assert "not typed, cat runs in its tab" in run_log(begun)
        assert "made-up-password" not in run_log(begun) + report + json.dumps(results)
        assert "resume" not in touched(world, "HUB")


def test_the_calling_chat_comes_back_after_its_own_exit_although_login_and_old_jobs_share_its_tab(world):
    with given("HUB runs in an iTerm tab that also holds login and a job left in the background, and DOCS is idle"):
        world.start("DOCS", "tmux")
        world.answer("DOCS", "ready")
        world.start("HUB", "iterm", leftovers=True)
        hub_pid = world.record("HUB")["pid"]
        left = wait_for(lambda: len(world.leftovers_on("HUB")) == 2 and world.leftovers_on("HUB"), "the leftovers")
        assert sorted(os.path.basename(words.split()[0]) for _state, words in left) == ["login", "sleep"]
        assert not [state for state, _words in left if "+" in state]
    with when("HUB restarts itself"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.3")
    with then("the run's own /exit stops HUB, and HUB is resumed in its tab although those programs still run"):
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert touched(world, "HUB") == ["stop", "resume"]
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid
        assert len(world.leftovers_on("HUB")) == 2
        assert results["DOCS"] == "back"


def test_the_calling_chat_exited_by_hand_is_resumed_when_only_a_shell_is_in_front(world):
    with given("WEB is busy, HUB runs the restart in a tab that also holds login and an old background job"):
        world.start("WEB", "tmux")
        world.start("HUB", "tmux", leftovers=True)
        wait_for(lambda: len(world.leftovers_on("HUB")) == 2, "the leftovers")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
        hub_pid = world.record("HUB")["pid"]
    with when("the user exits HUB by hand while the run waits on WEB, and leaves the shell prompt in front"):
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    with then("HUB is resumed in its tab, as the shell in front is not something else running"):
        assert "HUB: exited by hand, so it is resumed in its tab" in run_log(begun)
        assert results["HUB"] == "restarted last (the calling chat): back"
        assert wait_for(lambda: world.record("HUB"), "HUB's new record")["pid"] != hub_pid


# shutdown: the chats are stopped the same safe way, none comes back, and a tab is closed only when that is safe

def closes(world):
    """The iTerm close scripts osascript got."""
    return [call for call in world.osascript_calls() if "close each_session" in call]


def exit_timings(path):
    """The lines that hub, osascript and the fake chats wrote to $HUB_PROBE_LOG, with the fake chats' stack dumps,
    for a failure message."""
    def text_of(name):
        with open(name) as handle:
            return handle.read()
    try:
        dumps = [(name.split(".")[-2], text_of(name)) for name in sorted(glob.glob(path + ".*.stacks"))]
        stacks = [f"Stack dumps of fake chat {pid}:\n{text}" for pid, text in dumps if text]
        lines = sorted(text_of(path).splitlines())  # each line starts with its time, and some are written late
        return "\n".join(["Exit timings, in seconds since the epoch:", *lines, *stacks])
    except OSError as error:
        return f"No exit timings: {error}"


def test_a_shutdown_stops_every_safe_chat_with_the_caller_last_resumes_none_and_closes_their_tabs(world):
    with given("WEB and HUB run in tmux panes, DOCS in an iTerm tab, LOBBY in the background, and API has a question"):
        # Only a failure prints these, to show where a chat's exit wait went.
        timings = world.home.env["HUB_PROBE_LOG"] = os.path.join(world.home.root, "exit-timings.log")
        for name, where in (("WEB", "tmux"), ("DOCS", "iterm"), ("API", "tmux"), ("LOBBY", "background"),
                            ("HUB", "tmux")):
            world.start(name, where)
        world.status("LOBBY", "idle")
        wait_for(lambda: world.row("LOBBY").get("status") == "idle", "LOBBY's row to show a status")
        world.status("API", "waiting")
        for name in ("WEB", "DOCS", "API", "LOBBY"):
            world.answer(name, "ready", "--for", "shutdown")
        api_pid = world.record("API")["pid"]
    with when("HUB plans the shutdown"):
        plan = json.loads(world.restart("plan", "--shutdown", "--json", "--caller", SESSIONS["HUB"]).stdout)
    with then("every chat is to be stopped, HUB last, and planning typed nothing and left the answers"):
        assert [(row["name"], row["action"]) for row in plan] == [
            ("API", "stop"), ("DOCS", "stop"), ("LOBBY", "stop"), ("WEB", "stop"), ("HUB", "stop")]
        assert not [line for line in world.events() if line["event"] in ("stop", "sent")]
        assert len(os.listdir(os.path.join(world.home.state, "restart", "answers"))) == 4
    with when("a shutdown is asked for with --upgrade or with --auto, or planned with --no-upgrade"):
        refused = [world.restart("shutdown", flag, "--caller", SESSIONS["HUB"], check=False) for flag in
                   ("--upgrade", "--auto")]
        refused.append(world.restart("plan", "--shutdown", "--no-upgrade", "--caller", SESSIONS["HUB"], check=False))
    with then("each is refused before anything is typed, and no run folder is made"):
        assert [result.returncode for result in refused] == [1, 1, 1]
        assert "--upgrade" in refused[0].stderr and "--auto" in refused[1].stderr
        assert "--no-upgrade" in refused[2].stderr
        assert all("Nothing was done" in result.stderr for result in refused)
        assert not [line for line in world.events() if line["event"] in ("stop", "sent", "upgrade")]
        assert not [name for name in os.listdir(os.path.join(world.home.state, "restart")) if name[:1].isdigit()]
    with when("the shutdown runs, while restart.upgrade is on, as it is by default"):
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1", verb="shutdown")
    with then("each safe chat gets the stop, HUB last, and none comes back and nothing upgrades"):
        assert steps_of(world.events(started), {"WEB", "DOCS", "API", "LOBBY", "HUB"}) == [
            ("stop", "DOCS"), ("stop", "LOBBY"), ("stop", "WEB"), ("stop", "HUB")]
        assert "Claude Code was not upgraded" in report and "Claude Code upgrade" not in report
        for name in ("WEB", "DOCS", "LOBBY", "HUB"):
            assert not world.row(name)
    with and_("WEB's pane, DOCS's iTerm tab and HUB's pane are closed, each by its own id"):
        assert results["WEB"] == results["DOCS"] == "stopped, not resumed; its tab was closed", exit_timings(timings)
        assert results["HUB"] == "stopped last (the calling chat), not resumed; its tab was closed"
        assert not any(world.tab_open(name) for name in ("WEB", "DOCS", "HUB"))
        [close] = closes(world)
        assert 'if id of each_session is "ITERM-DOCS"' in close and "if tty of each_session is not" in close
    with and_("LOBBY, in the background, has no tab to close"):
        assert results["LOBBY"] == "stopped, not resumed"
    with and_("API is held untouched, in its open tab, and named with its reason"):
        assert results["API"] == "HELD, not stopped: a question dialog is open"
        assert world.record("API")["pid"] == api_pid and world.tab_open("API")
        assert "/exit" not in world.screen("API")
    with and_("the report says it was a shutdown and gives each command to bring a chat back"):
        assert report.startswith("# Shutdown ") and report.splitlines()[0].endswith("-shutdown")
        assert "no chat was resumed" in report
        assert "To bring one back after it has exited, run its command:" in report
        assert f"- WEB: cd {world.home.work} && claude --resume {SESSIONS['WEB']} -n WEB" in report
    with and_("the doctor notes the last shutdown, with no warning that its chats are down"):
        lines = restart_lines(world)
        assert not [line for line in lines if line.startswith("warning: ")]
        assert [line for line in lines if "the last shutdown ended" in line]


def background_twin(world, name):
    """Lists the chat's session a second time, first, as a background row with no pid.

    That is how `claude agents --json` shows a background chat that was resumed in a terminal."""
    session = SESSIONS[name]
    with open(os.path.join(world.chats, "rows", session + "-background.json"), "w") as handle:
        json.dump({"cwd": world.home.work, "kind": "background", "id": session[-8:], "status": "idle",
                   "state": "done", "startedAt": int(time.time() * 1000) - 60000, "sessionId": session,
                   "name": name}, handle)


def test_a_chat_listed_twice_as_background_and_in_its_terminal_is_one_chat_stopped_in_its_terminal(world):
    with given("WEB began in the background and was resumed in a tmux pane, so the listing shows its session "
               "twice, a background row with no pid first; API runs only in the background; both answered ready"):
        world.start("WEB", "tmux")
        world.start("API", "background")
        background_twin(world, "WEB")
        world.status("API", "idle")
        wait_for(lambda: world.row("API").get("status") == "idle", "API's row to show a status")
        for name in ("WEB", "API"):
            world.answer(name, "ready", "--for", "shutdown")
        web_pid, api_pid = world.record("WEB")["pid"], world.row("API")["pid"]
        listed = json.loads(world.home.run(["claude", "agents", "--json"]).stdout)
        assert [(row["sessionId"], row["kind"]) for row in listed if row["name"] == "WEB"] == [
            (SESSIONS["WEB"], "background"), (SESSIONS["WEB"], "interactive")]
    with when("a shutdown and a restart are planned"):
        shutdown = json.loads(world.restart("plan", "--shutdown", "--json").stdout)
        restart = json.loads(world.restart("plan", "--json").stdout)
    with then("each plan has WEB once, as the chat in its pane, and API once, in the background"):
        for plan, action in ((shutdown, "stop"), (restart, "restart")):
            assert [(row["name"], row["kind"], row["terminal"], row["pid"], row["action"]) for row in plan] == [
                ("API", "background", "background", api_pid, action),
                ("WEB", "interactive", "tmux", web_pid, action)]
    with when("both answer ready for a restart, and WEB's resume fails while its background row stays listed"):
        for name in ("WEB", "API"):
            world.answer(name, "ready")
        world.status("WEB", "", ".resume-fails")
        world.home.env["HUB_RESTART_RESUME_WAIT"] = "2"
        started, report, results = world.run_to_end("--wait", "0.1")
    with then("WEB exits once in its pane and is named NOT BACK, since the background row is not WEB come back"):
        stops = [line for line in world.events(started) if line["event"] == "stop"]
        assert [(line["name"], line["pid"]) for line in stops] == [("API", api_pid), ("WEB", web_pid)]
        assert results["WEB"].startswith("NOT BACK") and "--resume " + SESSIONS["WEB"] in results["WEB"]
    with and_("API, with only its background row, is stopped by its id and comes back in the background"):
        assert results["API"] == "back"
    with when("WEB is started again in a pane, still listed twice, and both answer ready for a shutdown"):
        os.unlink(os.path.join(world.chats, "status", "WEB.resume-fails"))
        world.start("WEB", "tmux")
        web_pid, api_pid = world.record("WEB")["pid"], world.row("API")["pid"]
        for name in ("WEB", "API"):
            world.answer(name, "ready", "--for", "shutdown")
        started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("WEB exits once, in its pane, and nothing stops its session by its background id"):
        stops = [line for line in world.events(started) if line["event"] == "stop"]
        assert [(line["name"], line["pid"]) for line in stops] == [("API", api_pid), ("WEB", web_pid)]
        assert results["WEB"] == "stopped, not resumed; its tab was closed"
        assert not world.tab_open("WEB")
    with and_("API is stopped by its id as before"):
        assert results["API"] == "stopped, not resumed"
        assert not world.row("API")


# Agent view's footer counts (https://code.claude.com/docs/en/agent-view.md) show background chats that wait on
# the user or just finished. They are about other chats, never the chat that shows them.
AGENT_VIEW_FOOTERS = {"WEB": "← 1 agent", "API": "← 12 agents"}
# Footers that also show the chat's own work, which still holds it.
OWN_WORK_FOOTERS = {"DOCS": "7 agents", "LOBBY": "← 1 agent · 2 shells"}


def test_the_footer_count_of_other_chats_waiting_on_the_user_is_not_this_chats_background_work(world):
    with given("WEB and API show agent view's counts of other background chats in their footers, "
               "DOCS's footer shows its own 7 agents, LOBBY's shows that count beside its own 2 shells, "
               "and each answered ready for a shutdown without --jobs-may-stop"):
        all_footers = {**AGENT_VIEW_FOOTERS, **OWN_WORK_FOOTERS}
        for name, words in all_footers.items():
            world.status(name, words, ".footer")
        for name in all_footers:
            world.start(name, "tmux")
            world.answer(name, "ready", "--for", "shutdown")
        own_work_pids = {name: world.record(name)["pid"] for name in OWN_WORK_FOOTERS}
    with when("the shutdown runs"):
        started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("WEB and API are stopped, since those counts are about other chats, not their own work"):
        for name in AGENT_VIEW_FOOTERS:
            assert results[name] == "stopped, not resumed; its tab was closed", name
            assert not world.row(name)
    with and_("DOCS and LOBBY are held untouched, since their own work still runs and they did not say it may stop"):
        for name, pid in own_work_pids.items():
            assert results[name] == "HELD, not stopped: background work is running and the chat did not say it may stop", name
            assert ("stop", name) not in steps_of(world.events(started), set(all_footers)), name
            assert world.record(name)["pid"] == pid and world.tab_open(name), name


def test_a_shutdown_leaves_a_tab_open_when_something_else_runs_in_front_or_the_tab_changed(world):
    listing = os.path.join(world.tools, "iterm.json")
    changed = os.path.join(world.tools, "iterm-changed.json")
    with given("WEB's tab runs a command after the chat, and DOCS's iTerm tab gives its terminal to a new tab "
               "as soon as DOCS exits"):
        world.start("WEB", "tmux", after="; sleep 60")
        world.start("DOCS", "iterm")
        with open(listing) as handle:
            tabs = json.load(handle)
        with open(changed, "w") as handle:
            json.dump([["ITERM-OTHER", world.panes["DOCS"][2]]] + tabs, handle)
        # DOCS itself swaps the listing as it exits, so no program runs in its tab for the shutdown to see
        world.status("DOCS", f"{changed}\n{listing}", suffix=".exit-move")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready", "--for", "shutdown")
    with when("the shutdown runs"):
        started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("both chats are stopped and neither comes back"):
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [("stop", "DOCS"), ("stop", "WEB")]
    with and_("WEB's tab is left open, as the command after it runs in front"):
        assert results["WEB"] == "stopped, not resumed; its tab was left open, because sleep runs in front in it"
        assert world.tab_open("WEB")
    with and_("DOCS's tab is left open, as its terminal is in another tab now, and no close was sent"):
        assert results["DOCS"] == ("stopped, not resumed; its tab was left open, because its tab changed since "
                                   "the plan, or it could not be found again")
        assert world.tab_open("DOCS") and closes(world) == []


def test_a_caller_exited_by_hand_keeps_its_tab_in_a_shutdown(world):
    with given("WEB is busy, and HUB starts a shutdown"):
        for name in ("WEB", "HUB"):
            world.start(name, "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready", "--for", "shutdown")
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.5", verb="shutdown")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
    with when("the user exits HUB by hand while the run waits, and then WEB's turn ends"):
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    with then("WEB is stopped and its tab closed"):
        assert results["WEB"] == "stopped, not resumed; its tab was closed" and not world.tab_open("WEB")
    with and_("HUB is not resumed, and its tab stays open with the command to bring it back"):
        assert results["HUB"].startswith("stopped (the calling chat exited by hand), not resumed, and its tab was "
                                         "left open")
        assert f"claude --resume {SESSIONS['HUB']}" in results["HUB"]
        assert world.tab_open("HUB") and "HUB: stopping" not in run_log(begun)
        assert "sent" not in touched(world, "HUB") and "resume" not in touched(world, "HUB")
        assert "claude --resume" not in world.screen("HUB")


def test_a_chat_that_is_its_tabs_own_command_is_held_by_a_restart_but_stopped_by_a_shutdown(world, tmp_path):
    starter = tmp_path / "starter.py"
    starter.write_text("import subprocess, sys, time\nsubprocess.run(sys.argv[1:])\ntime.sleep(60)\n")
    chats = ("WEB", "API", "DOCS", "HUB")
    with given("HUB is the own command of its tmux pane, the only shell around WEB ends together with it, a program "
               "that goes on afterwards started API, and the shell around DOCS starts a new one when DOCS exits"):
        world.start("DOCS", "tmux", launcher="exec sh -c '", after="; exec sh'")
        world.start("HUB", "tmux", launcher="exec")
        world.start("WEB", "tmux", launcher="exec sh -c '", after="; true'")  # true keeps that shell as WEB's parent
        world.start("API", "tmux", launcher=f"exec {sys.executable} {starter}")
        pids = {name: world.record(name)["pid"] for name in chats}
        for name in ("WEB", "API", "DOCS"):
            world.answer(name, "ready")
    with when("a restart runs for WEB, API and DOCS"):
        started, report, results = world.run_to_end("--only", "WEB,API,DOCS", "--no-upgrade", "--wait", "0.1")
    with then("DOCS comes back in its pane"):
        assert results["DOCS"].startswith("back") and world.record("DOCS")["pid"] != pids["DOCS"], results["DOCS"]
    with and_("WEB and API are held with the reason and keep running, as their tab would be gone before the resume"):
        for name in ("WEB", "API"):
            assert results[name] == "HELD, not restarted: it was not started from a shell, so /exit would close its tab"
            assert world.record(name)["pid"] == pids[name] and "/exit" not in world.screen(name)
    with when("HUB shuts every chat down"):
        for name in ("WEB", "API", "DOCS"):
            world.answer(name, "ready", "--for", "shutdown")
        started, report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1", verb="shutdown")
    with then("all four are stopped, HUB last, and none comes back"):
        assert steps_of(world.events(started), set(chats)) == [
            ("stop", "API"), ("stop", "DOCS"), ("stop", "WEB"), ("stop", "HUB")]
        assert not any(world.row(name) for name in chats)
    with and_("the panes of WEB and HUB went with them, and the report says so"):
        assert results["WEB"] == "stopped, not resumed; its tab closed with it, or could not be found again"
        assert results["HUB"] == "stopped last (the calling chat), not resumed; its tab closed with it, or could not be found again"
        assert not world.tab_open("WEB") and not world.tab_open("HUB")
    with and_("API's pane stays open, as the program that started it still runs there"):
        assert re.fullmatch(r"stopped, not resumed; its tab was left open, because python[\d.]* runs in front in it",
                            results["API"], re.IGNORECASE), results["API"]
        assert world.tab_open("API")
    with and_("DOCS's pane is closed by hub, as before"):
        assert results["DOCS"] == "stopped, not resumed; its tab was closed" and not world.tab_open("DOCS")


def leftover_pids(world, count):
    """The pids the shell lines in a test wrote to the leftover list, once there are count of them."""
    def listed():
        found = open(world.leftover_pids).read().split() if os.path.exists(world.leftover_pids) else []
        return len(found) == count and [int(pid) for pid in found]
    return wait_for(listed, f"{count} background jobs to start")


def test_a_shutdown_keeps_a_tab_open_while_a_job_its_shell_started_still_runs_there(world):
    with given("WEB's shell started a dev server in the background before the chat, and DOCS's shell left a job "
               "whose parent shell is gone, as an MCP server that outlived its chat would be"):
        world.start("WEB", "tmux", before=f"sleep 300 & echo $! >> {world.leftover_pids}; ")
        [server] = leftover_pids(world, 1)
        world.start("DOCS", "tmux", before=f"(sleep 300 & echo $! >> {world.leftover_pids}); ")
        leftover_pids(world, 2)
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready", "--for", "shutdown")
    with when("the shutdown runs"):
        started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("both chats get the stop and neither comes back"):
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [("stop", "DOCS"), ("stop", "WEB")]
        assert not world.row("WEB") and not world.row("DOCS")
    with and_("WEB's tab is left open, so the job its shell started keeps running"):
        assert results["WEB"] == ("stopped, not resumed; its tab was left open, because a job started from its "
                                  "shell still runs there (sleep)")
        assert world.tab_open("WEB") and not has_ended(server)
    with and_("DOCS's tab is closed, as a job whose parent is not a shell in that tab does not hold it"):
        assert results["DOCS"] == "stopped, not resumed; its tab was closed"
        assert not world.tab_open("DOCS")


def test_a_shutdown_looks_again_before_it_calls_a_short_command_of_the_shell_a_job(world):
    world.home.env["HUB_RESTART_CLOSE_WAIT"] = "4"
    with given("WEB's shell runs one short command as it shows its prompt again after the chat, and DOCS's shell "
               "left a job that starts one short command after another"):
        world.start("WEB", "tmux", after="; sleep 1.5 &")
        world.start("DOCS", "tmux",
                    before=f"(while :; do sleep 0.3; done) & echo $! >> {world.leftover_pids}; ")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready", "--for", "shutdown")
    with when("the shutdown runs"):
        started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("WEB's tab is closed once that command has ended"):
        assert results["WEB"] == "stopped, not resumed; its tab was closed"
        assert not world.tab_open("WEB")
    with and_("DOCS's tab is left open, so its job keeps running"):
        assert results["DOCS"] == ("stopped, not resumed; its tab was left open, because a job started from its "
                                   "shell still runs there (sleep)")
        assert world.tab_open("DOCS") and not has_ended(leftover_pids(world, 1)[0])


def test_a_reply_under_an_old_band_title_shows_that_the_turn_goes_on(world):
    with given("WEB and API released their running shells, and an old band title stands above the done line of each"):
        for name in ("WEB", "API"):
            world.status(name, "3 shells", ".own-work")
            world.status(name, "", ".old-band")
            world.start(name, "tmux")
            wait_for(lambda name=name: (world.row(name) or {}).get("status") == "busy", f"{name} to be listed busy")
    with and_("WEB wakes up while /exit is typed, with a reply that streams with no spinner"):
        world.status("WEB", "● The build is done.", ".wakes")
        web_pid = world.record("WEB")["pid"]
    with when("both answer ready and the restart runs"):
        for name in ("WEB", "API"):
            world.answer(name, "ready", "--jobs-may-stop")
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("WEB got no Return, and /exit was taken back"):
        assert results["WEB"].startswith("HELD") and "(busy); /exit was taken back" in results["WEB"], results
        assert touched(world, "WEB") == [] and world.record("WEB")["pid"] == web_pid
    with and_("API, whose turn is over, is restarted"):
        assert results["API"] == "back" and touched(world, "API") == ["stop", "resume"]


def test_the_shell_commands_that_leave_a_shell_behind_are_told_from_those_that_do_not():
    restart = load_restart()
    stays = ["zsh", "bash --login", "bash --rcfile x", "bash -o pipefail", "bash wrapper.sh -c",
             "sh -c claude; exec zsh", "sh -c claude; ${SHELL:-zsh}", 'sh -c claude; exec "${SHELL:-/bin/zsh}" -l',
             "sh -c claude; exec env zsh", "sh -c claude; exec /usr/bin/env TERM=dumb zsh -l",
             "sh -c claude; bash --rcfile x", "bash -o pipefail -c claude && exec bash -o vi -i"]
    ends = ["sh -c claude", "bash -o pipefail -c claude", "bash -euo pipefail -c claude", "bash -euxc claude",
            "bash --rcfile x -c claude", "bash +e -c claude", "sh -c claude; ${SHELL:+true}",
            "sh -c claude; ${SHELL:-true}", "sh -c claude; exec env zsh -c true", "sh -c claude; env true",
            "sh -c claude; bash --rcfile x script", "sh -c claude; bash -o pipefail -c true"]
    with given("the command lines of shells a chat can have above it"):
        found = {line: restart.runs_one_command({"args": line.split()}) for line in stays + ends}
    with then("each one that leaves a shell in the tab counts as a shell that stays"):
        assert [line for line in stays if found[line]] == []
    with and_("each one that ends with its command does not, so its chat is held"):
        assert [line for line in ends if not found[line]] == []


def test_what_the_user_does_in_a_tab_while_its_chat_is_down_never_gets_the_resume_line(world):
    got = os.path.join(world.home.root, "got.txt")
    with given("four chats are ready, and WEB, the last one, is still busy"):
        world.start("API", "tmux", after=f"; cat - made-up-password > {got}")
        for name in ("DOCS", "MAIL", "WEB"):
            world.start(name, "tmux")
        set_busy(world, "WEB")
        for name in ("API", "DOCS", "MAIL", "WEB"):
            world.answer(name, "ready")
    with when("the restart has stopped the other three and waits on WEB"):
        begun = world.begin("--upgrade", "--wait", "1")
        wait_for(lambda: not any(world.row(name) for name in ("API", "DOCS", "MAIL")), "the three chats to exit")
    with and_("a program runs in API's tab, DOCS's prompt holds half a line, and MAIL's pane is scrolled"):
        world.type("DOCS", "echo half", enter=False)
        server, pane, _tty = world.panes["MAIL"]
        world.tmux(server, "copy-mode", "-t", pane)
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    with then("nothing is typed into API's program, and the report gives the resume command"):
        assert open(got).read() == ""
        assert results["API"].startswith("NOT BACK"), results
        assert "another program runs in its tab (cat)" in results["API"] and "--resume" in results["API"]
        assert "made-up-password" not in run_log(begun) + report + json.dumps(results)
        assert world.tab_open("API")
    with and_("DOCS and MAIL come back in their own tabs"):
        assert (results["DOCS"], results["MAIL"], results["WEB"]) == ("back", "back", "back")
        assert world.row("DOCS") and world.row("MAIL")


def test_a_chat_is_not_taken_for_gone_because_the_chat_listing_failed(world):
    with given("WEB is ready but busy, so the restart waits on it"):
        world.start("WEB", "tmux")
        set_busy(world, "WEB")
        world.answer("WEB", "ready")
        begun = world.begin("--no-upgrade", "--wait", "1")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the run to wait on WEB")
    with when("the listing fails for a while, and then works again and shows WEB idle"):
        fails = os.path.join(world.chats, "listing-fails")
        open(fails, "w").close()
        ended = os.path.join(os.path.dirname(begun[1]), "result.json")
        wait_for(lambda: "the chat listing" in run_log(begun) or os.path.exists(ended), "the run to see it")
        world.status("WEB", "idle")
        os.unlink(fails)
        started, report, results = world.finish(begun)
    with then("WEB was waited on and restarted"):
        assert results["WEB"] == "back", results


def test_two_chats_with_the_same_name_each_keep_their_own_result_and_files(world):
    with given("two chats named WEB, and only the first one said it is ready, and every chat is asked first"):
        world.home.step("set", "restart.idle_without_answer", "never")
        first = world.start("WEB", "tmux", flags=("--settings", shlex.quote('{"a": "b c"}')))
        second = first.replace("00000000", "11111111", 1)
        world.open_pane("the other WEB", "tmux")
        world.type("the other WEB", f"cd {world.home.work} && claude --session-id {second} -n WEB")
        wait_for(lambda: os.path.exists(os.path.join(world.chats, "rows", second + ".json")), "the second WEB to run")
        world.answer("WEB", "ready")
    with when("the restart runs"):
        begun = world.begin("--no-upgrade", "--wait", "0.05")
        started, report, results = world.finish(begun)
    with then("each has its own result, named with the start of its session id"):
        assert set(results) == {"WEB-" + first[:8], "WEB-" + second[:8]}, results
        assert results["WEB-" + first[:8]] == "back" and results["WEB-" + second[:8]] != "back"
        assert "WEB-" + second[:8] + " (interactive)" in report
    with when("the run's stopped list still names the first one, which is back"):
        with open(os.path.join(os.path.dirname(begun[1]), "stopped.json"), "w") as handle:
            json.dump({"WEB-" + first[:8]: "claude --resume " + first}, handle)
    with then("the doctor does not call it down"):
        assert not [line for line in restart_lines(world) if "did not bring" in line]
    with when("both are ready in a restart with an upgrade, the first does not come back, and the second holds text"):
        world.home.env.update(HUB_RESTART_RESUME_WAIT="1", HUB_RESTART_RESUME_IDLE_WAIT="3")
        world.status("WEB", "", ".resume-fails")
        world.type("the other WEB", "half a line", enter=False)
        world.answer("WEB", "ready")
        world.answer("WEB", "ready", session=second)
        begun = world.begin("--upgrade", "--wait", "0.05")
        started, report, results = world.finish(begun)
    with then("the first one's result names its own entry in stopped.json, because its flags hold JSON"):
        assert results["WEB-" + second[:8]].startswith("HELD"), results
        path = os.path.join(os.path.dirname(begun[1]), "stopped.json")
        assert results["WEB-" + first[:8]].startswith("NOT BACK")
        assert f"the command under WEB-{first[:8]} in {path}" in results["WEB-" + first[:8]]
        with open(path) as handle:
            assert first in json.load(handle)["WEB-" + first[:8]]
    with and_("the held one still runs the old version, so the release watch can say that an upgrade waits"):
        with open(os.path.join(world.home.state, "restart", "release.json")) as handle:
            assert json.load(handle)["seen"] == "2.1.319"


def test_a_lock_left_by_a_killed_run_does_not_block_the_next_run_once_its_pid_is_used_again(world):
    lock = os.path.join(world.home.state, "restart", "lock")
    with given("a lock that names a pid which now belongs to another program"):
        world.start("WEB", "tmux")
        world.answer("WEB", "ready")
        with open(lock, "w") as handle:
            handle.write(str(os.getpid()))
        with open(lock + "-start", "w") as handle:
            json.dump({"pid": os.getpid(), "start": "us:1.000000"}, handle)
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("it restarts WEB"):
        assert results["WEB"] == "back"
    with when("a lock from an older hub, with no start time, names a pid that runs"):
        world.answer("WEB", "ready")
        with open(lock, "w") as handle:
            handle.write(str(os.getpid()))
        refused = world.restart("run", "--no-upgrade", check=False)
    with then("the next run is refused"):
        assert refused.returncode == 1 and "Another restart is running" in refused.stderr
        os.unlink(lock)


def test_a_job_started_for_a_new_prompt_is_not_covered_by_an_earlier_ready(world):
    with given("WEB and DOCS each have a shell running and answered that it may stop"):
        for name in ("WEB", "DOCS"):
            world.status(name, "1 shell", ".footer")
            world.start(name, "tmux")
            world.answer(name, "ready", "--jobs-may-stop")
    with and_("WEB then gets a new prompt, which may have started another shell"):
        prompt = prompt_input(world.home, "WEB", prompt="Start the export now.")
        world.home.send("claude_code", "UserPromptSubmit", prompt)
        web_pid = world.record("WEB")["pid"]
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("WEB is held because of its shell, and it still runs"):
        assert results["WEB"].startswith("HELD") and "background work is running" in results["WEB"], results
        assert world.record("WEB")["pid"] == web_pid and touched(world, "WEB") == []
    with and_("DOCS, which got no new prompt, is restarted"):
        assert results["DOCS"] == "back"


def test_a_ready_is_taken_back_for_a_job_the_chat_started_after_it_even_with_no_new_prompt(world):
    with given("the task list is on, and WEB and DOCS each have a shell running and answered that it may stop"):
        world.home.step("on", "task_list")
        for name in ("WEB", "DOCS"):
            world.status(name, "1 shell", ".footer")
            world.start(name, "tmux")
            open_task(world, name, f"shell-{name.lower()}")
            world.answer(name, "ready", "--jobs-may-stop")
    with and_("WEB then starts a second shell in the same turn, so no prompt came after its ready"):
        open_task(world, "WEB", "shell-web-2")
        web_pid = world.record("WEB")["pid"]
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.05")
    with then("WEB is held because of its shell, since its ready did not cover the new one, and it still runs"):
        assert results["WEB"].startswith("HELD") and "background work is running" in results["WEB"], results
        assert world.record("WEB")["pid"] == web_pid and touched(world, "WEB") == []
    with and_("DOCS, which started nothing after its ready, is restarted"):
        assert results["DOCS"] == "back", results


def clock_in(seconds):
    """The local time of day that many seconds from now, as a chat writes it after --until, and that minute's start."""
    moment = time.time() + seconds
    return time.strftime("%H:%M", time.localtime(moment)), int(moment // 60 * 60)


def answer_path(world, name):
    return os.path.join(world.home.state, "restart", "answers", SESSIONS[name] + ".json")


def change_answer(world, name, change):
    with open(answer_path(world, name)) as handle:
        data = json.load(handle)
    with open(answer_path(world, name), "w") as handle:
        json.dump(change(data), handle)


def test_a_hold_until_a_time_counts_until_then_and_each_answer_keeps_the_jobs_the_chat_runs(world):
    with given("the task list is on, WEB runs a shell and DOCS an agent, each on the task list"):
        world.home.step("on", "task_list")
        for name in ("WEB", "DOCS"):
            world.start(name, "tmux")
        open_task(world, "WEB", "shell-web")
        open_task(world, "DOCS", "agent-docs", kind="agent")
        until, until_at = clock_in(2 * 3600)
    with when("WEB answers hold with the time it will be safe, as in --until 18:00"):
        world.answer("WEB", "hold", "--until", until, "the export still runs")
    with then("the answer keeps that time and the id of WEB's shell"):
        with open(answer_path(world, "WEB")) as handle:
            stored = json.load(handle)
        assert stored["answer"] == "hold" and stored["why"] == "the export still runs", stored
        assert stored["until"] == until_at and stored["jobs"] == ["shell-web"], stored
    with and_("a ready keeps the ids of the chat's jobs too"):
        world.answer("DOCS", "ready", "--jobs-may-stop")
        with open(answer_path(world, "DOCS")) as handle:
            assert json.load(handle)["jobs"] == ["agent-docs"]
    with when("a chat writes something after --until that is no time of day"):
        code, out, err = world.restart_as("DOCS", "hold", "--until", "soon", "the tests still run")
    with then("nothing is stored, and the chat is told why"):
        assert code != 0 and "soon" in err, (out, err)
        with open(answer_path(world, "DOCS")) as handle:
            assert json.load(handle)["answer"] == "ready"
    with when("WEB's hold is 20 minutes old, past the 15 minutes an answer counts"):
        age_answer(world, "WEB", 20 * 60)
        plan = read_plan(world)
    with then("the hold still keeps WEB, since its time has not come"):
        assert plan["WEB"]["action"] == "leave", plan["WEB"]
        assert plan["WEB"]["why"] == "it answered hold: the export still runs", plan["WEB"]
    with when("the time of the stored hold passes"):
        change_answer(world, "WEB", lambda data: dict(data, until=time.time() - 60))
        plan = read_plan(world)
    with then("the answer no longer keeps WEB, but it is still asked, with the time its hold named"):
        assert plan["WEB"]["why"] == NOT_ANSWERED + f"it answered hold until {until}", plan["WEB"]
    with when("that time passes for WEB's record too"):
        change_record(world, "WEB", lambda data: data.update(held_until=time.time() - 60))
        plan = read_plan(world)
    with then("the hold is over, though WEB answered it well within 12 hours, and only its shell is a reason left"):
        assert plan["WEB"]["why"] == NOT_ANSWERED + "it has an open task", plan["WEB"]
        assert world.home.errors() == ""


def test_a_shutdown_leaves_a_chat_open_when_the_user_types_in_it_before_the_stop(world):
    held = "HELD, not stopped: the user typed in it again, so it is still in use"

    def typed(name):
        prompt = prompt_input(world.home, name, prompt="Also fix the second page, please.")
        world.home.send("claude_code", "UserPromptSubmit", prompt)

    with given("the user typed in DOCS, then WEB and DOCS said they are ready for a shutdown, and WEB is busy"):
        for name in ("WEB", "DOCS"):
            world.start(name, "tmux")
        typed("DOCS")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready", "--for", "shutdown")
        set_busy(world, "WEB")
        web_pid = world.record("WEB")["pid"]
    with when("the shutdown waits for WEB, the user types in WEB, and WEB has answered"):
        begun = world.begin("--only", "WEB,DOCS", "--wait", "0.5", verb="shutdown")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the shutdown to wait for WEB")
        typed("WEB")
        end_turn(world, "WEB")
        started, report, results = world.finish(begun)
    with then("WEB stays open, and the report says why"):
        assert results["WEB"] == held and "the user typed in it again" in report, results
        assert world.record("WEB")["pid"] == web_pid and "/exit" not in world.screen("WEB")
    with and_("DOCS, where the user typed only before its ready, is stopped"):
        assert results["DOCS"].startswith("stopped") and world.row("DOCS") is None, results
    with when("asking first is off, and the user types in WEB while another shutdown waits for it"):
        world.home.step("off", "restart.ask_first")
        set_busy(world, "WEB")
        begun = world.begin("--only", "WEB", "--wait", "0.5", verb="shutdown")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun), "the shutdown to wait for WEB")
        typed("WEB")
        end_turn(world, "WEB")
        started, report, results = world.finish(begun)
    with then("WEB stays open again, though it gave no ready"):
        assert results["WEB"] == held and world.record("WEB")["pid"] == web_pid, results
    with when("the user then asks for the shutdown by hand"):
        started, report, results = world.run_to_end("--only", "WEB", "--wait", "0.1", verb="shutdown")
    with then("WEB is stopped, since what the user typed came before it"):
        assert results["WEB"].startswith("stopped") and world.row("WEB") is None, results


def test_a_ready_given_for_a_restart_does_not_let_a_shutdown_stop_a_chat(world):
    with given("WEB answered ready for a restart, DOCS answered ready for a shutdown, and API answered hold "
               "for a restart, and every chat is asked first"):
        world.home.step("set", "restart.idle_without_answer", "never")
        for name in ("WEB", "DOCS", "API"):
            world.start(name, "tmux")
        web_pid = world.record("WEB")["pid"]
        world.answer("WEB", "ready")
        world.answer("DOCS", "ready", "--for", "shutdown")
        world.answer("API", "hold", "the tests still run")
    with when("a shutdown and a restart are planned"):
        shutdown = {row["name"]: row for row in json.loads(world.restart("plan", "--shutdown", "--json").stdout)}
        restart = {row["name"]: row for row in json.loads(world.restart("plan", "--json").stdout)}
    with then("each plan counts only the ready given for its own kind, and the hold counts for both"):
        assert (shutdown["WEB"]["action"], shutdown["WEB"]["why"]) == ("leave", "it did not answer ready")
        assert (shutdown["DOCS"]["action"], shutdown["DOCS"]["why"]) == ("stop", "")
        assert (restart["WEB"]["action"], restart["WEB"]["why"]) == ("restart", "")
        assert (restart["DOCS"]["action"], restart["DOCS"]["why"]) == ("leave", "it did not answer ready")
        assert shutdown["API"]["why"] == restart["API"]["why"] == "it answered hold: the tests still run"
    with when("the shutdown runs"):
        started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("only DOCS is stopped, and WEB keeps running in its open tab, as it was never asked about a shutdown"):
        assert steps_of(world.events(started), {"WEB", "DOCS", "API"}) == [("stop", "DOCS")]
        assert results["WEB"] == "it did not answer ready"
        assert world.record("WEB")["pid"] == web_pid and world.tab_open("WEB")
        assert results["DOCS"] == "stopped, not resumed; its tab was closed"
    with and_("the skill tells each chat to answer a shutdown with the shutdown kind"):
        with open(os.path.join(REPO, "plugins", "hub", "parts", "restart", "skill", "SKILL.md")) as handle:
            steps, asked = handle.read().split("## When you shut the chats down", 1)[1].split("\n## When you are asked", 1)
        ask = steps.split("\n2. ", 1)[1].split("\n", 1)[0].split('"', 2)[1]
        assert ask.startswith("[urgent] May I shut you down?")
        assert "restart.py ready --for shutdown`" in ask
    with and_("the ask has the chat write its notes first, and hold only for what a later chat could not continue"):
        assert ask.index("write down what a later chat would need") < ask.index("restart.py ready")
        assert ("If stopping now would lose something that a later chat could not continue from your notes, run "
                "`python3 <part>/restart.py hold <why>` instead. Anything else is no reason to hold. Files and other "
                "apps stay as they are when you stop.") in ask
        assert "for a shutdown, that a later chat could not continue from your notes." in asked
    with and_("a calling chat that stops too, and is asked by nobody, follows the same rule and holds itself"):
        start = steps.split("\n3. ", 1)[1].split("\n4. ", 1)[0]
        assert start.startswith("When the plan stops you too, the same rule holds for you. If stopping now would "
                                "lose something that a later chat could not continue from your notes, run")
        assert start.index("restart.py hold <why>` for yourself") < start.index("restart.py shutdown --caller")
    with and_("no ask or rule gives a chat a browser tab, a form or a page title as a reason to hold"):
        own_step = start.split("The shutdown then stops the other chats", 1)[0]
        for words in (ask, asked, own_step):
            assert not re.search(r"\btabs?\b|unsent form|page's title", words, re.IGNORECASE)


# Runs restart.py with the terminal adapter's close failing, as when the terminal app stops answering mid-run.
BROKEN_CLOSE = """
import sys
sys.path.insert(0, sys.argv[1])
import restart


def close(location, tty):
    raise OSError("the terminal app stopped answering")


restart.terminal.close = close
sys.exit(restart.main(sys.argv[2:]))
"""


def test_a_chat_stopped_before_a_shutdown_error_is_reported_as_stopped_with_its_tab_open(world, tmp_path):
    with given("DOCS and WEB answered ready for a shutdown, and closing a tab fails with an error"):
        for name in ("WEB", "DOCS"):
            world.start(name, "tmux")
            world.answer(name, "ready", "--for", "shutdown")
        web_pid = world.record("WEB")["pid"]
        driver = tmp_path / "broken_close.py"
        driver.write_text(BROKEN_CLOSE)
    with when("the shutdown runs, and the error comes right after DOCS has exited on its /exit"):
        started = time.time()
        printed = world.home.run([sys.executable, "-I", str(driver),
                                  os.path.join(world.home.plugin, "parts", "restart"),
                                  "shutdown", "--wait", "0.1"]).stdout
        begun = (started, printed.split("Report: ", 1)[1].split()[0])
        started, report, results = world.finish(begun)
    with then("the run stops at the error, so DOCS is the only chat that got the stop"):
        assert "error: OSError('the terminal app stopped answering')" in run_log(begun)
        assert steps_of(world.events(started), {"WEB", "DOCS"}) == [("stop", "DOCS")]
    with and_("DOCS is reported as stopped and not resumed, with its tab open, not as left alone"):
        assert results["DOCS"] == "stopped, not resumed, and its tab was left open"
        assert "- DOCS (interactive): stopped, not resumed, and its tab was left open" in report
        assert not world.row("DOCS") and world.tab_open("DOCS")
    with and_("WEB, never reached, still runs in its open tab"):
        assert world.record("WEB")["pid"] == web_pid and world.tab_open("WEB")


def open_window(world, *words):
    """A window with no terminal that has a background chat open, as (its process, the file Claude Code keeps while
    it shows a chat). An agents window keeps that file only while it shows a chat, so the wait is for the process
    listing instead."""
    process = subprocess.Popen(["claude", *words], env=world.home.env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL)
    path = os.path.join(world.home.root, ".claude", "daemon", "attach-journal", f"{process.pid}.json")
    listed = os.path.join(world.tools, "processes", str(process.pid))
    wait_for(lambda: os.path.exists(listed if words == ("agents",) else path), f"the window of claude {' '.join(words)}")
    return process, path


WINDOW_FILES = ("shows", "peek", "typed", "screen", "unnamed", "header")
LIST_FOOTER = "? for shortcuts"
PEEK_TYPED = "enter to send · esc to close"
PEEK_EMPTY = "enter to open · space to close"
WINDOW_UNREAD = "can not read all of it"
WINDOW_TEXT = "a window shows it with text typed there"
WINDOW_UNNAMED = "hub can not tell which chat"
PROCESSES_UNREAD = "hub could not list the running processes"


def window_in_pane(world, name="WINDOW", where="tmux", words="agents"):
    """A window the user opened in a pane or an iTerm tab, with claude as the tab's own program. Returns its pid.

    The pid is the one the window puts in the fake ps listing, not the pane's pid. On Linux tmux starts the pane's
    shell as `sh -c sh`, so exec replaces the inner shell and the pane's pid stays the outer one."""
    world.open_pane(name, where)
    folder = os.path.join(world.tools, "processes")
    before = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    world.type(name, f"exec claude {words}")
    added = wait_for(lambda: os.path.isdir(folder) and sorted(set(os.listdir(folder)) - before),
                     f"the window of claude {words}")
    return int(added[0])


def clear_window_files(world):
    for part in WINDOW_FILES:
        path = os.path.join(world.chats, "status", "window." + part)
        if os.path.exists(path):
            os.unlink(path)


def show_in_window(world, *expected, name="WINDOW", **files):
    """The user moves the window to a view, which the fake draws from status/window.*. Waits until it shows."""
    clear_window_files(world)
    for part, value in files.items():
        world.status("window." + part, "" if value is True else value)
    wait_for(lambda: all(text in world.screen(name) for text in expected), f"the window to show {expected}")


def journal_files(world):
    folder = os.path.join(world.home.root, ".claude", "daemon", "attach-journal")
    return os.listdir(folder) if os.path.isdir(folder) else []


def close_window(window, kill=False):
    process, _path = window
    process.kill() if kill else process.terminate()
    process.wait(timeout=10)


def stop_in_background(world, *names):
    """A shutdown of the background chats, after each answered ready. Returns the results."""
    for name in names:
        world.answer(name, "ready", "--for", "shutdown")
    started, _report, results = world.run_to_end("--only", ",".join(names), "--wait", "0.1", verb="shutdown")
    assert steps_of(world.events(started), set(names)) == [
        ("stop", name) for name in names if results[name].startswith("stopped")]
    return results


def test_a_window_hub_can_not_see_into_holds_every_background_chat_until_it_is_closed(world):
    with given("API, DOCS and LOBBY are idle in the background, and the user opened API by its name in a window "
               "with no terminal hub can read"):
        for name in ("API", "DOCS", "LOBBY"):
            world.status(name, "idle")
            world.start(name, "background")
        window = open_window(world, "attach", "api")
    with when("API and DOCS are ready and get closed"):
        results = stop_in_background(world, "API", "DOCS")
    with then("both are held, since the window can go back to the list and show any chat"):
        assert all(results[name].startswith("HELD") and WINDOW_UNREAD in results[name] for name in ("API", "DOCS"))
        assert world.row("API") and world.row("DOCS")
    with when("the user closes that window and opens a chat from the list of claude agents, which names no chat"):
        close_window(window)
        window = open_window(world, "agents")
        results = stop_in_background(world, "API", "LOBBY")
    with then("both are held, and the reason says that hub can not read that window"):
        assert all(results[name].startswith("HELD") and WINDOW_UNREAD in results[name]
                   for name in ("API", "LOBBY"))
    with when("the user opens a chat that no longer has the name it was opened by"):
        close_window(window)
        window = open_window(world, "attach", "its-old-name")
        results = stop_in_background(world, "API")
    with then("API is held, since it may be that chat"):
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
    with when("a window that was opened for LOBBY goes to the list and opens a chat from there"):
        close_window(window)
        window = open_window(world, "attach", "LOBBY")
        with open(window[1]) as handle:
            opened = json.load(handle)
        with open(window[1], "w") as handle:
            json.dump(dict(opened, surface="fleet"), handle)
        results = stop_in_background(world, "API")
    with then("API is held, since the window may show it now"):
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
    with when("the window is closed and API is closed again"):
        close_window(window)
        results = stop_in_background(world, "API")
    with then("API is stopped, and LOBBY keeps running"):
        assert results["API"].startswith("stopped") and not world.row("API") and world.row("LOBBY")


def test_an_agents_window_holds_the_chat_it_shows_only_for_typed_text_and_every_other_chat(world):
    with given("API, DOCS and LOBBY are idle in the background, and the user has the agents list open in a pane"):
        for name in ("API", "DOCS", "LOBBY"):
            world.status(name, "idle")
            world.start(name, "background")
        window = window_in_pane(world)
        show_in_window(world, LIST_FOOTER)
    with when("API is closed while the window shows the list"):
        results = stop_in_background(world, "API")
    with then("API is held, since a closed peek on its row may keep a draft out of sight"):
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
    with and_("the list leaves no file in the attach journal, so only the process listing found the window"):
        assert journal_files(world) == []
    with when("the window shows LOBBY with text in its box, and API and LOBBY are closed"):
        show_in_window(world, "─ LOBBY ─", "❯ plan-for-sam", shows="LOBBY", typed="plan-for-sam")
        results = stop_in_background(world, "API", "LOBBY")
    with then("LOBBY is held for its text, and API for a draft the window may keep on its row"):
        assert results["LOBBY"].startswith("HELD") and WINDOW_TEXT in results["LOBBY"]
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
    with when("LOBBY is restarted with no upgrade"):
        world.answer("LOBBY", "ready")
        _started, _report, results = world.run_to_end("--only", "LOBBY", "--no-upgrade", "--wait", "0.1")
    with then("LOBBY is still held, since the chat it comes back as would not have the text"):
        assert results["LOBBY"].startswith("HELD") and WINDOW_TEXT in results["LOBBY"]
    with when("the user opens a peek on LOBBY over the list and types there, and LOBBY and DOCS are closed"):
        show_in_window(world, PEEK_TYPED, "│ ❯ plan-for-sam", peek="LOBBY", typed="plan-for-sam")
        results = stop_in_background(world, "LOBBY", "DOCS")
    with then("LOBBY is held for the text in its peek, and DOCS for a draft the window may keep on its row"):
        assert results["LOBBY"].startswith("HELD") and WINDOW_TEXT in results["LOBBY"]
        assert results["DOCS"].startswith("HELD") and WINDOW_UNREAD in results["DOCS"]
        assert journal_files(world) == []
    with when("the window shows DOCS with an empty box, and DOCS is closed"):
        show_in_window(world, "─ DOCS ─", "← 2 agents", shows="DOCS")
        results = stop_in_background(world, "DOCS")
    with then("DOCS is stopped, since nothing typed there could be lost"):
        assert results["DOCS"].startswith("stopped") and not world.row("DOCS")
    with when("the user types the word reply in LOBBY's peek, and LOBBY is closed"):
        show_in_window(world, PEEK_TYPED, "│ ❯ reply", peek="LOBBY", typed="reply")
        results = stop_in_background(world, "LOBBY")
    with then("LOBBY is held, since the peek's footer shows that the word was typed and is no placeholder"):
        assert results["LOBBY"].startswith("HELD") and WINDOW_TEXT in results["LOBBY"]
    with when("the window shows an empty peek on LOBBY, and LOBBY is closed"):
        show_in_window(world, PEEK_EMPTY, "│ ❯ reply", peek="LOBBY")
        results = stop_in_background(world, "LOBBY")
    with then("LOBBY is stopped, since the grey reply placeholder is not text"):
        assert results["LOBBY"].startswith("stopped") and not world.row("LOBBY")
    with when("the user closes the window, and API is closed"):
        os.kill(window, signal.SIGTERM)
        wait_for(lambda: not os.listdir(os.path.join(world.tools, "processes")), "the window to end")
        results = stop_in_background(world, "API")
    with then("API is stopped"):
        assert results["API"].startswith("stopped") and not world.row("API")


def test_a_window_hub_can_not_read_or_name_holds_every_background_chat(world):
    with given("API and DOCS are idle in the background, and the user has the agents list open in a pane"):
        for name in ("API", "DOCS"):
            world.status(name, "idle")
            world.start(name, "background")
        window = window_in_pane(world)
    for view, expected, files in (
            ("a permission dialog", ("Enter to select",), {"shows": "API", "screen": "dialog"}),
            ("the shell the window was suspended to", ("Stopped",), {"screen": "shell"}),
            ("a peek with text whose selected line is the Completed header",
             ("❯ Completed", PEEK_TYPED), {"peek": "API", "header": True, "typed": "plan-for-sam"})):
        with when(f"the window shows {view}, and API and DOCS are closed"):
            show_in_window(world, *expected, **files)
            results = stop_in_background(world, "API", "DOCS")
        with then("both are held, since hub can not read which chat the window shows"):
            assert all(results[name].startswith("HELD") and WINDOW_UNREAD in results[name] for name in ("API", "DOCS"))
    with when("the window shows a chat with text whose rule names no chat, and API and DOCS are closed"):
        show_in_window(world, "❯ plan-for-sam", shows="API", unnamed=True, typed="plan-for-sam")
        results = stop_in_background(world, "API", "DOCS")
    with then("both are held, and the reason says hub can not tell which chat has the text"):
        assert all(results[name].startswith("HELD") and WINDOW_UNNAMED in results[name] for name in ("API", "DOCS"))
    with when("restart.terminal is plain, so hub looks in no terminal, and the window shows API with an empty box"):
        world.home.step("set", "restart.terminal", "plain")
        show_in_window(world, "─ API ─", "← 2 agents", shows="API")
        results = stop_in_background(world, "API")
    with then("API is held, since hub may not read the window"):
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
    with when("hub looks in every terminal again, and the user swaps the list for a window opened for API, which "
              "shows a chat with text whose rule names no chat"):
        world.home.step("set", "restart.terminal", "auto")
        os.kill(window, signal.SIGTERM)
        window_in_pane(world, "ATTACHED", words="attach API")
        show_in_window(world, "❯ plan-for-sam", name="ATTACHED", unnamed=True, typed="plan-for-sam")
        results = stop_in_background(world, "API", "DOCS")
    with then("both are held, since the window can go back to the list and show any chat"):
        assert all(results[name].startswith("HELD") and WINDOW_UNNAMED in results[name] for name in ("API", "DOCS"))
    with when("the window's rule names API again, and API and DOCS are closed"):
        show_in_window(world, "─ API ─", "❯ plan-for-sam", name="ATTACHED", typed="plan-for-sam")
        results = stop_in_background(world, "API", "DOCS")
    with then("only API is held for its text, since that window shows only the chat it was opened for"):
        assert results["API"].startswith("HELD") and WINDOW_TEXT in results["API"]
        assert results["DOCS"].startswith("stopped") and not world.row("DOCS")


def test_an_attach_window_whose_name_fits_two_chats_holds_both_of_them(world, monkeypatch):
    with given("GARDEN, GARDEN-2 and DOCS are idle in the background, and the user opened GARD in a pane, a part "
               "of a name that fits both GARDEN chats"):
        for name, session in (("GARDEN", "00000000-0000-4000-8000-0000000000d7"),
                              ("GARDEN-2", "00000000-0000-4000-8000-0000000000d8")):
            monkeypatch.setitem(SESSIONS, name, session)
        for name in ("GARDEN", "GARDEN-2", "DOCS"):
            world.status(name, "idle")
            world.start(name, "background")
        window_in_pane(world, "ATTACHED", words="attach GARD")
    with when("the window shows GARDEN with an empty box, and all three are closed"):
        show_in_window(world, "─ GARDEN ─", "← 2 agents", name="ATTACHED", shows="GARDEN")
        results = stop_in_background(world, "DOCS", "GARDEN", "GARDEN-2")
    with then("neither GARDEN chat is stopped, since the window was opened for both of them"):
        assert all(results[name].startswith("HELD") and WINDOW_UNREAD in results[name]
                   for name in ("GARDEN", "GARDEN-2"))
        assert world.row("GARDEN") and world.row("GARDEN-2")
    with and_("DOCS, which the window was not opened for, is stopped"):
        assert results["DOCS"].startswith("stopped") and not world.row("DOCS")
    with when("the user types in GARDEN's box, and both are closed"):
        show_in_window(world, "─ GARDEN ─", "❯ plan-for-sam", name="ATTACHED", shows="GARDEN", typed="plan-for-sam")
        results = stop_in_background(world, "GARDEN", "GARDEN-2")
    with then("GARDEN is held for its text, and GARDEN-2 as a chat the window can show"):
        assert results["GARDEN"].startswith("HELD") and WINDOW_TEXT in results["GARDEN"]
        assert results["GARDEN-2"].startswith("HELD") and WINDOW_UNREAD in results["GARDEN-2"]


def test_an_agents_window_in_an_iterm_tab_is_read_too_and_tests_never_see_the_machine_s_windows(world):
    with given("API and LOBBY are idle in the background, and an iTerm tab shows LOBBY with text in its box"):
        for name in ("API", "LOBBY"):
            world.status(name, "idle")
            world.start(name, "background")
        window = window_in_pane(world, where="iterm")
        show_in_window(world, "─ LOBBY ─", "❯ plan-for-sam", shows="LOBBY", typed="plan-for-sam")
    with when("LOBBY is closed"):
        results = stop_in_background(world, "LOBBY")
    with then("it is held for its text, read through iTerm"):
        assert results["LOBBY"].startswith("HELD") and WINDOW_TEXT in results["LOBBY"]
    with when("restart.terminal is tmux, so hub does not look in iTerm, and LOBBY is closed"):
        world.home.step("set", "restart.terminal", "tmux")
        results = stop_in_background(world, "LOBBY")
    with then("it is held, since hub can not read the window"):
        assert results["LOBBY"].startswith("HELD") and WINDOW_UNREAD in results["LOBBY"]
    with when("the tab is closed, an agents window that the fake ps does not list runs, and API is closed"):
        os.kill(window, signal.SIGTERM)
        clear_window_files(world)
        unlisted = subprocess.Popen(["claude", "agents"], env={**world.home.env, "HUB_FAKE_UNLISTED": "1"},
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        try:
            results = stop_in_background(world, "API")
        finally:
            unlisted.terminate()
            unlisted.wait(timeout=10)
    with then("API is stopped, since hub lists the machine's processes through the test's ps only"):
        assert results["API"].startswith("stopped") and not world.row("API")
        with open(os.path.join(world.tools, "calls.jsonl")) as handle:
            calls = [json.loads(line) for line in handle]
        assert {"tool": "ps", "args": ["-A", "-ww", "-o", "pid=,args="], "stdin": ""} in calls


def test_a_window_only_the_process_listing_shows_holds_background_chats_and_a_failed_listing_holds_them_all(world):
    with given("API, DOCS and LOBBY are idle in the background, no window is open, and the process listing fails"):
        for name in ("API", "DOCS", "LOBBY"):
            world.status(name, "idle")
            world.start(name, "background")
        fails = os.path.join(world.tools, "ps-fails")
        open(fails, "w").close()
    with when("API is closed"):
        results = stop_in_background(world, "API")
    with then("API is held, and the report says hub could not list the running processes"):
        assert results["API"].startswith("HELD") and PROCESSES_UNREAD in results["API"]
        assert WINDOW_UNREAD not in results["API"]
    with when("the machine has no ps but has /proc, as on a small Linux host, the user opens the agents list, and "
              "API is closed"):
        os.unlink(fails)
        has_ps = world.home.env["HUB_TEST_PROCESSES"]
        world.home.env["HUB_TEST_PROCESSES"] = os.path.join(world.tools, "no-ps-here")
        proc = world.home.env["HUB_TEST_PROC"]
        os.makedirs(proc)
        window = window_in_pane(world)
        show_in_window(world, LIST_FOOTER)
        results = stop_in_background(world, "API")
    with then("API is held for the window that hub found in /proc, not for a listing that failed"):
        assert os.listdir(proc) == [str(window)]
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
        assert PROCESSES_UNREAD not in results["API"]
    with when("ps is back, /proc is gone, the user opens the agents list with a model flag first, and API is "
              "closed"):
        os.kill(window, signal.SIGTERM)
        clear_window_files(world)
        wait_for(lambda: not os.listdir(proc), "the closed window to leave /proc")
        os.rmdir(proc)
        world.home.env["HUB_TEST_PROCESSES"] = has_ps
        window = window_in_pane(world, words="--model opus agents")
        show_in_window(world, LIST_FOOTER)
        results = stop_in_background(world, "API")
    with then("API is held, since the window is found by the first word that belongs to no flag"):
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
    with when("the user swaps it for a window opened for API, which left no file in the attach journal, and API and "
              "DOCS are closed"):
        os.kill(window, signal.SIGTERM)
        clear_window_files(world)
        window_in_pane(world, "ATTACHED", words="attach API")
        wait_for(lambda: journal_files(world), "the attach window's file")
        os.unlink(os.path.join(world.home.root, ".claude", "daemon", "attach-journal", journal_files(world)[0]))
        show_in_window(world, "─ API ─", name="ATTACHED")
        results = stop_in_background(world, "API", "DOCS")
    with then("DOCS is held, since that window can show any chat, and API, which it shows with an empty box, is "
              "stopped"):
        assert results["DOCS"].startswith("HELD") and WINDOW_UNREAD in results["DOCS"]
        assert results["API"].startswith("stopped") and not world.row("API") and world.row("LOBBY")


WINDOW_ROWS = [{"kind": "background", "name": "Garden", "id": "ab12cd34", "sessionId": "ab12cd34-0000"},
               {"kind": "background", "name": "Orchard", "id": "ef56ab78", "sessionId": "ef56ab78-0000"},
               {"kind": "background", "name": "orchard", "id": "99aa88bb", "sessionId": "99aa88bb-0000"}]
WIDE = "─" * 70
LIST_HEAD = ["  Claude Code v9.9.9", "  New sessions: a model · medium effort", "  /work/garden", "  2 completed",
             "  Completed"]
LIST_BOX = [WIDE, "❯ describe a task for a new session", WIDE,
            "  enter to open · space to reply · hold space to speak · ctrl+x to remove · ? for shortcuts"]


def peek(selected, typed):
    return [*LIST_HEAD[:-1], "  Completed", selected, "  ✻ Orchard  sorts the seeds   9s", "╭" + "─" * 68 + "╮",
            "│ waits for the next task" + " " * 45 + "│", "│" + " " * 68 + "│", f"│ ❯ {typed}".ljust(69) + "│",
            "╰" + "─" * 68 + "╯", "  enter to send · esc to close · ctrl+x to remove" if typed != "reply"
            else "  enter to open · space to close · hold space to speak · ctrl+x to remove"]


def chat(rule, typed, footer="  ⏵⏵ auto mode on (shift+tab to cycle)", above=("⏺ The garden plan is done",)):
    return [*above, "", rule, f"❯ {typed}".rstrip(), WIDE, footer]


@pytest.mark.parametrize("what, lines, view", [
    ("the list with its full header", [*LIST_HEAD, "❯ ✻ Garden  waits   9s", *LIST_BOX], ("list", None, "", False)),
    ("the list with a short header", ["  2 completed", "❯ ✻ Garden  waits   9s", *LIST_BOX], ("list", None, "", False)),
    ("the list whose row quotes Needs input", [*LIST_HEAD, "❯ ✻ Garden  Needs input on the plan", *LIST_BOX],
     ("list", None, "", False)),
    ("the list after the shown chat exited", [*LIST_HEAD, "❯ ∙ Garden  waits", WIDE, "❯ describe a task", WIDE,
                                              "  That session exited · enter to resume it"], ("list", None, "", False)),
    ("a chat whose line 1 prints the list's header", chat("─" * 60 + " Garden ─", "plan", above=LIST_HEAD),
     ("chat", "ab12cd34-0000", "plan", True)),
    ("a chat whose footer offers the agents", chat("─" * 60 + " Garden ─", "plan", "  ⏵⏵ auto · ← 2 agents · ↓ to manage"),
     ("chat", "ab12cd34-0000", "plan", True)),
    ("a chat that says press left again", chat("─" * 60 + " Garden ─", "", "  Press ← again to go back to agents"),
     ("chat", "ab12cd34-0000", "", True)),
    ("a chat whose body quotes the peek's frame", chat("─" * 60 + " Garden ─", "plan", above=("╰" + "─" * 20 + "╯",)),
     ("chat", "ab12cd34-0000", "plan", True)),
    ("a chat with an empty box", chat("─" * 60 + " garden ─", ""), ("chat", "ab12cd34-0000", "", True)),
    ("a chat named by its id", chat("─" * 60 + " ab12cd ─", "plan"), ("chat", "ab12cd34-0000", "plan", True)),
    ("a chat whose name two chats share", chat("─" * 60 + " Orchard ─", "plan"), ("chat", None, "plan", True)),
    ("a chat whose name no chat has", chat("─" * 60 + " Reply with the… ─", "plan"), ("chat", None, "plan", True)),
    ("a chat whose rule shows no name", chat("─" * 70, "plan"), ("chat", None, "plan", False)),
    ("an empty peek", peek("❯ ✻ Garden  waits   9s", "reply"), ("peek", "ab12cd34-0000", "", True)),
    ("a peek whose draft is the word reply", [*peek("❯ ✻ Garden  waits   9s", "reply")[:-1],
                                              "  enter to send · esc to close · ctrl+x to remove"],
     ("peek", "ab12cd34-0000", "reply", True)),
    ("a peek whose footer is cut short", [*peek("❯ ✻ Garden  waits   9s", "reply")[:-1],
                                          "  enter to open · space to cl…"], ("peek", "ab12cd34-0000", "reply", True)),
    ("a peek with text over the list", peek("❯ ✻ Garden  waits   9s", "plan-for-sam"),
     ("peek", "ab12cd34-0000", "plan-for-sam", True)),
    ("a peek whose selected line is the Completed header", [line.replace("  Completed", "❯ Completed") for line in
                                                           peek("  ✻ Garden  waits   9s", "plan")], None),
    ("a dialog under the box", [*chat("─" * 60 + " Garden ─", "")[:-1], "Do you want to proceed?",
                                "❯ 1. Yes", "Enter to select · Esc to cancel"], None),
    ("a dialog that took the box's place", ["⏺ Bash(ls)", "Do you want to proceed?", "❯ 1. Yes", "  2. No",
                                            "Enter to select · Esc to cancel"], None),
    ("a shell prompt", ["$ claude agents", "[1]+  Stopped                 claude agents", "$"], None),
    ("an unknown layout", ["some program", "that is not claude"], None),
    ("an empty screen", [], None),
    ("a screen cut short", ["  ⏵⏵ auto mode on (shift+tab to cycle)"], None),
])
def test_window_view_tells_the_list_a_peek_and_a_chat_apart_by_fixed_marks_only(what, lines, view):
    assert load_restart().window_view("\n".join(lines), WINDOW_ROWS) == view, what


def test_files_that_closed_windows_left_behind_hold_no_background_chat(world):
    with given("API, DOCS and LOBBY are idle in the background, and a window on API was killed, so its file stayed"):
        for name in ("API", "DOCS", "LOBBY"):
            world.status(name, "idle")
            world.start(name, "background")
        window = open_window(world, "attach", "API")
        close_window(window, kill=True)
        folder = os.path.dirname(window[1])
        assert os.path.exists(window[1])
    with and_("files that hold something else lie beside it"):
        for name, content in (("empty.json", ""), ("list.json", "[]"), ("odd.json", '{"pid": "x"}'),
                              ("no-time.json", json.dumps({"pid": world.row("API")["pid"]}))):
            with open(os.path.join(folder, name), "w") as handle:
                handle.write(content)
    with when("API is closed"):
        results = stop_in_background(world, "API")
    with then("it is stopped"):
        assert results["API"].startswith("stopped")
    with when("a later claude, the background chat LOBBY, got the pid of a window that was opened an hour ago, and "
              "DOCS is closed"):
        path = window[1]
        with open(path) as handle:
            opened = json.load(handle)
        with open(path, "w") as handle:
            json.dump(dict(opened, pid=world.row("LOBBY")["pid"],
                           startedAtEpochMs=opened["startedAtEpochMs"] - 3600 * 1000), handle)
        results = stop_in_background(world, "DOCS")
    with then("DOCS is stopped"):
        assert results["DOCS"].startswith("stopped")
    with when("a program that is not Claude Code got the pid, and LOBBY is closed"):
        with open(path, "w") as handle:
            json.dump(dict(opened, pid=os.getpid(), startedAtEpochMs=int(time.time() * 1000)), handle)
        results = stop_in_background(world, "LOBBY")
    with then("LOBBY is stopped, and hub logged no error"):
        assert results["LOBBY"].startswith("stopped") and world.home.errors() == ""


def test_a_restart_holds_an_open_background_chat_but_still_restarts_the_one_it_was_called_from(world):
    with given("HUB and API are idle in the background, and the user has both open"):
        for name in ("HUB", "API"):
            world.status(name, "idle")
            world.start(name, "background")
            open_window(world, "attach", name)
        world.answer("API", "ready")
        api_pid = world.row("API")["pid"]
    with when("the user asks HUB to restart every chat"):
        started, _report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--no-upgrade", "--wait", "0.1")
    with then("API is held with the reason, and HUB comes back, since the user asked for it there"):
        assert results["API"].startswith("HELD") and WINDOW_UNREAD in results["API"]
        assert world.row("API")["pid"] == api_pid and results["HUB"].endswith(": back")
        assert steps_of(world.events(started), {"HUB", "API"}) == [("stop", "HUB"), ("resume", "HUB")]


def test_auto_brings_every_chat_back_in_auto_mode_and_a_restart_never_closes_a_tab(world):
    with given("WEB runs in plan mode, DOCS in iTerm skips permissions, and LOBBY runs in the background"):
        world.start("WEB", "tmux", flags=("--model", "opus", "--permission-mode", "plan"))
        world.start("DOCS", "iterm", flags=("--effort", "high", "--dangerously-skip-permissions"))
        world.start("LOBBY", "background")
        world.status("LOBBY", "idle")
        wait_for(lambda: world.row("LOBBY").get("status") == "idle", "LOBBY's row to show a status")
        for name in ("WEB", "DOCS", "LOBBY"):
            world.answer(name, "ready")
    with when("the plan is made with --auto"):
        plan = {row["name"]: row for row in json.loads(world.restart("plan", "--auto", "--json").stdout)}
    with then("each chat's flags have auto mode in place of the mode it had"):
        assert plan["WEB"]["flags"] == ["--model", "opus", "--permission-mode", "auto"]
        assert plan["DOCS"]["flags"] == ["--effort", "high", "--permission-mode", "auto"]
        assert plan["LOBBY"]["flags"] == ["--permission-mode", "auto"]
    with when("the restart runs with --auto"):
        started, report, results = world.run_to_end("--auto", "--wait", "0.1")
    with then("every chat is back, in auto mode, and none got a bypass or dontAsk mode"):
        assert results == {"WEB": "back", "DOCS": "back", "LOBBY": results["LOBBY"]}
        assert results["LOBBY"].startswith("back as a copy with a new session id")  # the new mode is a new flag
        resumed = {line["name"]: line["args"] for line in world.events(started) if line["event"] == "resume"}
        assert resumed["WEB"][:8] == ["--resume", SESSIONS["WEB"], "-n", "WEB", "--model", "opus",
                                      "--permission-mode", "auto"]
        assert resumed["DOCS"][:8] == ["--resume", SESSIONS["DOCS"], "-n", "DOCS", "--effort", "high",
                                       "--permission-mode", "auto"]
        assert ["--permission-mode", "auto"] == [word for word in resumed["LOBBY"] if word.startswith("--perm")
                                                 or word == "auto"]
        every_word = " ".join(word for args in resumed.values() for word in args)
        assert "dangerously" not in every_word and "bypassPermissions" not in every_word
        assert "dontAsk" not in every_word
    with and_("a restart closed no tab"):
        assert world.tab_open("WEB") and world.tab_open("DOCS") and closes(world) == []


def test_a_scenario_that_fails_halfway_through_a_restart_leaves_nothing_running(world):
    with given("WEB runs in tmux with jobs in its tab, DOCS in an iTerm tab and API in the background, all ready"):
        world.start("WEB", "tmux", leftovers=True)
        world.start("DOCS", "iterm")
        world.start("API", "background")
        for name in ("WEB", "DOCS", "API"):
            world.answer(name, "ready")
    with and_("a restart with --upgrade has stopped them and waits on the upgrade"):
        hangs = os.path.join(world.chats, "update-hangs")
        open(hangs, "w").close()
        started = time.time()
        world.restart("run", "--upgrade", "--wait", "0.1")
        wait_for(lambda: [line for line in world.events(started) if line["event"] == "upgrade"], "the upgrade")
        run_pid = int(open(os.path.join(world.home.state, "restart", "lock")).read())
        jobs = [int(pid) for pid in open(world.leftover_pids).read().split()]
    with when("the scenario's teardown runs now, as it does after a failed check"):
        world.close()
    with then("no program from the scenario's folder runs any more, the restart run included"):
        assert processes_mentioning(world.folder + os.sep) == [] and has_ended(run_pid)
    with and_("the jobs in WEB's tab ended too"):
        wait_for(lambda: all(has_ended(pid) for pid in jobs), "the jobs to end", seconds=5)
    with and_("its tmux servers are gone, and so are their socket files"):
        for server in world.servers.values():
            assert subprocess.run([REAL_TMUX, "-L", server, "list-sessions"], capture_output=True).returncode != 0
            assert not os.path.exists(world.socket(server))
    with when("the upgrade would have ended"):
        os.unlink(hangs)
        time.sleep(2)
    with then("no chat comes back, because no run is left to resume it"):
        assert processes_mentioning(world.folder + os.sep) == []
        assert [line for line in world.events(started) if line["event"] == "resume"] == []


# A refused ready counts as a no

REFUSED = "auto mode refused its ready"
ASKED_AGAIN = "asked again"


def ready_command(home, *words):
    """The ready line the skill tells a chat to run, as auto mode sees it in the chat's Bash call."""
    return " ".join(["python3", "-I", os.path.join(home.plugin, "parts", "restart", "restart.py"), "ready", *words])


def refuse(home, name, command, reason="[Destructive or Unwanted Actions] The command changes the state of "
                                        "another session.", agent=None, tool_name="Bash", tool_input=None):
    """Auto mode refuses a Bash call of that chat, or a call of tool_name with tool_input, fed the way Relay.blocked
    in test_permission_relay.py feeds one."""
    data = load_fixture("claude_code", "PreToolUse.Bash.json")
    for key in ("tool_name", "tool_input", "tool_use_id"):
        data.pop(key, None)
    data.update(hook_event_name="PermissionDenied", session_id=SESSIONS[name], cwd=home.work, tool_name=tool_name,
                tool_input=tool_input or {"command": command}, tool_use_id=f"toolu_refused_{time.time_ns()}",
                permission_mode="auto", reason=reason)
    if agent:
        data["agent_id"] = agent
    return home.send("claude_code", "PermissionDenied", data)


def user_types(home, name, words="Also fix the second page, please."):
    return home.send("claude_code", "UserPromptSubmit", prompt_input(home, name, prompt=words))


def read_plan(world, *words):
    return {row["name"]: row for row in json.loads(world.restart("plan", "--json", *words).stdout)}


def refusals(world, name):
    return (world.record(name) or {}).get("ready_refused") or {}


def age_refusal(world, name, seconds):
    path = os.path.join(world.home.state, "sessions", SESSIONS[name] + ".json")
    with open(path) as handle:
        data = json.load(handle)
    data["ready_refused"] = {kind: at - seconds for kind, at in data["ready_refused"].items()}
    with open(path, "w") as handle:
        json.dump(data, handle)


def test_a_refused_ready_keeps_a_chat_open_when_old_and_with_ask_first_off_until_the_user_types_and_it_answers_ready(
        world):
    with given("WEB and DOCS run in tmux, WEB answered ready, and auto mode refused the ready DOCS ran"):
        for name in ("WEB", "DOCS"):
            world.start(name, "tmux")
        docs_pid = world.record("DOCS")["pid"]
        world.answer("WEB", "ready")
        refuse(world.home, "DOCS", ready_command(world.home))
    with when("the plan is read"):
        plan = read_plan(world)
    with then("DOCS is left, and the reason says its refused ready counts as a no"):
        assert plan["DOCS"]["action"] == "leave" and REFUSED in plan["DOCS"]["why"], plan["DOCS"]
        assert plan["WEB"]["action"] == "restart"
    with when("the refusal is 20 minutes old, past the 15 minutes a ready counts, and then asking first is off"):
        age_refusal(world, "DOCS", 20 * 60)
        aged = read_plan(world)
        world.home.step("off", "restart.ask_first")
        unasked = read_plan(world)
    with then("both plans still leave DOCS for its refusal"):
        for each in (aged, unasked):
            assert each["DOCS"]["action"] == "leave" and REFUSED in each["DOCS"]["why"], each["DOCS"]
    with when("the restart runs with asking first off"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("WEB comes back, and DOCS is untouched and named with the refusal"):
        assert results["WEB"] == "back", results
        assert REFUSED in results["DOCS"] and REFUSED in report, results
        assert touched(world, "DOCS") == [] and world.record("DOCS")["pid"] == docs_pid
    with when("the user types in DOCS while asking first is still off, and the restart runs again"):
        user_types(world.home, "DOCS")
        unasked = read_plan(world)
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("the plan leaves DOCS to be asked again, and the run does not stop it"):
        assert unasked["DOCS"]["action"] == "leave", unasked["DOCS"]
        assert ASKED_AGAIN in unasked["DOCS"]["why"] and REFUSED not in unasked["DOCS"]["why"], unasked["DOCS"]
        assert ASKED_AGAIN in results["DOCS"], results
        assert touched(world, "DOCS") == [] and world.record("DOCS")["pid"] == docs_pid
    with when("asking first is on again"):
        world.home.step("on", "restart.ask_first")
        plan = read_plan(world)
    with then("DOCS is still left, and the reason says the user typed in it since its ready was refused"):
        assert plan["DOCS"]["action"] == "leave", plan["DOCS"]
        assert ASKED_AGAIN in plan["DOCS"]["why"] and REFUSED not in plan["DOCS"]["why"], plan["DOCS"]
    with when("DOCS runs ready itself, and a restart of DOCS runs"):
        world.answer("DOCS", "ready")
        started, report, results = world.run_to_end("--no-upgrade", "--only", "DOCS", "--wait", "0.1")
    with then("DOCS is stopped and comes back"):
        assert results["DOCS"] == "back", results
        assert steps_of(world.events(started), {"DOCS"}) == [("stop", "DOCS"), ("resume", "DOCS")]
        assert world.home.errors() == ""


def test_only_a_refused_own_ready_counts_not_a_missing_verdict_another_command_another_chats_session_or_an_agent(
        world):
    names = ("WEB", "API", "DOCS", "LOBBY", "MAIL", "HUB")
    with given("six chats run in tmux, and auto mode refuses one Bash call in each"):
        for name in names:
            world.start(name, "tmux")
        refuse(world.home, "WEB", ready_command(world.home, "--for", "shutdown"),
               reason="Classifier unavailable: the request timed out")
        refuse(world.home, "API", "rm -rf build")
        refuse(world.home, "DOCS", ready_command(world.home, "--for", "shutdown", "--session", SESSIONS["WEB"]))
        refuse(world.home, "LOBBY", ready_command(world.home, "--for", "shutdown"), agent="agent-lobby-tests")
        refuse(world.home, "MAIL",
               "cd /x && python3 -I /other/hub/0.20.120/parts/restart/restart.py ready --for shutdown")
        refuse(world.home, "HUB",
               f"python3 /x/parts/restart/restart.py ready --for=shutdown --session {SESSIONS['HUB']}")
    with when("the shutdown plan is read"):
        plan = read_plan(world, "--shutdown")
    with then("only MAIL, from another hub version after a cd, and HUB, with --for= and its own --session, are left "
              "for a refused ready"):
        assert sorted(name for name, row in plan.items() if REFUSED in row["why"]) == ["HUB", "MAIL"], plan
        assert all(plan[name]["action"] == "stop" for name in ("WEB", "API", "DOCS", "LOBBY")), plan
    with and_("only their records hold a shutdown refusal, and none holds a restart refusal"):
        assert {name for name in names if refusals(world, name).get("shutdown")} == {"HUB", "MAIL"}
        assert not [name for name in names if refusals(world, name).get("restart")]
    with and_("the doctor names the two refused chats in one note"):
        # "auto mode refused", since the test's own folder name holds "refused" and shows in other doctor lines
        [line] = [line for line in restart_lines(world) if "auto mode refused" in line]
        assert line.startswith("note: ") and re.search(r"\b2\b", line), line
        assert "HUB" in line and "MAIL" in line and not [name for name in ("WEB", "API", "DOCS", "LOBBY")
                                                         if name in line], line


def test_the_newer_of_a_ready_and_its_refusal_wins_for_each_kind_and_a_refusal_while_the_run_waits_holds_the_chat(
        world):
    with given("WEB answered ready and then its ready was refused, API's ready was refused and then went through, "
               "and DOCS's ready for a shutdown was refused before it answered ready for a restart"):
        for name in ("WEB", "API", "DOCS", "LOBBY"):
            world.start(name, "tmux")
        world.answer("WEB", "ready")
        refuse(world.home, "WEB", ready_command(world.home))
        refuse(world.home, "API", ready_command(world.home))
        world.answer("API", "ready")
        refuse(world.home, "DOCS", ready_command(world.home, "--for", "shutdown"))
        world.answer("DOCS", "ready")
    with when("the restart plan and the shutdown plan are read"):
        restart_plan, shutdown_plan = read_plan(world), read_plan(world, "--shutdown")
    with then("the restart leaves WEB for its refusal and restarts API and DOCS"):
        assert restart_plan["WEB"]["action"] == "leave" and REFUSED in restart_plan["WEB"]["why"], restart_plan
        assert restart_plan["API"]["action"] == "restart" and restart_plan["DOCS"]["action"] == "restart"
    with and_("the shutdown leaves DOCS, whose ready for a restart does not end its refusal of a shutdown"):
        assert shutdown_plan["DOCS"]["action"] == "leave" and REFUSED in shutdown_plan["DOCS"]["why"], shutdown_plan
        assert REFUSED not in shutdown_plan["API"]["why"] and REFUSED not in shutdown_plan["WEB"]["why"]
    with given("LOBBY and MAIL answered ready and are busy, with asking first off"):
        world.start("MAIL", "tmux")
        world.home.step("off", "restart.ask_first")
        pids = {}
        for name in ("LOBBY", "MAIL"):
            world.answer(name, "ready")
            set_busy(world, name)
            pids[name] = world.record(name)["pid"]
    with when("a restart of both waits on LOBBY, auto mode refuses the ready that MAIL runs again, the user types "
              "in MAIL, auto mode refuses the ready that LOBBY runs again, and their turns end"):
        begun = world.begin("--only", "LOBBY,MAIL", "--no-upgrade", "--wait", "0.5")
        wait_for(lambda: "LOBBY: waiting, busy" in run_log(begun), "the run to wait on LOBBY")
        # The run checks one chat at a time, in name order, and holds a chat the moment it sees a refusal. MAIL's
        # refusal and the typing after it both land while the run still waits on LOBBY, so the run can not look
        # at MAIL between the two.
        refuse(world.home, "MAIL", ready_command(world.home))
        user_types(world.home, "MAIL")
        refuse(world.home, "LOBBY", ready_command(world.home))
        for name in ("LOBBY", "MAIL"):
            end_turn(world, name)
        _started, report, results = world.finish(begun)
    with then("both are held and still run, LOBBY for the refusal and MAIL because it is asked again"):
        assert results["LOBBY"].startswith("HELD") and REFUSED in results["LOBBY"], results
        assert results["MAIL"].startswith("HELD") and ASKED_AGAIN in results["MAIL"], results
        for name in ("LOBBY", "MAIL"):
            assert world.record(name)["pid"] == pids[name] and touched(world, name) == []
        assert world.home.errors() == ""


def test_a_chat_answers_only_for_itself_and_a_process_outside_every_chat_can_not_answer_ready(world):
    answers = os.path.join(world.home.state, "restart", "answers")

    def stored(name):
        return os.path.exists(os.path.join(answers, SESSIONS[name] + ".json"))

    with given("WEB and API run in tmux, and every chat is asked first"):
        world.home.step("set", "restart.idle_without_answer", "never")
        for name in ("WEB", "API"):
            world.start(name, "tmux")
    with when("WEB runs ready and hold with API's session"):
        ready_for_api = world.restart_as("WEB", "ready", "--session", SESSIONS["API"])
        hold_for_api = world.restart_as("WEB", "hold", "the tests still run", "--session", SESSIONS["API"])
    with and_("a process outside every chat runs ready with WEB's session"):
        outside = world.restart("ready", "--session", SESSIONS["WEB"], check=False)
    with then("each is refused with a reason, and no answer is stored for API or WEB"):
        assert ready_for_api[0] == 1 and ready_for_api[2].strip(), ready_for_api
        assert hold_for_api[0] == 1 and hold_for_api[2].strip(), hold_for_api
        assert outside.returncode == 1 and outside.stderr.strip(), outside
        assert not stored("API") and not stored("WEB")
    with when("WEB runs ready with its own session"):
        own = world.restart_as("WEB", "ready", "--session", SESSIONS["WEB"])
    with then("it goes through, and the plan restarts WEB and leaves API, which did not answer"):
        assert own[0] == 0 and stored("WEB"), own
        plan = read_plan(world)
        assert plan["WEB"]["action"] == "restart" and plan["API"]["action"] == "leave"


# restart.idle_without_answer: an idle chat with nothing to lose is stopped without a question

ASKED = "it is asked first, because "
NOT_ANSWERED = "it did not answer ready, and it is asked because "
CHANGED = "it was to stop without a question, but "


def record_path(world, name):
    return os.path.join(world.home.state, "sessions", SESSIONS[name] + ".json")


def change_record(world, name, change):
    with open(record_path(world, name)) as handle:
        data = json.load(handle)
    change(data)
    with open(record_path(world, name), "w") as handle:
        json.dump(data, handle)


def set_timer(world, name):
    """A one-time prompt on the chat's own schedule that has not come yet, kept as scheduled_prompts.note keeps it."""
    folder = os.path.join(world.home.state, "scheduled_prompts")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, SESSIONS[name] + ".json"), "w") as handle:
        json.dump({"1": {"digest": "d1", "start": "Check the deploy", "whole": True, "once": True, "arrived": None,
                         "left": None}}, handle)


def message_comes(home, name, path=None):
    """Another chat's message reaches the chat. Its prompt hook gives hub the chat's log path."""
    prompt = prompt_input(home, name, path,
                          prompt='<cross-session-message from="HUB">Please look at the build.</cross-session-message>')
    return home.send("claude_code", "UserPromptSubmit", prompt)


def log_tool_call(world, name, tool, in_agent=False):
    """The chat's log, or the log of one of its agents, holds one call of the tool, as Claude Code writes it.
    A message to the chat then gives hub the log's path."""
    path = write_transcript(world, name, world.home.work, world.home.work)
    target = os.path.join(path[:-len(".jsonl")], "subagents", "agent-a1.jsonl") if in_agent else path
    os.makedirs(os.path.dirname(target), exist_ok=True)
    call = {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_1", "name": tool, "input": {"url": "https://example.com"}}]}}
    with open(target, "a") as handle:
        handle.write(json.dumps(call, separators=(",", ":")) + "\n")
    message_comes(world.home, name, path)


def test_an_idle_chat_with_nothing_to_lose_restarts_without_a_question_and_every_other_chat_is_asked_with_its_reason(
        world):
    with given("DOCS is idle and empty and used only Bash. WEB has typed text, API a running shell, MAIL a timer. "
               "One of LOBBY's agents used a browser tool. CI answered hold 20 minutes ago. PAY runs in the "
               "background, WIKI runs an older hub, and auto mode refused the ready of NEWS"):
        world.status("WEB", "half a thought", ".typed")
        world.status("API", "npm test", ".jobs")
        for name in ("DOCS", "WEB", "API", "MAIL", "LOBBY", "CI", "WIKI", "NEWS", "HUB"):
            world.start(name, "tmux")
        world.start("PAY", "background")
        log_tool_call(world, "DOCS", "Bash")
        log_tool_call(world, "LOBBY", "mcp__browser__navigate", in_agent=True)
        set_timer(world, "MAIL")
        world.answer("CI", "hold", "the tests still run")
        age_answer(world, "CI", 20 * 60)
        change_record(world, "CI", lambda data: data.update(held_at=data["held_at"] - 20 * 60))
        change_record(world, "WIKI", lambda data: data.pop("marks_refusals"))
        refuse(world.home, "NEWS", ready_command(world.home))
        pids = {name: world.record(name)["pid"] for name in ("WEB", "API", "MAIL", "LOBBY", "CI", "WIKI", "NEWS")}
    with when("HUB plans the restart"):
        plan = read_plan(world, "--caller", SESSIONS["HUB"])
    with then("DOCS is to restart without a question, and so is WEB, since text in its box may be a grey suggestion"):
        for name in ("DOCS", "WEB"):
            assert plan[name]["action"] == "restart" and plan[name].get("unasked") is True, plan[name]
    with and_("every other chat is to be asked, each with its reason"):
        reasons = {"API": "background work", "MAIL": "schedule", "LOBBY": "outside tool",
                   "CI": "hold", "PAY": "background chat", "WIKI": "older hub"}
        for name, words in reasons.items():
            assert plan[name]["why"].startswith(ASKED) and words in plan[name]["why"], plan[name]
            assert not plan[name].get("unasked"), plan[name]
    with and_("NEWS is left for its refusal"):
        assert plan["NEWS"]["action"] == "leave" and REFUSED in plan["NEWS"]["why"], plan["NEWS"]
    with when("the restart runs, and no chat answers"):
        started, report, results = world.run_to_end("--no-upgrade", "--caller", SESSIONS["HUB"], "--leave-caller",
                                                    "--wait", "0.1")
    with then("DOCS stopped and came back, and nothing but /exit was typed into it"):
        assert results["DOCS"] == "back", results
        assert touched(world, "DOCS") == ["stop", "resume"]
    with and_("every other chat runs untouched, named with its reason"):
        for name, pid in pids.items():
            assert world.record(name)["pid"] == pid and touched(world, name) == [], name
        for name in reasons:
            assert results[name].startswith(NOT_ANSWERED), results
        assert REFUSED in results["NEWS"], results
    with and_("WEB is held, since its text is typed, and its box holds exactly that text again"):
        assert results["WEB"].startswith("HELD, not restarted: text is typed in its input box"), results
        assert "taken back" in results["WEB"], results
        box = [line for line in world.screen("WEB").splitlines() if line.startswith("❯")]
        assert box == ["❯ half a thought"], box
        assert world.home.errors() == ""


def test_an_idle_chat_that_changes_between_the_plan_and_its_stop_is_held_and_the_report_says_what_changed(world):
    with given("API answered ready and is busy, and DOCS, LOBBY, MAIL and WEB are idle with nothing to lose"):
        for name in ("API", "DOCS", "LOBBY", "MAIL", "WEB"):
            world.start(name, "tmux")
        world.answer("API", "ready")
        set_busy(world, "API")
        pids = {name: world.record(name)["pid"] for name in ("DOCS", "LOBBY", "MAIL")}
    with when("a restart waits for API, the user types in DOCS, a message comes to LOBBY, a shell starts in MAIL, "
              "and then API's turn ends"):
        begun = world.begin("--no-upgrade", "--wait", "0.5")
        wait_for(lambda: "API: waiting, busy" in run_log(begun), "the run to wait on API")
        user_types(world.home, "DOCS")
        message_comes(world.home, "LOBBY")
        world.status("MAIL", "npm test", ".jobs")
        end_turn(world, "API")
        _started, report, results = world.finish(begun)
    with then("API and WEB came back"):
        assert results["API"] == "back" and results["WEB"] == "back", results
    with and_("DOCS, LOBBY and MAIL are held untouched, and the report says what changed in each"):
        for name, words in (("DOCS", "the user typed"), ("LOBBY", "a message came"), ("MAIL", "background work")):
            assert results[name].startswith("HELD") and CHANGED in results[name] and words in results[name], results
            assert world.record(name)["pid"] == pids[name] and touched(world, name) == [], name
        assert world.home.errors() == ""


def test_with_never_every_chat_is_asked_and_with_restart_only_a_shutdown_still_asks(world):
    with given("DOCS is idle with nothing to lose, and the choice is never"):
        world.start("DOCS", "tmux")
        pid = world.record("DOCS")["pid"]
        world.home.step("set", "restart.idle_without_answer", "never")
    with when("the plan is read and the restart runs"):
        plan = read_plan(world)
        _started, _report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("DOCS is asked first as before, and the run leaves it untouched"):
        assert plan["DOCS"]["why"] == "it is asked first" and not plan["DOCS"].get("unasked"), plan["DOCS"]
        assert results["DOCS"] == "it did not answer ready", results
        assert world.record("DOCS")["pid"] == pid and touched(world, "DOCS") == []
    with when("the choice is restart, and a shutdown runs"):
        world.home.step("set", "restart.idle_without_answer", "restart")
        shutdown = read_plan(world, "--shutdown")
        _started, _report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("the shutdown still asks DOCS, and leaves it running"):
        assert shutdown["DOCS"]["why"] == "it is asked first" and not shutdown["DOCS"].get("unasked"), shutdown
        assert results["DOCS"] == "it did not answer ready", results
        assert world.record("DOCS")["pid"] == pid and touched(world, "DOCS") == []
    with when("a restart runs"):
        _started, _report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("DOCS restarts without a question"):
        assert results["DOCS"] == "back", results
        assert touched(world, "DOCS") == ["stop", "resume"]


def test_a_chat_with_a_refused_tool_call_waiting_for_the_user_is_asked(world):
    with given("auto mode refused a tool call in API, and gave no verdict on one in WEB, and DOCS is idle"):
        for name in ("API", "WEB", "DOCS"):
            world.start(name, "tmux")
        refuse(world.home, "API", "rm -rf build")
        refuse(world.home, "WEB", "rm -rf build", reason="Classifier unavailable: the request timed out")
        pid = world.record("API")["pid"]
    with when("the plan is read and the restart runs"):
        plan = read_plan(world)
        _started, _report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("API is asked, because its refused call waits for the user, and it runs untouched"):
        assert plan["API"]["why"].startswith(ASKED) and "refused" in plan["API"]["why"], plan["API"]
        assert results["API"].startswith(NOT_ANSWERED), results
        assert world.record("API")["pid"] == pid and touched(world, "API") == []
    with and_("WEB, whose call got no verdict, and DOCS restart without a question"):
        assert plan["WEB"].get("unasked") and plan["DOCS"].get("unasked"), plan
        assert results["WEB"] == results["DOCS"] == "back", results


def test_a_chat_whose_ready_auto_mode_refused_is_never_stopped_without_its_own_ready(world):
    with given("auto mode refused the shutdown ready of DOCS, and the choice is always"):
        world.start("DOCS", "tmux")
        pid = world.record("DOCS")["pid"]
        refuse(world.home, "DOCS", ready_command(world.home, "--for", "shutdown"))
    with when("the restart plan and the shutdown plan are read"):
        restart_plan, shutdown_plan = read_plan(world), read_plan(world, "--shutdown")
    with then("the restart asks DOCS for the refused ready, and the shutdown leaves it for the refusal"):
        assert restart_plan["DOCS"]["why"].startswith(ASKED) and "refused" in restart_plan["DOCS"]["why"]
        assert shutdown_plan["DOCS"]["action"] == "leave" and REFUSED in shutdown_plan["DOCS"]["why"]
    with when("the user types in DOCS, and a restart and a shutdown run"):
        user_types(world.home, "DOCS")
        _started, _report, restarted = world.run_to_end("--no-upgrade", "--wait", "0.1")
        _started, _report, shut = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("neither stops DOCS"):
        assert restarted["DOCS"].startswith(NOT_ANSWERED) and "refused" in restarted["DOCS"], restarted
        assert ASKED_AGAIN in shut["DOCS"], shut
        assert world.record("DOCS")["pid"] == pid and touched(world, "DOCS") == []


def test_the_doctor_names_an_idle_chat_with_nothing_to_lose_that_a_restart_would_not_ask(world):
    with given("DOCS and WEB run in tmux panes, DOCS is idle with nothing to lose, and WEB has typed text and a "
               "shell still running"):
        world.status("WEB", "half a thought", ".typed")
        world.status("WEB", "npm test", ".jobs")
        world.start("DOCS", "tmux")
        world.start("WEB", "tmux")
    with when("the user runs hub doctor"):
        line = restart_lines(world)[0]
    with then("the note says both could come back, that DOCS would not be asked, and that WEB is asked first"):
        assert "could bring back DOCS (tmux), WEB (tmux)." in line, line
        assert "DOCS is idle with nothing to lose and would not be asked. Each other one is asked first." in line, line
        assert world.home.errors() == ""


def open_task(world, name, task_id="task1", kind="job"):
    """A running task of the chat on hub's task list, kept as the task list keeps one: a job is a shell or a monitor."""
    folder = os.path.join(world.home.state, "task_list", "tasks")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, task_id + ".json")
    with open(path, "w") as handle:
        json.dump({"id": task_id, "kind": kind, "state": "running", "owner": {"session": SESSIONS[name]}}, handle)
    return path


def permission_prompt(home, name):
    """A permission prompt opens in the chat, fed the way Relay.ask in test_permission_relay.py feeds one."""
    data = load_fixture("claude_code", "PreToolUse.Bash.json")
    data.pop("tool_use_id", None)
    data.update(hook_event_name="PermissionRequest", session_id=SESSIONS[name], cwd=home.work, tool_name="Bash",
                tool_input={"command": "rm -rf build"}, permission_mode="default", permission_suggestions=[])
    return home.send("claude_code", "PermissionRequest", data)


def test_a_chat_in_any_unclear_state_is_asked_and_a_broken_task_or_schedule_file_counts_as_unclear(world):
    with given("the task list is on. The listing shows API busy, DOCS has an open task, a permission prompt waits "
               "in WEB, the schedule file of MAIL is broken, hub has no log path for CI, the log of WIKI can not be "
               "read, and NEWS is idle with nothing to lose"):
        world.home.step("on", "task_list")
        for name in ("API", "DOCS", "WEB", "MAIL", "CI", "WIKI", "NEWS"):
            world.start(name, "tmux")
        set_busy(world, "API")
        task = open_task(world, "DOCS")
        permission_prompt(world.home, "WEB")
        set_timer(world, "MAIL")
        with open(os.path.join(world.home.state, "scheduled_prompts", SESSIONS["MAIL"] + ".json"), "w") as handle:
            handle.write('{"1": {"digest": "d1", "start": "Check')
        change_record(world, "CI", lambda data: data.pop("transcript_path", None))
        change_record(world, "WIKI", lambda data: data.update(transcript_path=world.home.work))
    with when("the restart is planned"):
        plan = read_plan(world)
    with then("each of them is asked, with its reason"):
        reasons = {"API": "listing shows it busy", "DOCS": "open task", "WEB": "permission prompt",
                   "MAIL": "schedule could not be read", "CI": "where its log is", "WIKI": "log could not be read"}
        for name, words in reasons.items():
            assert plan[name]["why"].startswith(ASKED) and words in plan[name]["why"], plan[name]
            assert not plan[name].get("unasked"), plan[name]
    with and_("NEWS would restart without a question"):
        assert plan["NEWS"].get("unasked") is True, plan["NEWS"]
    with when("the task file is cut off, and the restart is planned again"):
        with open(task, "w") as handle:
            handle.write('{"id": "task1", "state": "runn')
        plan = read_plan(world)
    with then("NEWS is asked too, since hub can not tell whether it has an open task"):
        assert plan["NEWS"]["why"].startswith(ASKED) and "task list could not be read" in plan["NEWS"]["why"], plan
        assert world.home.errors() == ""


PATH_UNKNOWN = "hub does not know where this chat's saved file is"


def test_a_chat_whose_saved_file_is_gone_or_unknown_is_held_ready_or_not_in_a_restart_and_a_shutdown(world):
    with given("DOCS, NEWS and CI are idle with nothing to lose, API and WEB answered ready, the files that save "
               "DOCS and API are taken away, and CI and WEB have no saved-file path"):
        for name in ("DOCS", "NEWS", "CI", "API", "WEB"):
            world.start(name, "tmux")
        for name in ("API", "WEB"):
            world.answer(name, "ready")
        for name in ("DOCS", "API"):
            os.remove(world.record(name)["transcript_path"])
        for name in ("CI", "WEB"):
            change_record(world, name, lambda data: data.pop("transcript_path", None))
        lost = ("this chat's saved file is not there, so a resume could not bring it back, and hub leaves the chat "
                "running")
        unknown = PATH_UNKNOWN + ", so it leaves the chat running"
        held = {"DOCS": lost, "API": lost, "CI": unknown, "WEB": unknown}
        pids = {name: world.record(name)["pid"] for name in held}
    with when("the restart is planned"):
        plan = read_plan(world)
    with then("DOCS is left with its reason and not asked, the ready API and WEB are left with theirs, and NEWS "
              "would restart without a question"):
        assert plan["DOCS"]["action"] == "leave" and "saved file is not there" in plan["DOCS"]["why"], plan["DOCS"]
        assert not plan["DOCS"]["why"].startswith(ASKED), plan["DOCS"]
        for name in ("API", "WEB"):
            assert plan[name]["action"] == "leave" and held[name] in plan[name]["why"], plan[name]
        assert plan["NEWS"].get("unasked") is True, plan["NEWS"]
    with when("asking first is switched off, and the restart runs"):
        world.home.step("off", "restart.ask_first")
        _started, _report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("DOCS, API, CI and WEB run on untouched, each named with its reason, and NEWS came back"):
        for name, reason in held.items():
            assert reason in results[name], results
            assert world.record(name)["pid"] == pids[name] and touched(world, name) == [], results
        assert results["NEWS"] == "back", results
    with when("a shutdown is planned with asking first still off"):
        plan = {row["name"]: row for row in json.loads(world.restart("plan", "--shutdown", "--json").stdout)}
    with then("DOCS is left again"):
        assert plan["DOCS"]["action"] == "leave" and "saved file is not there" in plan["DOCS"]["why"], plan["DOCS"]
    with when("the shutdown runs"):
        _started, _report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("DOCS, API, CI and WEB still run untouched, each named with its reason, and only NEWS is stopped"):
        for name, reason in held.items():
            assert reason in results[name], results
            assert world.record(name)["pid"] == pids[name] and touched(world, name) == [], results
            assert world.tab_open(name), name
        assert results["NEWS"].startswith("stopped, not resumed"), results
        assert world.home.errors() == ""


def test_the_calling_chat_is_held_too_when_its_saved_file_is_gone_or_unknown_in_a_restart_and_in_a_shutdown(world):
    with given("HUB and NEWS are idle with nothing to lose, and then the file that saves HUB is taken away"):
        for name in ("HUB", "NEWS"):
            world.start(name, "tmux")
        os.remove(world.record("HUB")["transcript_path"])
        pid = world.record("HUB")["pid"]
    with when("HUB plans a restart and a shutdown"):
        restart_plan = read_plan(world, "--caller", SESSIONS["HUB"])
        shutdown_plan = read_plan(world, "--shutdown", "--caller", SESSIONS["HUB"])
    with then("both leave HUB, with its reason"):
        for plan in (restart_plan, shutdown_plan):
            assert plan["HUB"]["action"] == "leave" and "saved file is not there" in plan["HUB"]["why"], plan["HUB"]
    with when("HUB runs the restart"):
        _started, _report, results = world.run_to_end("--no-upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.1")
    with then("HUB runs on untouched, named with its reason, and NEWS came back"):
        assert "saved file is not there" in results["HUB"], results
        assert world.record("HUB")["pid"] == pid and touched(world, "HUB") == [], results
        assert results["NEWS"] == "back", results
    with when("HUB's record then names no saved-file path at all, and HUB plans a restart and a shutdown"):
        change_record(world, "HUB", lambda data: data.pop("transcript_path", None))
        restart_plan = read_plan(world, "--caller", SESSIONS["HUB"])
        shutdown_plan = read_plan(world, "--shutdown", "--caller", SESSIONS["HUB"])
    with then("both leave HUB, since hub does not know where its saved file is"):
        for plan in (restart_plan, shutdown_plan):
            assert plan["HUB"]["action"] == "leave" and PATH_UNKNOWN in plan["HUB"]["why"], plan["HUB"]
    with when("HUB runs the shutdown"):
        _started, _report, results = world.run_to_end("--caller", SESSIONS["HUB"], "--wait", "0.1", verb="shutdown")
    with then("HUB runs on untouched, named with its reason, and NEWS is stopped"):
        assert PATH_UNKNOWN in results["HUB"], results
        assert world.record("HUB")["pid"] == pid and touched(world, "HUB") == [], results
        assert results["NEWS"].startswith("stopped, not resumed"), results
        assert world.home.errors() == ""


def test_a_refused_tool_call_asks_its_chat_until_its_next_prompt_even_once_the_relay_lets_it_go(world):
    with given("auto mode refused a web fetch in API, the relay has since dropped its record of it, and DOCS is idle"):
        for name in ("API", "DOCS"):
            world.start(name, "tmux")
        refuse(world.home, "API", None, tool_name="WebFetch", tool_input={"url": "https://example.com/build"})
        waiting = os.path.join(world.home.state, "relay", "waiting")
        assert os.listdir(waiting), "the relay kept no record of the refusal"
        for file_name in os.listdir(waiting):
            os.unlink(os.path.join(waiting, file_name))
    with when("the restart is planned"):
        plan = read_plan(world)
    with then("API is asked, because its refused call may still wait for the user, and DOCS is not"):
        assert plan["API"]["why"].startswith(ASKED) and "refused" in plan["API"]["why"], plan["API"]
        assert plan["DOCS"].get("unasked") is True, plan["DOCS"]
    with when("a message comes to API, and the restart is planned again"):
        message_comes(world.home, "API")
        plan = read_plan(world)
    with then("API would restart without a question, as its thread went on"):
        assert plan["API"].get("unasked") is True, plan["API"]
        assert world.home.errors() == ""


def restart_line(home, *words):
    """A restart.py command as auto mode sees it in a Bash call."""
    return " ".join(["python3", "-I", os.path.join(home.plugin, "parts", "restart", "restart.py"), *words])


def record_of(world, name):
    with open(record_path(world, name)) as handle:
        return json.load(handle)


def refused_marks(world):
    return {name: record_of(world, name).get("refused_call_at") for name in ("WEB", "DOCS", "API")}


def test_a_refused_restart_or_reload_marks_each_chat_it_names_and_a_prompt_records_the_running_hub(world):
    with open(os.path.join(world.home.plugin, ".claude-plugin", "plugin.json")) as handle:
        running = json.load(handle)["version"]
    with given("WEB, DOCS and API are idle, and HUB, which has no record here, runs the restart commands"):
        for name in ("WEB", "DOCS", "API"):
            world.start(name, "tmux")
    with then("each chat's start hook records the hub that runs it, before any prompt"):
        for name in ("WEB", "DOCS", "API"):
            started = record_of(world, name)
            assert started.get("hub_version") == running and started.get("hub_version_at"), started
            assert "prompted" not in started, started
    with when("auto mode refuses HUB's reload of WEB with no verdict"):
        refuse(world.home, "HUB", restart_line(world.home, "reload", "--only", "WEB"),
               reason="Classifier unavailable, so this action was not checked. Try again.")
    with then("no chat is marked"):
        assert refused_marks(world) == {"WEB": None, "DOCS": None, "API": None}
    with when("auto mode refuses an agent's reload of WEB and DOCS as one --only= value"):
        refuse(world.home, "HUB", restart_line(world.home, "reload", "--only=WEB,DOCS", "--caller", SESSIONS["HUB"]),
               agent="agent-seed-order")
    with then("WEB and DOCS get the time of the refusal, and API does not"):
        first = refused_marks(world)
        assert first["WEB"] and first["DOCS"] and first["API"] is None, first
    with when("a message reaches WEB"):
        message_comes(world.home, "WEB")
    with then("WEB's prompt comes after its mark, and its record names the hub that runs its hooks"):
        web = record_of(world, "WEB")
        assert web["prompted"] >= web["refused_call_at"], web
        assert web.get("hub_version") == running and web.get("hub_version_at") >= web["refused_call_at"], web
    with when("auto mode refuses a restart of every chat but API"):
        refuse(world.home, "HUB", restart_line(world.home, "run", "--skip", "API", "--no-upgrade"))
    with then("WEB and DOCS are marked again, and API is still not"):
        second = refused_marks(world)
        assert second["WEB"] > first["WEB"] and second["DOCS"] > first["DOCS"] and second["API"] is None, second
    with when("the chat listing fails, and auto mode refuses a restart of API by name"):
        open(os.path.join(world.chats, "listing-fails"), "w").close()
        cached = os.path.join(world.home.state, "sessions", "listing.json")
        if os.path.exists(cached):
            os.unlink(cached)
        refuse(world.home, "HUB", restart_line(world.home, "run", "--only", "API"))
    with then("API's live record is found by its title and marked, and the others are left as they were"):
        third = refused_marks(world)
        assert third["API"] and (third["WEB"], third["DOCS"]) == (second["WEB"], second["DOCS"]), third
    with when("the listing works again, API takes the name WEB, and auto mode refuses a reload of WEB"):
        os.unlink(os.path.join(world.chats, "listing-fails"))
        world.type("API", "/rename WEB")
        wait_for(lambda: (world.row("API") or {}).get("name") == "WEB", "API to be named WEB")
        if os.path.exists(cached):
            os.unlink(cached)
        refuse(world.home, "HUB", restart_line(world.home, "reload", "--only=WEB"))
    with then("both chats named WEB are marked again, and DOCS is left as it was"):
        fourth = refused_marks(world)
        assert fourth["WEB"] > third["WEB"] and fourth["API"] > third["API"], fourth
        assert fourth["DOCS"] == third["DOCS"], fourth
        assert world.home.errors() == ""


def test_a_close_refused_after_the_shutdown_was_planned_holds_the_chat_even_with_its_ready(world):
    with given("API and WEB answered ready for a shutdown, API is busy, and DOCS is idle with nothing to lose"):
        for name in ("API", "WEB", "DOCS"):
            world.start(name, "tmux")
        for name in ("API", "WEB"):
            world.answer(name, "ready", "--for", "shutdown")
        set_busy(world, "API")
        pids = {name: world.record(name)["pid"] for name in ("WEB", "DOCS")}
    with when("a shutdown waits for API, auto mode refuses HUB's dispose of WEB and DOCS, and API's turn ends"):
        begun = world.begin("--wait", "0.5", verb="shutdown")
        wait_for(lambda: "API: waiting, busy" in run_log(begun), "the run to wait on API")
        step = "python3 -I " + os.path.join(world.home.plugin, "lib", "hub_switch.py")
        refuse(world.home, "HUB", f"{step} chats dispose {SESSIONS['WEB']} {SESSIONS['DOCS']}")
        end_turn(world, "API")
        _started, _report, results = world.finish(begun)
    with then("API stopped, and WEB and DOCS run untouched, held for the refused close"):
        assert results["API"].startswith("stopped"), results
        for name, pid in pids.items():
            assert "refused" in results[name] and "close" in results[name], results
            assert world.record(name)["pid"] == pid and touched(world, name) == [], name
        assert world.home.errors() == ""


def test_a_restart_writes_what_it_did_to_the_record_of_each_chat_it_selected(world, tmp_path):
    removed = tmp_path / "removed-project"
    removed.mkdir()
    chats = ("WEB", "DOCS", "API", "MAIL", "CI", "PAY")
    with given("WEB has half a sentence in its box, DOCS took the place of its shell, API's folder is removed, MAIL "
               "is idle, CI is left out and PAY has no record, and each of them said ready"):
        world.status("WEB", "half a thought", ".typed")
        world.start("DOCS", "tmux", launcher="exec")
        world.start("API", "tmux", cwd=str(removed))
        for name in ("WEB", "MAIL", "CI", "PAY"):
            world.start(name, "tmux")
        for name in chats:
            world.answer(name, "ready")
        removed.rmdir()
        os.unlink(record_path(world, "PAY"))
        assert not any("restart" in record_of(world, name) for name in chats if name != "PAY")
    with when("a restart runs for every chat but CI"):
        started, _report, results = world.run_to_end("--skip", "CI", "--no-upgrade", "--wait", "0.1")
        outcomes = {name: record_of(world, name).get("restart") for name in chats if name != "PAY"}
        ended = time.time()
    with then("WEB is held until its next prompt, since a stop would type behind its text again"):
        web = outcomes["WEB"]
        assert (web["outcome"], web["until_prompt"]) == ("HELD", True) and web["why"].startswith(
            "text is typed in its input box"), outcomes
    with and_("DOCS and API need a restart by hand, as no later run could get past their reason"):
        assert {name: {key: value for key, value in outcomes[name].items() if key != "at"}
                for name in ("DOCS", "API")} == {
            "DOCS": {"outcome": "BY_HAND", "why": "it was not started from a shell, so /exit would close its tab",
                     "until_prompt": False},
            "API": {"outcome": "BY_HAND", "why": f"its folder {removed} is gone, so it could not come back",
                    "until_prompt": False}}, outcomes
    with and_("MAIL came back, and its new record says it restarted"):
        assert results["MAIL"] == "back", results
        assert (outcomes["MAIL"]["outcome"], outcomes["MAIL"]["until_prompt"]) == ("RESTARTED", False), outcomes
        assert all(started <= outcomes[name]["at"] <= ended for name in ("WEB", "DOCS", "API", "MAIL")), outcomes
    with and_("CI, which the run left out, gets no outcome, and PAY gets no record"):
        assert outcomes["CI"] is None and not os.path.exists(record_path(world, "PAY")), outcomes
        assert world.home.errors() == ""

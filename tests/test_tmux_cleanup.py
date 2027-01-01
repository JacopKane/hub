"""The suite ends the tmux servers it starts, even when a run is stopped partway.

Tests start private tmux servers named zzt, then the pid of the pytest run,
then a few letters, such as zzt4242r. A run ends its own servers when it
finishes and when it gets SIGTERM or SIGINT. A run killed with SIGKILL cannot
do that, so a watcher process ends them then, and the fake chats end by
themselves. Each run also starts by ending the servers whose run is gone. A server
whose run still lives, such as a parallel run, is left alone, and so is every
name that does not have the suite's shape.

Each scenario starts a real pytest run on tests/fixtures/tmux_child_run.py
with TMUX_TMPDIR set to a folder of its own, so it sees only the servers the
scenario made. tmux is real.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import pytest

from conftest import REPO
from steps import and_, given, then, when
from test_restart import has_ended
from tmux_servers import alive, fresh_server_name, run_pid

REAL_TMUX = shutil.which("tmux")
CHILD = os.path.join(REPO, "tests", "fixtures", "tmux_child_run.py")


def wait_for(check, what, seconds=30):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError(f"waited {seconds} s for {what}")


def a_dead_pid():
    """The pid of a process that has ended."""
    process = subprocess.Popen(["true"])
    process.wait()
    assert not alive(process.pid)
    return process.pid


class Sockets:
    """tmux servers in a socket folder of the scenario's own. A short path, because a socket path has a limit."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="zt", dir="/tmp")
        self.folder = os.path.join(self.root, f"tmux-{os.getuid()}")
        self.env = {**os.environ, "TMUX_TMPDIR": self.root}

    def path(self, name):
        return os.path.join(self.folder, name)

    def start(self, name):
        subprocess.run([REAL_TMUX, "-L", name, "-f", os.devnull, "new-session", "-d", "-s", "main", "sleep 600"],
                       env=self.env, check=True, capture_output=True)
        assert self.running(name)

    def running(self, name):
        return subprocess.run([REAL_TMUX, "-S", self.path(name), "has-session"], capture_output=True).returncode == 0

    def names(self):
        return sorted(os.listdir(self.folder)) if os.path.isdir(self.folder) else []

    def close(self):
        for name in self.names():
            subprocess.run([REAL_TMUX, "-S", self.path(name), "kill-server"], capture_output=True)
        shutil.rmtree(self.root, ignore_errors=True)

    def child(self, mode, folder, tmux_folder=None, ignore_sigint=False):
        """A pytest run of the child test, started and not waited for.

        tmux_folder goes first on its PATH, so a tmux there stands in for the real one.
        With ignore_sigint the run starts with SIGINT ignored, as a shell script starts a job with &.
        """
        env = {**self.env, "HUB_TMUX_CHILD": str(folder), "HUB_TMUX_CHILD_MODE": mode}
        if tmux_folder:
            env["PATH"] = f"{tmux_folder}{os.pathsep}{env['PATH']}"
        ignore = (lambda: signal.signal(signal.SIGINT, signal.SIG_IGN)) if ignore_sigint else None
        return subprocess.Popen([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", CHILD], cwd=REPO,
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                preexec_fn=ignore)

    def run_child(self, mode, folder, tmux_folder=None):
        process = self.child(mode, folder, tmux_folder)
        output, _ = process.communicate(timeout=120)
        assert process.returncode == 0, output
        return output


def the_childs_server(process, folder):
    """The name of the server the child run started, once it runs."""
    ready = os.path.join(folder, "ready")
    wait_for(lambda: os.path.exists(ready) or process.poll() is not None, "the child's server")
    assert os.path.exists(ready), process.communicate()[0]
    server = open(ready).read()
    assert server == f"zzt{process.pid}c"
    return server


def stop(process):
    if process.poll() is None:
        process.kill()
        process.wait()


def a_tmux_that_cannot_end_a_server(folder):
    """A tmux in folder that fails on kill-server, as when a server does not answer, and is the real one otherwise."""
    os.makedirs(folder)
    script = os.path.join(folder, "tmux")
    with open(script, "w") as handle:
        handle.write(f'#!/bin/sh\nfor arg in "$@"; do [ "$arg" = kill-server ] && exit 1; done\nexec "{REAL_TMUX}" "$@"\n')
    os.chmod(script, 0o755)
    return folder


@pytest.fixture
def sockets():
    if REAL_TMUX is None:
        pytest.fail("tmux is missing; the test image and macOS CI both install it")
    made = Sockets()
    try:
        yield made
    finally:
        made.close()


def test_servers_left_by_a_run_that_is_gone_are_ended_when_the_next_run_starts(sockets, tmp_path):
    with given("a run was killed and left its servers, in today's names and in the older zztest name"):
        dead = a_dead_pid()
        left = [f"zzt{dead}r", f"zzt{dead}i", f"zztest{dead}", f"zztest{dead}none"]
        for name in left:
            sockets.start(name)
    with and_("one more left only a socket file, with no server behind it"):
        sockets.start(f"zzt{dead}p")
        subprocess.run([REAL_TMUX, "-S", sockets.path(f"zzt{dead}p"), "kill-server"], capture_output=True)
        assert os.path.exists(sockets.path(f"zzt{dead}p"))
    with when("a new run starts and ends"):
        sockets.run_child("quick", tmp_path)
    with then("each of those servers has ended, and its socket file is gone"):
        assert not any(sockets.running(name) for name in left)
        assert sockets.names() == []


def test_a_server_whose_run_still_lives_is_left_alone(sockets, tmp_path):
    with given("this run started a server, and a run that is gone left one"):
        own = f"zzt{os.getpid()}r"
        dead = f"zzt{a_dead_pid()}r"
        sockets.start(own)
        sockets.start(dead)
    with and_("a long-lived process started one in the older name"):
        sleeper = subprocess.Popen(["sleep", "300"])
        sleepers = f"zztest{sleeper.pid}"
        sockets.start(sleepers)
    try:
        with when("a parallel run starts and ends"):
            sockets.run_child("quick", tmp_path)
        with then("the server of the run that is gone has ended"):
            assert not sockets.running(dead)
        with and_("the servers whose run still lives still run"):
            assert sockets.running(own) and sockets.running(sleepers)
    finally:
        sleeper.kill()
        sleeper.wait()


def test_a_server_outside_the_suite_names_is_left_alone(sockets, tmp_path):
    with given("servers whose names do not have the suite's shape, though some hold the pid of a run that is gone"):
        dead = a_dead_pid()
        others = ["default", "zztest", "zztmain", f"other{dead}r", f"zz{dead}t", f"zzt{dead}-r", f"zzt{dead}r2"]
        for name in others:
            sockets.start(name)
    with and_("one server that does have it"):
        sockets.start(f"zzt{dead}r")
    with when("a new run starts and ends"):
        sockets.run_child("quick", tmp_path)
    with then("only the server with the suite's shape has ended"):
        assert not sockets.running(f"zzt{dead}r")
        assert sockets.names() == sorted(others)
        assert all(sockets.running(name) for name in others)


@pytest.mark.parametrize("ending", ["SIGTERM", "SIGINT", "the run ends"])
def test_a_run_that_is_stopped_or_ends_leaves_no_server(sockets, tmp_path, ending):
    with given("a run whose test started a private tmux server and did not end it"):
        process = sockets.child("leave" if ending == "the run ends" else "hold", tmp_path)
        try:
            server = the_childs_server(process, tmp_path)
            if ending != "the run ends":  # a run that ends by itself may already be gone by now
                assert sockets.running(server)
                with when(f"the run gets {ending}"):
                    process.send_signal(getattr(signal, ending))
            with then("the run exits"):
                output, _ = process.communicate(timeout=60)
        finally:
            stop(process)
    with and_("its server has ended, and its socket file is gone"):
        assert not sockets.running(server), output
        assert sockets.names() == [], output


def test_a_run_that_is_killed_leaves_no_server_and_no_fake_chat(sockets, tmp_path):
    with given("a run whose test holds a private tmux server, a background chat, a window and a chat process"):
        process = sockets.child("hold-chats", tmp_path)
        pids = []
        try:
            server = the_childs_server(process, tmp_path)
            pids = json.load(open(tmp_path / "pids"))
            assert sockets.running(server) and len(pids) == 3 and all(alive(pid) for pid in pids)
            with and_("this run, which goes on, has a server of its own"):
                own = f"zzt{os.getpid()}r"
                sockets.start(own)
            with when("the run gets SIGKILL, and no other run starts"):
                process.kill()
                process.wait()
            with then("its server ends, its socket file goes, and each fake chat ends"):
                wait_for(lambda: sockets.names() == [own], "the killed run's server to end", seconds=15)
                assert not sockets.running(server)
                wait_for(lambda: all(has_ended(pid) for pid in pids), "the fake chats to end", seconds=15)
            with and_("the server of the run that goes on still runs"):
                assert sockets.running(own)
        finally:
            stop(process)
            for pid in pids:
                if alive(pid):
                    os.kill(pid, signal.SIGKILL)


def test_a_name_with_a_number_too_large_for_a_pid_is_left_alone_and_the_run_goes_on(sockets, tmp_path):
    with given("servers whose names have the suite's shape, with a number no process id can have"):
        odd = ["zzt2147483648r", "zztest99999999999999999999"]
        for name in odd:
            sockets.start(name)
    with and_("a server left by a run that is gone"):
        dead = f"zzt{a_dead_pid()}r"
        sockets.start(dead)
    with when("a new run starts and ends"):
        sockets.run_child("quick", tmp_path)
    with then("the run passed, and the server of the run that is gone has ended"):
        assert not sockets.running(dead)
    with and_("the servers with the odd numbers still run"):
        assert sockets.names() == sorted(odd)
        assert all(sockets.running(name) for name in odd)


def test_a_run_that_ignores_sigint_keeps_its_server_until_it_ends(sockets, tmp_path):
    with given("a run started with SIGINT ignored, whose test holds a private tmux server"):
        process = sockets.child("hold", tmp_path, ignore_sigint=True)
    try:
        server = the_childs_server(process, tmp_path)
        with when("the run gets SIGINT"):
            process.send_signal(signal.SIGINT)
        with then("two seconds later the run still goes on, and its server still runs"):
            time.sleep(2)
            assert process.poll() is None
            assert sockets.running(server)
        with when("the run then gets SIGTERM"):
            process.send_signal(signal.SIGTERM)
            output, _ = process.communicate(timeout=60)
        with then("its server has ended, and its socket file is gone"):
            assert not sockets.running(server), output
            assert sockets.names() == [], output
    finally:
        stop(process)


def test_a_server_that_does_not_end_keeps_its_socket_file_for_a_later_run(sockets, tmp_path):
    with given("a server left by a run that is gone"):
        dead = f"zzt{a_dead_pid()}r"
        sockets.start(dead)
    with and_("a tmux whose kill-server fails, as when a server does not answer"):
        broken = a_tmux_that_cannot_end_a_server(os.path.join(tmp_path, "bin"))
    with when("a new run starts and ends with that tmux"):
        sockets.run_child("quick", tmp_path, tmux_folder=broken)
    with then("the server still runs, and its socket file stays so a later run can find it"):
        assert sockets.running(dead)
        assert sockets.names() == [dead]
    with when("a later run starts and ends with the real tmux"):
        sockets.run_child("quick", tmp_path)
    with then("the server has ended, and its socket file is gone"):
        assert not sockets.running(dead)
        assert sockets.names() == []


def test_each_fresh_server_name_is_new_and_still_counts_as_this_runs():
    with given("tests ask for a fresh name for the same kind of server, more than ten times"):
        names = [fresh_server_name("r") for _ in range(12)]
    with then("no name comes back twice"):
        assert len(set(names)) == len(names), names
    with and_("each name has the suite's shape with this run's pid, so the run still ends those servers"):
        assert {run_pid(name) for name in names} == {os.getpid()}, names

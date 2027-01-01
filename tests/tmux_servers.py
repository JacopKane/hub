"""The names of the suite's private tmux servers, and how the suite ends them.

A test that starts a tmux server names it with server_name, which gives zzt,
then the pid of this pytest run, then a few letters, such as zzt4242r. The
older name zztest4242 has the same parts. conftest.py ends the run's own
servers when the run finishes and when it gets SIGTERM or SIGINT, since a
fixture's teardown does not run then. A run killed with SIGKILL cannot do
that, so a small watcher process ends them as soon as the run is gone. Every
run also starts by ending the servers of runs that are gone, in case the
watcher was killed too. The fake chats watch the run by themselves
(tests/fakes/claude_restart.py and chat_process.py).

Only names of exactly this shape are touched, and only when the pid in the
name is not alive, or is this run's own. The default server and every other
name are left alone.
"""
import itertools
import os
import re
import shutil
import signal
import subprocess
import sys

REAL_TMUX = shutil.which("tmux")
NAME_SHAPE = re.compile(r"zzt(?:est)?([0-9]+)[a-z]*")
FRESH_NAMES_GIVEN = itertools.count()


def server_name(letters):
    """The name for a private tmux server of this run, such as zzt4242r for "r"."""
    assert re.fullmatch("[a-z]+", letters), letters
    return f"zzt{os.getpid()}{letters}"


def fresh_server_name(letters):
    """A server name that no earlier call in this run gave, such as zzt4242rxa, then zzt4242rxb, for "r".

    kill-server returns before the old server is gone. A test that starts its server under the name
    the test before it used can reach the dying server and fail with "server exited unexpectedly".
    The count is written in letters, since a digit would run into the pid in the name.
    """
    count_in_letters = "".join(chr(ord("a") + int(digit)) for digit in str(next(FRESH_NAMES_GIVEN)))
    return server_name(f"{letters}x{count_in_letters}")


def socket_folder():
    """The folder that holds this user's tmux sockets, the way tmux finds it."""
    return os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}")


def run_pid(name):
    """The pid in a server name of the suite's shape, or None for any other name."""
    match = NAME_SHAPE.fullmatch(name)
    return int(match.group(1)) if match else None


def alive(pid):
    """Whether pid may be a running process. A number too large for a pid counts as alive, so it is never ended."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OverflowError, ValueError):
        return True
    return True


def tmux_says(path, command):
    """Whether tmux succeeds at command on the server at path. None when it does not answer in time."""
    try:
        return subprocess.run([REAL_TMUX, "-S", path, command], capture_output=True, timeout=10).returncode == 0
    except subprocess.TimeoutExpired:
        return None


def end_server(path):
    """End the server at path. Its socket file goes only once the server is gone, so a later run can still find it."""
    ended = tmux_says(path, "kill-server")
    if ended is None:
        return
    if not ended and tmux_says(path, "has-session") is not False:
        return
    try:
        os.unlink(path)
    except OSError:
        pass


def end_servers(which):
    """End the suite's servers whose run pid passes which(pid)."""
    folder = socket_folder()
    if REAL_TMUX is None or not os.path.isdir(folder):
        return
    for name in os.listdir(folder):
        pid = run_pid(name)
        if pid is not None and which(pid):
            end_server(os.path.join(folder, name))


def end_stale_servers():
    """End the servers left by runs that are gone."""
    end_servers(lambda pid: not alive(pid))


def end_own_servers():
    """End the servers this run started."""
    own = os.getpid()
    end_servers(lambda pid: pid == own)


def end_own_servers_when_killed():
    """Start the watcher of this run. Its stdin is a pipe only this run holds open, so the pipe closes when the run
    ends in any way. Returns the process, whose stdin must stay referenced until then."""
    return subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), str(os.getpid())], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def end_own_servers_on_signals():
    """On SIGTERM or SIGINT, end this run's servers first, then let the signal do what it did before.

    A signal the run ignores is left as it is, since the run goes on and still needs its servers.
    """
    for number in (signal.SIGTERM, signal.SIGINT):
        before = signal.getsignal(number)
        if before is signal.SIG_IGN:
            continue

        def handler(received, frame, before=before):
            end_own_servers()
            if callable(before):
                return before(received, frame)
            signal.signal(received, before if before is not None else signal.SIG_DFL)
            os.kill(os.getpid(), received)

        signal.signal(number, handler)


if __name__ == "__main__":  # the watcher, with the pid of its run
    sys.stdin.buffer.read()
    end_servers(lambda pid: pid == int(sys.argv[1]))

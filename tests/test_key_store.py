"""Behavior scenarios for the key store: the user stores a key in a terminal, a command gets it, a chat sees its name.

Each scenario runs twice, once with the keychain of macOS and once with a Linux keyring. Both are fakes, the
`security` and `secret-tool` in tests/fakes/os_tools.py. Their items sit beside the test home, so each scenario
can search every file of the home for a key. In the steps, the keychain is the store of either system. Every key
here is made up.
"""
import base64
import codecs
import contextlib
import copy
import hashlib
import importlib.util
import itertools
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import threading
import time
import types
import urllib.parse

import pytest

from conftest import PLUGIN, Home, load_fixture
from steps import and_, given, then, when
from test_setup_guard import SetupRepos

NAME = "WEATHER_API_KEY"
KEY = 'made up "key" $HOME \\ with+odd/signs é'
PART = os.path.join(PLUGIN, "parts", "key_store")
PROMPT = "Nothing shows while you paste: "
OPENS_THE_WINDOW = 'OSASCRIPT = "/usr/bin/osascript"\n'
PICKS_THE_STORE = 'STORE = Keychain() if sys.platform == "darwin" else Keyring()\n'
SYSTEMS = {
    "macOS": types.SimpleNamespace(
        name="macOS", store="Keychain()", tool="security", called="keychain",
        delete="security delete-generic-password -s claude-hub -a ", to_delete="To delete one, run its line:",
        write=["-i"], locked="security unlock-keychain", cancelled="closed without a yes",
        unavailable="security unlock-keychain", not_deleted=f"`security delete-generic-password -s claude-hub -a {NAME}`",
        words_of_the_other="keyring|secret-tool|screen"),
    "Linux": types.SimpleNamespace(
        name="Linux", store="Keyring()", tool="secret-tool", called="keyring",
        delete="secret-tool clear service claude-hub account ",
        to_delete="To delete one, unlock the keyring if it is locked, and run its line:",
        write=["store", f"--label=claude-hub {NAME}", "service", "claude-hub", "account", NAME],
        locked="Unlock it on this computer's own screen", cancelled="its window was closed",
        unavailable="This computer runs no keyring", not_deleted="Unlock it on this computer's own screen",
        words_of_the_other=r"keychain|security|macOS|\bMac\b"),
}


class KeyHome(Home):
    """A test home whose hub uses the store of one system, on whatever system the tests run.

    It notes what the key store's programs say, so each scenario can end with a look at all of it."""

    def __init__(self, root, system):
        super().__init__(root)
        self.system, self.texts = SYSTEMS[system], []

    def install(self, **options):
        super().install(**options)
        self.change_code(PICKS_THE_STORE, f"STORE = {self.system.store}\n")
        fake = os.path.join(self.root, "replay-bin", "osascript")  # so no test opens a window on a real screen
        self.change_code(OPENS_THE_WINDOW, f"OSASCRIPT = {fake!r}\n", "key_window.py")

    def change_code(self, line, changed, file="key_items.py"):
        path = os.path.join(self.plugin, "parts", "key_store", file)
        with open(path) as handle:
            text = handle.read()
        assert text.count(line) == 1
        with open(path, "w") as handle:
            handle.write(text.replace(line, changed))

    def note(self, text):
        self.texts.append(text.replace(self.root, "~"))

    def step(self, *args, **options):
        answer = super().step(*args, **options)
        lines = (answer.stdout + answer.stderr).splitlines(keepends=True)  # other parts may speak of macOS
        self.note("".join(line for line in lines if args[0] == "key" or re.search("keychain|keyring|key-store", line)))
        return answer


@pytest.fixture(params=SYSTEMS)
def home(tmp_path, request):
    home = KeyHome(tmp_path / "home", request.param)
    yield home
    said, other = "\n".join(home.texts), {"macOS": "secret-tool", "Linux": "security"}[home.system.name]
    assert re.findall(f"(?i:{home.system.words_of_the_other})", said) == []
    assert "hub1:" not in said and calls(home, other) == []


# Makes the pseudo-terminal on stdin the program's own, then becomes the program.
ON_ITS_OWN_TERMINAL = ("import fcntl, os, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); "
                       "os.execvp(sys.argv[1], sys.argv[1:])")


class Terminal:
    """A program on a real pseudo-terminal of its own, as in the user's Terminal window.

    A thread reads all the time, as that window does. When nobody reads, macOS waits about half a second
    after a program ends and then drops the last lines it wrote."""

    def __init__(self, home, words, **environment):
        self.ours, theirs = pty.openpty()
        self.home, self.shown, self.closing = home, "", False
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-c", ON_ITS_OWN_TERMINAL, *words], cwd=home.work,
            env={**home.env, **environment}, stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True)
        os.close(theirs)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")  # a letter can arrive in two pieces
        with contextlib.suppress(OSError):  # Linux says EIO when the program closed the terminal
            while not self.closing:
                if select.select([self.ours], [], [], 0.05)[0]:
                    piece = os.read(self.ours, 4096)
                    if not piece:  # macOS gives nothing, again and again, once the program is gone
                        break
                    self.shown += decoder.decode(piece)

    def wait_for(self, text, seconds=20):
        deadline = time.monotonic() + seconds
        while text not in self.shown:
            self.reader.join(0.01)
            assert self.reader.is_alive() or text in self.shown, \
                f"the program ended before {text!r}, after {self.shown!r}"
            assert time.monotonic() < deadline, f"{text!r} did not show in {self.shown!r}"

    def type(self, text):
        data = text if isinstance(text, bytes) else text.encode()
        while data:
            data = data[os.write(self.ours, data[:512]):]

    def close(self):
        """Close the window, whether the program still runs or not."""
        self.closing = True
        self.reader.join()
        os.close(self.ours)

    def end(self, seconds=20):
        """The exit code, after everything the program showed was read. A program that still waits is ended."""
        self.reader.join(seconds)
        waits = self.reader.is_alive()
        if waits:
            self.process.kill()
        self.close()
        self.home.note(self.shown)
        assert not waits, f"the program did not end after {self.shown!r}"
        return self.process.wait(20)


def program(home, name):
    return os.path.join(home.state, name)


def store(home, value, name=NAME, *options):
    terminal = Terminal(home, [program(home, "store-key"), name, *options])
    terminal.wait_for(PROMPT)
    terminal.type(value)
    terminal.type("\r")
    return terminal.end(), terminal.shown


def with_key(home, words, command, **options):
    result = subprocess.run([program(home, "with-key"), *words, "--", *command], cwd=home.work, env=home.env,
                            capture_output=True, text=True, timeout=60, **options)
    home.note("\n".join(re.findall("^with-key: .*", result.stderr, re.MULTILINE)))
    return result


def calls(home, tool=None):
    path = os.path.join(home.env["HUB_FAKE_TOOLS"], "calls.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [entry for entry in map(json.loads, handle) if entry["tool"] == (tool or home.system.tool)]


def writes(home):
    return [call for call in calls(home) if call["args"] == home.system.write]


def items(home):
    path = os.path.join(home.env["HUB_FAKE_KEYCHAIN"], "items.json")
    if not os.path.exists(path):
        return {}
    with open(path) as handle:
        return json.load(handle)


def put(home, value):
    """Store a value as a program other than store-key would, with every byte as it is."""
    home.write_json(os.path.join(home.env["HUB_FAKE_KEYCHAIN"], "items.json"),
                    {f"claude-hub/{NAME}": "hub1:" + base64.b64encode(value.encode()).decode()})


def keychain_is(home, mode):
    os.makedirs(home.env["HUB_FAKE_KEYCHAIN"], exist_ok=True)
    with open(os.path.join(home.env["HUB_FAKE_KEYCHAIN"], "mode"), "w") as handle:
        handle.write(mode)


def traces(value):
    """The forms a key could leave behind, worked out here and not by hub: plain, JSON, URL and base64."""
    data = value.encode()
    found = [data, json.dumps(value)[1:-1].encode(), urllib.parse.quote(value, safe="").encode()]
    for before in range(3):  # the groups of three bytes that hold only bytes of the key
        whole = data[(3 - before) % 3:]
        found.append(base64.b64encode(whole[:len(whole) // 3 * 3]))
    return found


def holds(text, value):
    data = text if isinstance(text, bytes) else text.encode()
    return any(trace in data for trace in traces(value))


def files_with(home, value):
    found = []
    for folder, _names, names in os.walk(home.root):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as handle:
                    if holds(handle.read(), value):
                        found.append(path)
    return found


SCRIPT = '''
import base64, hashlib, json, os, sys, time, urllib.parse
key = os.environ["WEATHER_API_KEY"]
data = os.environb[b"WEATHER_API_KEY"]
with open("hash", "w") as handle:
    handle.write(hashlib.sha256(data).hexdigest())
print("plain", key)
print("alone", base64.b64encode(data).decode())
for before in (b"", b"u", b"me"):
    print("login", base64.b64encode(before + data + b":tail").decode())
print("url", urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key))
print("json", json.dumps({"key": key}), json.dumps(key, ensure_ascii=False))
print("twice", key + key, flush=True)
middle = len(data) // 2
os.write(1, b"cut " + data[:middle])
time.sleep(0.3)
os.write(1, data[middle:] + b" end")
print("error", key, file=sys.stderr)
sys.exit(7)
'''


def test_a_user_stores_a_key_and_a_chat_runs_a_script_with_it_and_sees_only_its_name(home):
    with given("hub is installed, and a script in the project prints its key in every form it can"):
        home.install()
        script = os.path.join(home.work, "weather.py")
        with open(script, "w") as handle:
            handle.write(SCRIPT)

    with when("the user runs store-key in a terminal and pastes a key with quotes, spaces, $ and \\"):
        code, shown = store(home, KEY)
    with then("the terminal shows the name and the length, and never the key"):
        assert code == 0 and f"Stored {NAME} ({len(KEY)} characters). Chats see only its name." in shown
        assert not holds(shown, KEY)
    with and_("the keychain holds exactly that key, under hub's name and the key's name"):
        assert {place: base64.b64decode(value.removeprefix("hub1:")).decode() for place, value in items(home).items()
                } == {f"claude-hub/{NAME}": KEY}
    with and_("hub's own list has the name and a time, and nothing else"):
        listed = home.state_file("key-names.json")
        assert list(listed) == ["keys"] and list(listed["keys"]) == [NAME] and list(listed["keys"][NAME]) == ["stored"]
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", listed["keys"][NAME]["stored"])

    with when("a chat asks for the list"):
        shown = home.step("key", "list").stdout
    with then("it gets the name, the date and the line that uses the key"):
        assert NAME in shown and listed["keys"][NAME]["stored"][:10] in shown
        assert f"~/.local/state/claude-hub/with-key {NAME} -- <command>" in shown

    with when("the chat runs the script with the key"):
        result = with_key(home, [NAME], [sys.executable, script])
    with then("the script got the exact key, and its exit code comes back"):
        with open(os.path.join(home.work, "hash")) as handle:
            assert handle.read() == hashlib.sha256(KEY.encode()).hexdigest()
        assert result.returncode == 7
    with and_("every form of it is hidden in both streams, also when it came in two pieces"):
        mark = f"[{NAME} hidden]"
        lines = result.stdout.split("\n")
        assert lines[:2] == [f"plain {mark}", f"alone {mark}"]
        assert [mark in line for line in lines[2:5]] == [True] * 3
        assert lines[5:] == [f"url {mark} {mark}", f'json {{"key": "{mark}"}} "{mark}"', f"twice {mark}{mark}",
                             f"cut {mark} end"]
        assert result.stderr == f"error {mark}\n"
        assert not holds(result.stdout + result.stderr, KEY)

    with when("another script wants it under its own name, without knowing the stored one"):
        result = with_key(home, [f"API_TOKEN={NAME}"], ["sh", "-c", f'echo "${{{NAME}:-none}}"; echo "$API_TOKEN"'])
    with then("only that variable is set, and the mark names the stored key"):
        assert result.stdout == f"none\n[{NAME} hidden]\n"

    with then("the key is in no file of the home, hub's whole state folder included, and in no command line"):
        assert files_with(home, KEY) == []
        assert calls(home) and not holds(json.dumps(calls(home)), KEY)
        assert [call["args"] for call in calls(home) if call["stdin"]] == [home.system.write]


def test_a_running_command_keeps_its_stdin_its_signals_and_a_streaming_log(home):
    with given("a stored key, and a server that prints a line, reads a line and stops cleanly on SIGTERM"):
        home.install()
        store(home, KEY)
        server = ("import os, signal, sys, time\n"
                  "signal.signal(signal.SIGTERM, lambda *_: (print('stopped', flush=True), os._exit(9)))\n"
                  "print('ready', flush=True)\n"
                  "print('got', sys.stdin.readline().strip(), flush=True)\n"
                  "time.sleep(60)\n")
        process = subprocess.Popen([program(home, "with-key"), NAME, "--", sys.executable, "-c", server],
                                   cwd=home.work, env=home.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   text=True)
    with when("it runs, gets a line, and with-key is told to stop"):
        first = process.stdout.readline()
        process.stdin.write("hello\n")
        process.stdin.flush()
        second = process.stdout.readline()
        process.send_signal(signal.SIGTERM)
        rest = process.stdout.read()
    with then("each line came at once, and the server stopped in its own way with its own exit code"):
        assert (first, second, rest) == ("ready\n", "got hello\n", "stopped\n")
        assert process.wait(20) == 9

    with when("SIGTERM comes to the whole group, and the server ends before with-key gets to its own signal"):
        server = ("import os, signal, time\n"
                  "def stop(*_):\n"
                  "    print('saved', flush=True)\n"
                  "    open('ended', 'w').close()\n"
                  "    os._exit(5)\n"
                  "signal.signal(signal.SIGTERM, stop)\n"
                  "print('ready', flush=True)\n"
                  "time.sleep(60)\n")
        process = subprocess.Popen([program(home, "with-key"), NAME, "--", sys.executable, "-c", server],
                                   cwd=home.work, env=home.env, stdout=subprocess.PIPE, text=True,
                                   start_new_session=True)
        first = process.stdout.readline()
        process.send_signal(signal.SIGSTOP)
        os.killpg(process.pid, signal.SIGTERM)
        wait_for_file(os.path.join(home.work, "ended"))
        time.sleep(0.3)  # until the server is gone
        process.send_signal(signal.SIGCONT)
        rest = process.stdout.read()
    with then("its last line and its own exit code come through"):
        assert (first, rest, process.wait(20)) == ("ready\n", "saved\n", 5)

    with when("the reader goes away, a command is killed, and one does not exist"):
        piped = home.run(["sh", "-c", f"'{program(home, 'with-key')}' {NAME} -- yes | head -n 1"])
        killed = with_key(home, [NAME], ["sh", "-c", "kill -KILL $$"])
        missing = with_key(home, [NAME], ["no-such-command"])
    with then("nothing hangs, and the exit codes are the ones a shell gives"):
        assert piped.stdout == "y\n" and killed.returncode == 128 + signal.SIGKILL
        assert missing.returncode == 127 and "was not found" in missing.stderr

    for closed, printed in ((">&-", ("", "oops\n")), ("2>&-", ("hi\n", "")), ("<&- >&- 2>&-", ("", ""))):
        with when(f"with-key starts with {closed}"):
            result = subprocess.run(
                ["sh", "-c", f'exec "$0" {NAME} -- sh -c "echo oops >&2; echo hi; exit 4" {closed}',
                 program(home, "with-key")], cwd=home.work, env=home.env, capture_output=True, text=True, timeout=20)
        with then("it does not hang, and the other output and the exit code come through"):
            assert (result.stdout, result.stderr) == printed and result.returncode == 4


def wait_for_file(path, seconds=20):
    deadline = time.monotonic() + seconds
    while not os.path.exists(path):
        assert time.monotonic() < deadline, f"{path} did not come"
        time.sleep(0.01)


LEFT_BEHIND = """
import os, sys, time
key, parent = os.environb[b"WEATHER_API_KEY"], int(sys.argv[1])
while os.getppid() == parent:
    time.sleep(0.01)
os.write(1, b"left " + key + b" half " + key[:12])
while sys.argv[2] == "noisy":
    os.write(1, key + b"\\n")
time.sleep(60)
"""


@contextlib.contextmanager
def left_behind(home, kind):
    """with-key, whose command ended and left a program behind that holds its output."""
    process = subprocess.Popen(
        [program(home, "with-key"), NAME, "--", "sh", "-c", '"$0" -c "$1" $$ "$2" &', sys.executable, LEFT_BEHIND,
         kind],
        cwd=home.work, env=home.env, stdout=subprocess.PIPE, start_new_session=True)
    try:
        yield process
    finally:
        # The group can be gone already. macOS says EPERM for one that has only ended programs.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(20)


def test_a_signal_ends_with_key_once_only_a_left_behind_program_holds_the_output(home):
    with given("a stored key"):
        home.install()
        store(home, KEY)
    mark = f"[{NAME} hidden]".encode()
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        with when(f"the command ended, its background program printed half of the key, and {number.name} comes"):
            with left_behind(home, "quiet") as process:
                shown = b""
                while not shown.endswith(b" half "):
                    shown += os.read(process.stdout.fileno(), 4096)
                process.send_signal(number)
                code = process.wait(10)
                shown += process.stdout.read()
        with then("with-key ends, and what it had read is there, with the half of the key hidden too"):
            assert code == 128 + number and shown == b"left " + mark + b" half " + mark

    with when("the background program prints without end, nobody reads it, and SIGTERM comes"):
        with left_behind(home, "noisy") as process:
            select.select([process.stdout], [], [], 20)
            time.sleep(1)  # until the pipe is full
            process.send_signal(signal.SIGTERM)
            code = process.wait(10)
            shown = process.stdout.read()
    with then("with-key ends as well, and no key is in what it wrote"):
        assert code == 128 + signal.SIGTERM and shown.count(mark) > 100 and not holds(shown, KEY)


def test_a_full_output_that_does_not_block_loses_no_line(home):
    with given("a stored key, and an output pipe that does not block, as Node leaves behind"):
        home.install()
        store(home, KEY)
        ours, theirs = os.pipe()
        os.set_blocking(theirs, False)
    with when("a command prints 30,000 lines and the reader starts late"):
        process = subprocess.Popen(
            [program(home, "with-key"), NAME, "--", sys.executable, "-c",
             "import sys\nfor number in range(30000): print('line', number)\nsys.stdout.flush()\nsys.exit(6)"],
            cwd=home.work, env=home.env, stdout=theirs)
        os.close(theirs)
        select.select([ours], [], [], 20)
        time.sleep(1)  # until the pipe is full
        with open(ours, "rb") as reader:
            shown = reader.read()
    with then("every line arrives, and the command ran to its own end"):
        assert shown == b"".join(b"line %d\n" % number for number in range(30000)) and process.wait(20) == 6

    with when("a command fills every pipe and ends, SIGTERM comes, and only then the reader starts"):
        process = subprocess.Popen([program(home, "with-key"), NAME, "--", sys.executable, "-c", FILLS_THE_PIPES],
                                   cwd=home.work, env=home.env, stdout=subprocess.PIPE)
        wait_for_file(os.path.join(home.work, "printed"))
        time.sleep(0.3)  # until the command is gone
        process.send_signal(signal.SIGTERM)
        shown = process.stdout.read()
    with then("what the command had printed arrives, with its own exit code"):
        with open(os.path.join(home.work, "printed")) as handle:
            assert shown == b"".join(b"line %d\n" % number for number in range(int(handle.read())))
        assert process.wait(20) == 3

    with when("the same happens and nobody ever reads"):
        os.unlink(os.path.join(home.work, "printed"))
        with subprocess.Popen([program(home, "with-key"), NAME, "--", sys.executable, "-c", FILLS_THE_PIPES],
                              cwd=home.work, env=home.env, stdout=subprocess.PIPE) as process:
            wait_for_file(os.path.join(home.work, "printed"))
            time.sleep(0.3)  # until the command is gone
            process.send_signal(signal.SIGTERM)
            code = process.wait(20)
    with then("with-key ends, and its exit code says that a signal cut the output off"):
        assert code == 128 + signal.SIGTERM


FILLS_THE_PIPES = """
import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
os.set_blocking(1, False)
number, last = 0, time.monotonic()
while time.monotonic() < last + 1:
    try:
        os.write(1, b"line %d\\n" % number)
        number, last = number + 1, time.monotonic()
    except BlockingIOError:
        time.sleep(0.01)
with open("number", "w") as handle:
    handle.write(str(number))
os.rename("number", "printed")
sys.exit(3)
"""


def test_a_key_with_space_around_it_is_stored_without_it_and_hidden_also_when_a_command_drops_it(home):
    with given("hub is installed"):
        home.install()
    with when("the user pastes a key with space around it"):
        code, shown = store(home, " \t madeup-abcdef-123456 \u00a0")
    with then("the key is stored without that space, and one line says so without the key"):
        assert code == 0 and base64.b64decode(items(home)[f"claude-hub/{NAME}"][5:]) == b"madeup-abcdef-123456"
        assert shown.count("The space around the key was left out.") == 1 and f"Stored {NAME} (20 characters)" in shown
        assert "abcdef" not in shown
    the_key_is_hidden(home, "  madeup  abcdef 123456 ", [
        ["sh", "-c", f"echo ${NAME}"], ["sh", "-xc", f': ${NAME}; : "${NAME}"'],
        [sys.executable, "-c", f"import os; print(os.environ['{NAME}'].strip())"]])

    with when("the keychain holds only space"):
        put(home, "   ")
        result = with_key(home, [NAME], ["touch", "ran"])
    with then("the command does not start"):
        assert result.returncode == 125 and "changed outside hub" in result.stderr
        assert not os.path.exists(os.path.join(home.work, "ran"))


def test_a_key_with_written_escapes_is_hidden_when_echo_turns_them_into_line_breaks(home):
    with given("hub is installed"):
        home.install()
    private_key = r"-----BEGIN MADE-UP-----\nabcdef+/\n-----END MADE-UP-----\n"
    for value in (SERVICE_ACCOUNT, private_key, r"made-up\top12abcdef"):
        the_key_is_hidden(home, value, [["sh", "-c", script] for script in (
            f'echo "${NAME}"', f'copy=$(echo "${NAME}"); echo "$copy"; echo $copy',
            f'echo "${NAME}" | (dd bs=1 count=12 2>/dev/null; sleep 0.3; cat)')])


def test_a_key_is_hidden_in_the_quotes_that_bash_and_sh_print(home):
    with given("hub is installed"):
        home.install()
    commands = [[shell, *words] for shell in ("bash", "sh")
                for words in (["-xc", f': "${NAME}"'], ["-c", "set"], ["-c", "export -p"])]
    commands.append(["bash", "-c", f'printf "%q" "${NAME}"'])
    commands.append(["sh", "-c", f'GIT_TRACE=1 git rev-parse --sq-quote "${NAME}"'])
    the_key_is_hidden(home, "'made'up''$x\"\\abcdef!", commands)
    the_key_is_hidden(home, "made'up\\abcdef é", commands)
    tests = [["bash", "-xc", f'{test}; case "${NAME}" in x) ;; esac; case x in "${NAME}") ;; esac']
             for test in (f'[[ x == "${NAME}" ]]', f'[[ "${NAME}" == x ]]', f'[[ x =~ "${NAME}" ]]')]
    for value in ("madeup-abcdef-123456", "made+up.~'\\abcdef", "\\made+up.~'abcdef\\"):
        the_key_is_hidden(home, value, tests)


SERVICE_ACCOUNT = r'{"id": "made-up", "key": "-----BEGIN MADE-UP-----\nabcdef+/\u003d\n-----END MADE-UP-----\n"}'
SPELLINGS = {  # each one is written by hand, as the program named beside it prints the key
    "xyz8Q~abcdef.ij-kl_mn01": [
        "xyz8Q~abcdef.ij-kl_mn01",  # encodeURIComponent, Python's quote, Node's URL.password, Go
        "xyz8Q%7Eabcdef.ij-kl_mn01", "xyz8Q%7eabcdef.ij-kl_mn01",  # URLSearchParams, browsers, Ruby, Java
        r"xyz8Q\u007eabcdef.ij-kl_mn01", r"xyz8Q\u007Eabcdef.ij-kl_mn01", r"xyz8Q\\u007Eabcdef.ij-kl_mn01",  # JSON
        "eHl6OFF+YWJjZGVmLmlqLWtsX21uMDE=", "eHl6OFF-YWJjZGVmLmlqLWtsX21uMDE=",  # base64, and its URL-safe kind
        "eHl6OFF%2BYWJjZGVmLmlqLWtsX21uMDE%3D"],  # base64 in a URL
    "P@ss*w0rd!abcdef": [
        "P@ss*w0rd!abcdef", "P%40ss*w0rd%21abcdef",  # URLSearchParams
        "P%40ss*w0rd!abcdef", "P%40ss%2Aw0rd%21abcdef", "P%40ss%2aw0rd%21abcdef",  # encodeURIComponent, Python and Go
        r"P\u0040ss\u002Aw0rd\u0021abcdef", r"P@ss\*w0rd\!abcdef",  # JSON, bash's printf %q
        "UEBzcyp3MHJkIWFiY2RlZg=="],
    "QWxh+ZGRp/abcdef==": [
        "QWxh+ZGRp/abcdef==", "QWxh%2BZGRp%2Fabcdef%3D%3D", "QWxh%2bZGRp%2fabcdef%3d%3d",  # URLSearchParams
        "QWxh%2BZGRp/abcdef%3D%3D", "QWxh+ZGRp%2Fabcdef%3D%3D",  # Python's quote, Node's URL.password
        "QWxh+ZGRp%2Fabcdef==",  # Go's url.UserPassword
        r"QWxh+ZGRp/abcdef\u003d\u003d", r"QWxh\u002BZGRp/abcdef==", r"QWxh+ZGRp\/abcdef==",  # Gson, .NET, PHP
        "UVd4aCtaR1JwL2FiY2RlZj09"],
    'a b+abcdef "\u00e9\U0001f600"&<c>': [
        'a b+abcdef "\u00e9\U0001f600"&<c>',
        "a+b%2Babcdef+%22%C3%A9%F0%9F%98%80%22%26%3Cc%3E", "a%20b%2Babcdef%20%22%C3%A9%F0%9F%98%80%22%26%3Cc%3E",
        "a%20b+abcdef%20%22%C3%A9%F0%9F%98%80%22&%3Cc%3E",  # Node's URL.password
        r'a b+abcdef \"\u00e9\ud83d\ude00\"\u0026\u003cc\u003e',  # Go, and Python's json
        r'a b+abcdef \\\"\\u00e9\\ud83d\\ude00\\\"\\u0026\\u003cc\\u003e',  # the same in JSON once more
        r"a b\u002Babcdef \u0022\u00E9\uD83D\uDE00\u0022\u0026\u003Cc\u003E",  # .NET
        r'a b+abcdef "\303\251\360\237\230\200"&<c>'],  # bash -x in a plain locale
    "50%7E&abcdef": [  # %7E is plain text in this key
        "50%7E&abcdef", "50%257E%26abcdef", r"50%7E\u0026abcdef", r"\5\0\%\7\E\&\a\b\c\d\e\f"],
    r"C:\u0041&abcdef": [  # and so is \u0041 in this one
        r"C:\u0041&abcdef", "C%3A%5Cu0041%26abcdef", r"C:\\u0041\u0026abcdef", r"C:\\\\u0041\\u0026abcdef"],
    r"\abcdef+": [r"\abcdef+", r"\\abcdef\u002B", "%5Cabcdef%2B", "%5cabcdef%2b", r"\u005cabcdef+"],
    SERVICE_ACCOUNT: [
        SERVICE_ACCOUNT,
        # The echo of dash and macOS sh, then the same in base64 and from URLSearchParams.
        '{"id": "made-up", "key": "-----BEGIN MADE-UP-----\nabcdef+/\\u003d\n-----END MADE-UP-----\n"}',
        "eyJpZCI6ICJtYWRlLXVwIiwgImtleSI6ICItLS0tLUJFR0lOIE1BREUtVVAtLS0tLQphYmNkZWYrL1x1MDAzZAotLS0tLUVORCBNQURFLVVQ"
        "LS0tLS0KIn0=",
        "%7B%22id%22%3A+%22made-up%22%2C+%22key%22%3A+%22-----BEGIN+MADE-UP-----%0Aabcdef%2B%2F%5Cu003d%0A"
        "-----END+MADE-UP-----%0A%22%7D"],
    r"made-up\top12 \\new\0041\0303\0251\0abcdef": [
        r"made-up\top12 \\new\0041\0303\0251\0abcdef", "made-up\top12 \\new!\u00e9\0abcdef"],  # echo reads \\ first
    r"made-up\nabc\tdef123": [  # a program that turns only \n into a line break, and one that also turns \t
        r"made-up\nabc\tdef123", "made-up\nabc\\tdef123", "made-up\nabc\tdef123"],
    "a line\nabcdef!1'2": [
        "a line\nabcdef!1'2", r"a+line%5Cnabcdef%211%272", r"a+line\nabcdef!1'2",  # JSON in URLSearchParams
        "a line\nabcdef'\\!'1'\\''2"],  # git
    "~first\nabcdef\\": [
        "~first\nabcdef\\", "%7Efirst%0Aabcdef%5C", "%7efirst%0aabcdef%5c", r"~first\nabcdef\\",
        r"\u007efirst\nabcdef\u005c"],
}


def test_a_key_is_hidden_as_web_and_json_writers_spell_it_wherever_the_output_is_cut(home):
    with given("hub is installed"):
        home.install()
        module = load_with_key()
        mark = f"[{NAME} hidden]"
    for value, spellings in SPELLINGS.items():
        put(home, value)
        with when(f"a command prints {value!r} in {len(spellings)} spellings, in the middle of other text"):
            with open(os.path.join(home.work, "spellings"), "w", encoding="utf-8") as handle:
                handle.write("".join(f"100% C:\\dir k={spelling}&x=%41\\u0042\n" for spelling in spellings))
            result = with_key(home, [NAME], ["cat", "spellings"])
        with then("each one is hidden, and every other character is as it was"):
            assert result.stdout == f"100% C:\\dir k={mark}&x=%41\\u0042\n" * len(spellings)

        with then("the same holds wherever the output is cut in two, and no cut shows a part of the key"):
            for spelling in spellings:
                text = f"k={spelling}&x".encode()
                for cut in range(len(text) + 1):
                    mask = module.Mask({NAME: value.encode()})
                    shown = mask.passed(text[:cut])
                    assert shown in (b"k="[:cut], f"k={mark}".encode(), f"k={mark}&".encode(),
                                     f"k={mark}&x".encode()), (text, cut)
                    waiting = copy.copy(mask)
                    assert shown + mask.passed(text[cut:], at_end=True) == f"k={mark}&x".encode(), (text, cut)
                    if 2 < cut <= 2 + len(spelling.encode()):
                        assert shown + waiting.cut_off() == f"k={mark}".encode(), (text, cut)
                mask = module.Mask({NAME: value.encode()})
                pieces = [mask.passed(text[index:index + 1]) for index in range(len(text))]
                assert b"".join(pieces) + mask.passed(b"", at_end=True) == f"k={mark}&x".encode(), text


def the_key_is_hidden(home, value, commands):
    """Each command prints a value that has abcdef in it, and that reached the keychain without store-key."""
    put(home, value)
    for command in commands:
        with when(f"a command prints the key: {' '.join(command)}"):
            result = with_key(home, [NAME], command)
        with then("the mark is there, and no part of the key"):
            printed = result.stdout + result.stderr
            assert f"[{NAME} hidden]" in printed and "abcdef" not in printed.replace("\\", ""), printed


def test_bad_input_stores_nothing_and_says_the_fix_in_one_line(home):
    with given("hub is installed and no key is stored"):
        home.install()
        store_key = program(home, "store-key")

    pastes = {
        "": "The key is empty",
        " " * 12: "The key is empty",
        "short 1": "at least 8 characters",
        "  short 1  ": "at least 8 characters",
        "x" * 2801: "at most 2,800 bytes",
        b"not \xff\xfe text at all": "not plain text",
        "with\ta tab in it": "control character",
    }
    for paste, reason in pastes.items():
        with when(f"the user pastes a key hub can not take, because of {reason}"):
            code, shown = store(home, paste)
        with then("one line says why, and nothing is stored"):
            assert code == 1 and reason in shown and shown.count("store-key: ") == 1 and "Traceback" not in shown
            assert items(home) == {}

    with when("the user corrects a typed key with backspace and Control U, and another one stops with Control C"):
        code, _shown = store(home, "wrong\x15made up kéé\x7f\x7fey 1")
        stopped = Terminal(home, [store_key, "OTHER_KEY"])
        stopped.wait_for(PROMPT)
        stopped.type("half of a key\x03")
    with then("the corrected key is stored, and the stopped one is not"):
        assert code == 0 and base64.b64decode(items(home)[f"claude-hub/{NAME}"][5:]).decode() == "made up key 1"
        assert stopped.end() == 130 and "Nothing was stored" in stopped.shown and "half" not in stopped.shown
        assert list(items(home)) == [f"claude-hub/{NAME}"]

    with when("the user pastes a text with line breaks, whose second line is a shell command, in their own shell"):
        shell = Terminal(home, ["/bin/sh", "-i"], PS1="shell> ")
        shell.wait_for("shell> ")
        shell.type(f"'{store_key}' OTHER_KEY\n")
        shell.wait_for(PROMPT)
        shell.type("first line of it\ntouch reached-the-shell\n" + "more of it\n" * 300)
        shell.wait_for("more than one line")
        shell.type("echo still-$((40 + 2))\n")
        shell.wait_for("still-42")
        shell.type("exit\n")
        shell.end()
    with then("nothing is stored, and no line of the paste reached the shell or the screen"):
        assert not os.path.exists(os.path.join(home.work, "reached-the-shell"))
        assert list(items(home)) == [f"claude-hub/{NAME}"]
        assert "first line" not in shell.shown and "more of it" not in shell.shown

    with when("the user takes a name that the keychain holds, also when hub's own list lost it"):
        os.unlink(os.path.join(home.state, "key-names.json"))
        taken = Terminal(home, [store_key, NAME])
        code = taken.end()
    with then("the old key stays, and the line that puts a new value in its place is there"):
        assert code == 1 and "already stored" in taken.shown
        assert f"run ~/.local/state/claude-hub/store-key {NAME} --replace" in taken.shown
        assert PROMPT not in taken.shown

    typed = "made-up-value-1"
    refusals = [([NAME, typed], {}, "only the name"), ([f"{NAME}={typed}"], {}, "only capital letters"),
                ([typed], {}, "only capital letters"), ([], {}, "Give the key a name"),
                (["OTHER_KEY"], {"AI_AGENT": "claude-code_2-1-319_agent"},
                 {"macOS": "A chat can not store a key without --window, because",
                  "Linux": "A chat can not store a key, because"}[home.system.name])]
    for words, environment, reason in refusals:
        with when(f"store-key runs with a mistake: {reason}"):
            terminal = Terminal(home, [store_key, *words], **environment)
            code = terminal.end()
        with then("it stops before the prompt, with the fix, and never repeats what was typed"):
            assert code == 1 and reason in terminal.shown and "store-key" in terminal.shown
            assert PROMPT not in terminal.shown and typed not in terminal.shown
            assert ("shell's history" in terminal.shown) == any(typed in word for word in words)

    with when("a script pipes a key in, with no terminal"):
        piped = home.run([store_key, "OTHER_KEY"], stdin=typed + "\n", check=False)
    with then("it is refused, and the line for the user's own Terminal is there"):
        assert piped.returncode == 1 and typed not in piped.stderr + piped.stdout
        assert "~/.local/state/claude-hub/store-key OTHER_KEY" in piped.stderr

    with when("hub's step, which needs no permission, is asked to run or store something"):
        answers = [home.step("key", *words, check=False) for words in
                   (["run", NAME, "--", "touch", "ran"], ["store", NAME], [], ["list", "--", "touch", "ran"])]
    with then("it does neither, since it only lists and removes"):
        assert [answer.returncode for answer in answers] == [1] * 4
        assert not os.path.exists(os.path.join(home.work, "ran"))
        assert list(items(home)) == [f"claude-hub/{NAME}"]

    with when("a second terminal stores a name while the first one still waits for its paste"):
        first, second = (Terminal(home, [store_key, "SHARED_KEY"]) for _ in range(2))
        first.wait_for(PROMPT)
        second.wait_for(PROMPT)
        second.type("made-up-second\n")
        stored = second.end()
        first.type("made-up-first\n")
        code = first.end()
    with then("the stored key stays, and the first terminal says so"):
        assert stored == 0 and code == 1 and "holds another value for SHARED_KEY" in first.shown
        assert base64.b64decode(items(home)["claude-hub/SHARED_KEY"][5:]) == b"made-up-second"


def test_a_user_replaces_a_key_and_the_old_one_stays_until_the_keychain_takes_the_new_one(home):
    new = "a new made up key, with more letters"

    def held():
        return base64.b64decode(items(home)[f"claude-hub/{NAME}"][5:]).decode()

    with given("a stored key"):
        home.install()
        store(home, KEY)
        listed = home.state_file("key-names.json")
    for mode, reason in (("locked", "could not check which value"), ("forgetful", "keeps its old one")):
        with when(f"the user replaces it while the keychain is {mode}"):
            keychain_is(home, mode)
            code, shown = store(home, new, NAME, "--replace")
            keychain_is(home, "")
        with then("the old key stays, and one line says so with the way out"):
            assert code == 1 and reason in shown and "--replace" in shown.split("store-key: ")[1]
            assert held() == KEY and "Replaced" not in shown
    with when("the user stops with Control C, presses Enter with nothing pasted, or closes the terminal"):
        stopped = Terminal(home, [program(home, "store-key"), NAME, "--replace"])
        stopped.wait_for("Paste the new " + NAME)
        stopped.type("half of a key\x03")
        stopped.process.wait(20)
        empty = store(home, "", NAME, "--replace")
        closed = Terminal(home, [program(home, "store-key"), NAME, "--replace"])
        closed.wait_for(PROMPT)
        closed.close()
        closed.process.wait(20)
    with then("the old key stays, and the first two say so"):
        assert stopped.end() == 130 and f"Nothing was stored. {NAME} keeps its old value." in stopped.shown
        assert empty[0] == 1 and "The key is empty" in empty[1] and f"{NAME} keeps its old value." in empty[1]
        assert held() == KEY and home.state_file("key-names.json") == listed

    with when("the user replaces a key nobody stored, or a chat tries to replace one"):
        unknown = Terminal(home, [program(home, "store-key"), "OTHER_KEY", "--replace"])
        chat = Terminal(home, [program(home, "store-key"), NAME, "--replace"], AI_AGENT="claude-code_2-1-319_agent")
    with then("each is refused before the prompt, with the line to run"):
        assert unknown.end() == 1 and "nothing to replace" in unknown.shown and PROMPT not in unknown.shown
        assert "~/.local/state/claude-hub/store-key OTHER_KEY" in unknown.shown
        assert chat.end() == 1 and f"store-key {NAME} --replace" in chat.shown and PROMPT not in chat.shown

    with when("the user pastes a new key, and presses Control C while the keychain takes it"):
        keychain_is(home, "slow")
        before = len(writes(home))
        replacing = Terminal(home, [program(home, "store-key"), "--replace", NAME])
        replacing.wait_for(PROMPT)
        replacing.type(new + "\r")
        deadline = time.monotonic() + 20
        while len(writes(home)) == before:
            assert time.monotonic() < deadline, "the write did not start"
            time.sleep(0.01)
        replacing.type("\x03")
        code = replacing.end()
        keychain_is(home, "")
    with then("the write ends, and the terminal says that the old value is gone"):
        assert code == 0 and f"Replaced {NAME} ({len(new)} characters). The old value is gone." in replacing.shown
        assert held() == new and not holds(replacing.shown, new)
    with and_("a command gets the new key, and neither key is in a file of the home or in a command line"):
        result = with_key(home, [NAME], ["sh", "-c", f'printf %s "${NAME}" | wc -c; echo "${NAME}"'])
        assert result.stdout.split() == [str(len(new)), f"[{NAME}", "hidden]"]
        for value in (KEY, new):
            assert files_with(home, value) == [] and not holds(json.dumps(calls(home)), value)
            assert value == new or not holds(json.dumps(items(home)), value)


SEEN = "Chats see only its name and its length."


def in_window(home, does, text="", after=None, covered=False):
    """What the user does in the next window. covered: a full screen app fills the screen while it opens."""
    home.write_json(os.path.join(home.env["HUB_FAKE_KEYCHAIN"], "window.json"),
                    {"does": does, "text": text, "after": after, "covered": covered})


PURPOSE = "the weather script. It's at https://weather.example/keys?a=1&b={2}"


def start_in_chat(home, *words, purpose=PURPOSE):
    """A chat's window call says what the key is for, unless purpose is None."""
    words += ("--for", purpose) if "--window" in words and purpose is not None else ()
    return subprocess.Popen([program(home, "store-key"), *words], cwd=home.work, stdin=subprocess.DEVNULL,
                            env={**home.env, "AI_AGENT": "claude-code_2-1-319_agent"}, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)


def end_in_chat(home, process):
    """(exit code, stdout, stderr) of store-key in a chat's tool call."""
    printed, errors = process.communicate(timeout=60)
    home.note(printed + errors)
    assert "osascript" not in printed + errors and "Traceback" not in errors
    return process.returncode, printed, errors


def chat_stores(home, *words, purpose=PURPOSE):
    return end_in_chat(home, start_in_chat(home, *words, purpose=purpose))


def open_window(home, start):
    """Start store-key with start(), and return it with the id of the osascript whose window is now open."""
    pid_path = os.path.join(home.env["HUB_FAKE_KEYCHAIN"], "window-pid")
    if os.path.exists(pid_path):
        os.unlink(pid_path)
    process = start()
    wait_for_file(pid_path)
    with open(pid_path) as handle:
        return process, int(handle.read())


def is_running(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def held_key(home, name=NAME):
    return base64.b64decode(items(home)[f"claude-hub/{name}"].removeprefix("hub1:")).decode()


@pytest.mark.parametrize("home", ["macOS"], indirect=True)
def test_a_chat_opens_a_window_and_the_key_goes_to_the_keychain_past_the_chat(home):
    with given("hub is installed"):
        home.install()
    keys = {KEY: KEY, 'typed "a", {b:"c"}, \\n \\\\ closed \U0001f600 \u00fc': None, "cancelled": None,
            "made-up-key-1\n": "made-up-key-1", "made-up-key-2\r\n": "made-up-key-2", "\nmade-up-key-3": "made-up-key-3"}
    for number, (pasted, kept) in enumerate(keys.items()):
        name, kept = f"KEY_{number}", kept or pasted
        with when(f"a chat runs store-key --window, and the user pastes {pasted!r} there"):
            in_window(home, "types", pasted)
            answer = chat_stores(home, name, "--window")
        with then("the keychain holds every character, and the chat sees the name and the length"):
            assert held_key(home, name) == kept and name in home.state_file("key-names.json")["keys"]
            space = "The space around the key was left out.\n" if pasted != kept else ""
            assert answer == (0, f"{space}Stored {name} ({len(kept)} characters). {SEEN}\n", "")
        with and_("a command gets that key, and what it prints is hidden"):
            assert with_key(home, [name], ["sh", "-c", f'printf "%s" "${name}"']).stdout == f"[{name} hidden]"
    with and_("the window hides what is pasted, has its time limit, and names the key and the keychain"):
        shown = calls(home, "osascript")
        assert [call["args"] for call in shown] == [[]] * len(keys)
        for part in ("hub asks for the key KEY_0.", f"The chat says: {PURPOSE}", "Nothing is stored, and you can ask",
                     "click Store or press Enter", "keychain", "with hidden answer", "giving up after 100",
                     'buttons {"Cancel", "Store"}', 'cancel button "Cancel"', "only the name and the length"):
            assert part in shown[0]["stdin"]
        assert "old value" not in shown[0]["stdin"]

    new = "a new 'made up' key, with more letters"
    with when("the chat opens the window to replace a key"):
        in_window(home, "types", new)
        answer = chat_stores(home, "KEY_0", "--replace", "--window")
        script = calls(home, "osascript")[-1]["stdin"]
    with then("the new key is in its place, and the window had said that the old value will be gone"):
        assert answer[:2] == (0, f"Replaced KEY_0 ({len(new)} characters). The old value is gone. "
                                 f"{SEEN}\n")
        assert held_key(home, "KEY_0") == new and "new value for KEY_0" in script and "old value will be gone" in script
        assert f"The chat says: {PURPOSE}" in script and "Click Cancel. The old value stays" in script
    with and_("Enter stores a new key, and it never replaces one, because it may be typed for another window"):
        assert 'buttons {"Cancel", "Replace"} cancel button' in script and "Enter does nothing here" in script
        assert "default button" not in script
        assert all(call["stdin"].count('default button "Store"') == 1 for call in shown)
    with and_("no key is in a file of the home, a command line or a script"):
        for key in {*keys, new} - {"cancelled"}:  # hub's own code has that word
            assert files_with(home, key.strip()) == []
            assert not holds(json.dumps([*calls(home), *calls(home, "osascript")]), key.strip())


@pytest.mark.parametrize("home", ["macOS"], indirect=True)
def test_the_window_comes_in_front_of_a_full_screen_app_so_the_user_can_paste_the_key(home):
    with given("hub is installed, and the user works in Star Pilot in full screen"):
        home.install()
    for words, done in (([NAME], f"Stored {NAME}"), ([NAME, "--replace"], f"Replaced {NAME}")):
        pasted = f"a made up key for {' '.join(words)}"
        with when(f"a chat runs store-key {' '.join(words)} --window, and the user pastes the key there"):
            in_window(home, "types", pasted, covered=True)
            code, printed, error = chat_stores(home, *words, "--window")
        with then("the window opened in view over the full screen app, and the keychain holds the key"):
            assert (code, error) == (0, "") and printed.startswith(f"{done} ({len(pasted)} characters).")
            assert held_key(home) == pasted
    with and_("the window comes forward before it asks, in each script"):
        for call in calls(home, "osascript"):
            script = call["stdin"]
            assert "activate\n" in script and script.index("activate\n") < script.index("display dialog")


@pytest.mark.parametrize("home", ["macOS"], indirect=True)
def test_a_window_that_gives_no_key_stores_nothing_and_says_why_in_one_line(home):
    with given("a stored key, and a hub that gives up one second after a window that hangs"):
        home.install()
        store(home, KEY)
        home.change_code("GRACE_SECONDS = 5", "GRACE_SECONDS = 1 - WINDOW_SECONDS", "key_window.py")
        listed = home.state_file("key-names.json")
    ask_first = ", so nothing was stored. A chat asks the user before it opens the window again."
    limit, no_window = f"closed by itself after 100 seconds{ask_first}", "The window did not open or gave no whole answer"
    outcomes = [("cancels", "half a key", 130, f"The window was cancelled{ask_first}"), ("closes", "half a key", 1, limit),
                ("hangs", "half a key", 1, limit), ("refuses", "half a key", 1, no_window),
                ("dies", "half a key", 1, no_window), ("breaks", "the first half of a key", 1, no_window),
                ("fails", "a whole made up key", 1, no_window), ("types", "", 1, "The key is empty"),
                ("types", " \n ", 1, "The key is empty"), ("types", "short 1", 1, "at least 8 characters"),
                ("types", "x" * 2801, 1, "at most 2,800 bytes"), ("types", "with\ta tab in it", 1, "control character")]
    outcomes += [("types", f"the first line{line_break}the second line", 1, "more than one line")
                 for line_break in ("\n", "\r", "\r\n", "\u2028")]
    for words, old_stays in (["OTHER_KEY"], ""), ([NAME, "--replace"], f" {NAME} keeps its old value."):
        line = f"~/.local/state/claude-hub/store-key {' '.join(words)}"
        for does, text, expected, reason in outcomes:
            with when(f"the window {does} with {text[:30]!r}, for {words}"):
                in_window(home, does, text)
                code, printed, error = chat_stores(home, *words, "--window")
            with then("nothing changes, and one line says why, without the text"):
                assert (code, printed) == (expected, "") and reason in error and error.count("\n") == 1
                end = f" Run this in your own Terminal: {line}" if reason == no_window else ""
                assert error.endswith(f"{old_stays}{end}\n") and ("keeps its old value" in error) == bool(old_stays)
                assert not text.strip() or text.strip() not in error
                assert items(home).keys() == {f"claude-hub/{NAME}"} and held_key(home) == KEY
                assert home.state_file("key-names.json") == listed

    before = calls(home, "osascript")
    for_it = " --for 'what the key is for, and where the user gets it'\n"
    refusals = [([NAME, "--window"], f"store-key {NAME} --replace --window{for_it}"),
                (["OTHER_KEY", "--replace", "--window"], f"store-key OTHER_KEY --window{for_it}"),
                (["OTHER_KEY", "made-up-value-1", "--window"], "only the name"),
                (['X" & (do shell script "id") & "', "--window"], "only capital letters"),
                (["--window"], "Give the key a name"), (["OTHER_KEY"], "A chat can not store a key without --window")]
    for words, reason in refusals:
        with when(f"a chat runs store-key with {words}"):
            code, printed, error = chat_stores(home, *words)
        with then("it is refused, and no window opens"):
            assert (code, printed) == (1, "") and reason in error and "made-up-value-1" not in error
            assert calls(home, "osascript") == before and len(items(home)) == 1
    example = "what the key is for, and where the user gets it"
    bad_purposes = [None, example, "", "  ", "two  spaces", " a space first", "two\nlines", 'a " quote', "a \\ backslash", "\u00fc",
                    "x" * 201, "--replace", "- a dash", '" & (do shell script "id") & "']
    for purpose in bad_purposes:
        for words, spelled in ((["OTHER_KEY"], "OTHER_KEY"), ([NAME, "--replace"], f"{NAME} --replace")):
            with when(f"a chat opens the window for {words} and says {purpose!r} about the key"):
                code, printed, error = chat_stores(home, *words, "--window", purpose=purpose)
            with then("it is refused with the form hub takes, the text is not repeated, and no window opens"):
                reason = f"store-key {spelled} --window --for '{example}'\n"
                missing = purpose in (None, example)
                assert missing or len(purpose.strip()) < 6 or purpose not in error
                reason = reason if missing else "at most 200 plain characters"
                assert (code, printed) == (1, "") and reason in error and error.count("\n") == 1
                assert calls(home, "osascript") == before
    for words in (["--for", "the", "made-up-value-1"], ["--for=made-up-value-1"], ["--for", "one", "--for", "two"]):
        with when(f"a chat gives {words}, which is not one line in quotes"):
            code, printed, error = chat_stores(home, "OTHER_KEY", "--window", *words, purpose=None)
        with then("hub says how --for works, and no window opens"):
            assert (code, printed) == (1, "") and "--for goes with --window and takes one line in quotes" in error
            assert "made-up-value-1" not in error and calls(home, "osascript") == before
    with when("a chat says what the key is for and forgets --window"):
        code, _printed, error = chat_stores(home, "OTHER_KEY", "--for", PURPOSE)
    with then("hub says that the two go together"):
        assert code == 1 and "--for goes with --window" in error and calls(home, "osascript") == before
    with when("the Mac has no osascript"):
        os.unlink(os.path.join(home.root, "replay-bin", "osascript"))
        code, _printed, error = chat_stores(home, "OTHER_KEY", "--window")
    with then("hub gives the line for the Terminal"):
        assert code == 1 and no_window in error and "Terminal: ~/.local/state/claude-hub/store-key OTHER_KEY\n" in error


@pytest.mark.parametrize("home", ["macOS"], indirect=True)
def test_no_window_stays_behind_when_store_key_is_stopped_and_two_at_once_overwrite_nothing(home):
    with given("hub is installed"):
        home.install()
        go = os.path.join(home.root, "go")
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        with when(f"{number.name} reaches store-key alone while its window is open"):
            in_window(home, "hangs")
            process, window = open_window(home, lambda: start_in_chat(home, NAME, "--window"))
            assert is_running(window)
            process.send_signal(number)
            answer = end_in_chat(home, process)
        with then("the window is gone, and nothing was stored"):
            assert answer == (130, "", "store-key: Stopped. Nothing was stored.\n")
            assert not is_running(window) and items(home) == {}
    with when("the user opens the window from a terminal and presses Control C there"):
        terminal, window = open_window(home, lambda: Terminal(home, [program(home, "store-key"), NAME, "--window"]))
        terminal.type("\x03")
        code = terminal.end()
    with then("the window is gone as well"):
        assert code == 130 and "Nothing was stored." in terminal.shown and not is_running(window)

    with when("a chat's window is open, and another chat and a terminal store the same names first"):
        in_window(home, "types", "made-up-first", after=go)
        first, _window = open_window(home, lambda: start_in_chat(home, NAME, "--window"))
        other, _window = open_window(home, lambda: start_in_chat(home, "OTHER_KEY", "--window"))
        in_window(home, "types", "made-up-second")
        assert chat_stores(home, NAME, "--window")[0] == 0
        assert store(home, "made-up-second", "OTHER_KEY")[0] == 0
        open(go, "w").close()
        answers = [end_in_chat(home, process) for process in (first, other)]
    with then("the keys that came first stay, and the late windows say so"):
        for name, (code, printed, error) in zip((NAME, "OTHER_KEY"), answers):
            assert (code, printed) == (1, "") and f"holds another value for {name}" in error
            assert held_key(home, name) == "made-up-second" and "made-up" not in error


@pytest.mark.parametrize("home", ["Linux"], indirect=True)
def test_a_linux_computer_gets_the_terminal_line_in_place_of_a_window(home):
    with given("a stored key"):
        home.install()
        store(home, KEY)
    for words in (["OTHER_KEY"], [NAME, "--replace"]):
        with when(f"a chat and a user run store-key {words} with --window"):
            terminal = Terminal(home, [program(home, "store-key"), *words, "--window"])
            answers = [chat_stores(home, *words, "--window"), (terminal.end(), "", terminal.shown)]
        with then("one line gives the command for the Terminal, and nothing opens or changes"):
            for code, printed, error in answers:
                assert (code, printed) == (1, "") and error.count("\n") == 1 and PROMPT not in error
                assert f"Terminal: ~/.local/state/claude-hub/store-key {' '.join(words)}" in error
            assert calls(home, "osascript") == [] and held_key(home) == KEY and len(items(home)) == 1


def test_a_command_never_starts_when_its_key_can_not_be_read(home):
    with given("a stored key, and a hub that waits 1 second for the keychain, not 30"):
        home.install()
        store(home, KEY)
        home.change_code("ANSWER_SECONDS = 30\n", "ANSWER_SECONDS = 1\n")
        ran = os.path.join(home.work, "ran")

    def refused(words, reason):
        result = with_key(home, words, ["touch", "ran"])
        assert result.returncode == 125 and reason in result.stderr and result.stdout == ""
        assert result.stderr.count("\n") == 1 and not holds(result.stderr, KEY)
        assert not os.path.exists(ran)

    for mode, reason in (("locked", home.system.locked), ("cancelled", home.system.cancelled),
                         ("silent", "no answer in 1 seconds")):
        with when(f"the keychain is {mode}"):
            keychain_is(home, mode)
        with then("with-key says so and the command does not start"):
            refused([NAME], reason)
        with and_("store-key does not claim that it stored a key"):
            code, shown = store(home, "another made up key", "OTHER_KEY")
            assert code == 1 and "could not check" in shown
            assert reason in shown or mode != "locked" and home.system.name == "macOS"  # there the write just fails
            assert "is not in the" not in shown and "store-key OTHER_KEY If" not in shown
            assert "Stored OTHER_KEY" not in shown and "OTHER_KEY" not in home.state_file("key-names.json")["keys"]
        with and_("it still sees that the first key is there, so it does not ask for a new one to put over it"):
            again = Terminal(home, [program(home, "store-key"), NAME])
            assert again.end() == 1 and "already stored" in again.shown and PROMPT not in again.shown
        keychain_is(home, "")

    with when("the keychain says yes to a new key and keeps nothing"):
        keychain_is(home, "forgetful")
        code, shown = store(home, "another made up key", "OTHER_KEY")
        keychain_is(home, "")
    with then("hub reads it back, finds nothing and says so"):
        assert code == 1 and "could not check" in shown and "Stored OTHER_KEY" not in shown

    with when("one of two keys is missing, a word is no name, and a -- is forgotten"):
        refused([NAME, "OTHER_KEY"], "~/.local/state/claude-hub/store-key OTHER_KEY")
        refused(["made-up-value-1"], "not the name of a key")
        forgotten = home.run([program(home, "with-key"), NAME, "touch", "ran"], check=False)
    with then("nothing ran, and the word is not repeated"):
        assert forgotten.returncode == 125 and "no --" in forgotten.stderr and not os.path.exists(ran)
        assert "made-up-value-1" not in with_key(home, ["made-up-value-1"], ["true"]).stderr

    for changed in ("typed by hand", "hub1:not base64!", "hub1:"):
        with when("someone edits the item by hand"):
            home.write_json(os.path.join(home.env["HUB_FAKE_KEYCHAIN"], "items.json"), {f"claude-hub/{NAME}": changed})
        with then("hub says how to delete it, and does not show what it holds"):
            refused([NAME], home.system.delete + NAME)

    with when(f"the computer has no {home.system.tool} command"):
        alone = os.path.join(home.root, "python-only")
        os.makedirs(alone)
        os.symlink(sys.executable, os.path.join(alone, "python3"))
        home.env["PATH"] = alone
    with then("with-key and store-key say so, and nothing runs"):
        result = subprocess.run([program(home, "with-key"), NAME, "--", "/usr/bin/touch", "ran"], cwd=home.work,
                                env=home.env, capture_output=True, text=True, timeout=60)
        assert result.returncode == 125 and f"no `{home.system.tool}` command" in result.stderr and not os.path.exists(ran)
        terminal = Terminal(home, [program(home, "store-key"), NAME])
        assert terminal.end() == 1 and f"no `{home.system.tool}` command" in terminal.shown


def test_a_damaged_list_of_key_names_is_kept_aside_and_the_next_store_or_removal_writes_a_good_one(home):
    path = os.path.join(home.state, "key-names.json")
    with given("two stored keys"):
        home.install()
        for name in (NAME, "MAPS_API_KEY"):
            assert store(home, KEY, name)[0] == 0
    good = home.state_file("key-names.json")["keys"]

    def damage(text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def copies():
        return sorted(name for name in os.listdir(home.state) if name.startswith("key-names.json.broken-"))

    one_bad_entry = json.dumps({"keys": {**good, "X": {}}})
    for number, text in enumerate(("", "{", '{"keys": []}', one_bad_entry)):
        with when(f"the list holds {text[:12]!r}, and a chat asks for it"):
            damage(text)
            before, shown = copies(), home.step("key", "list", check=False)
        with then("the good names are there, or the answer says how the list comes back"):
            if text == one_bad_entry:
                assert NAME in shown.stdout and "MAPS_API_KEY" in shown.stdout
            else:
                assert shown.returncode == 1 and "The next key you store" in shown.stderr
        with when("the user stores one more key"):
            new = f"OTHER_KEY_{number}"
            code, printed = store(home, KEY, new)
        with then("it is stored and listed, the old list is kept, and one line says what that means for the others"):
            assert code == 0 and f"Stored {new}" in printed and "was damaged" in printed
            listed = home.state_file("key-names.json")["keys"]
            assert set(listed) == ({new, *good} if text == one_bad_entry else {new})
            kept = [name for name in copies() if name not in before]
            assert len(kept) == 1 and all(name in printed for name in kept)
            for name in kept:
                with open(os.path.join(home.state, name), encoding="utf-8") as handle:
                    assert handle.read() == text
            assert with_key(home, [NAME], ["true"]).returncode == 0
    with when("the list is damaged, and the user removes a key in their own Terminal"):
        damage("{")
        terminal = Terminal(home, [sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "key", "remove", NAME])
    with then("the key goes, the answer says the list was damaged, and the list works again"):
        assert terminal.end() == 0 and f"Removed {NAME}" in terminal.shown and "was damaged" in terminal.shown
        assert home.state_file("key-names.json") == {"keys": {}} and f"claude-hub/{NAME}" not in items(home)
    with when("hub may not read the list, and the user stores a key"):
        damage("{")
        os.chmod(path, 0o000)
        before = copies()
        code, printed = store(home, KEY, "LAST_KEY")
        os.chmod(path, 0o600)
    with then("hub leaves the file alone and says that the name is not on it"):
        assert code == 1 and "could not add its name" in printed and copies() == before


@pytest.mark.parametrize("home", ["Linux"], indirect=True)
def test_a_linux_computer_without_a_keyring_stores_nothing_and_hub_says_what_is_missing(home):
    def one_line(text):
        assert text.count("\n") == 1 and "Nothing was stored or read. hub never writes a key to a plain file." in text
        return text

    with given("a stored key"):
        home.install()
        store(home, KEY)
        listed = home.state_file("key-names.json")
    for mode, reason in (("unavailable", "This computer runs no keyring, such as GNOME Keyring or KWallet"),
                         ("no-bus", "there is no D-Bus session, as on a server or in a container")):
        with when(f"the keyring is {mode}, and the user stores a key, a command wants one and a chat asks for the list"):
            keychain_is(home, mode)
            terminals = [Terminal(home, [program(home, "store-key"), *words])
                         for words in (["OTHER_KEY"], [NAME, "--replace"])]
            codes = [terminal.end() for terminal in terminals]
            result = with_key(home, [NAME], ["touch", "ran"])
            key_list, checked = home.step("key", "list").stdout, home.step("doctor", check=False).stdout
        with then("each says what is missing, store-key before it asks for the key, and the command does not start"):
            assert codes == [1, 1] and result.returncode == 125 and not os.path.exists(os.path.join(home.work, "ran"))
            for text in (*(terminal.shown for terminal in terminals), result.stderr):
                assert reason in one_line(text) and PROMPT not in text
            assert reason in checked and "could not check that the keyring still holds them. " in key_list
            assert f"{NAME}  stored " in key_list and "any more" not in key_list
    with then("nothing changed, and no file of the home holds the key"):
        assert list(items(home)) == [f"claude-hub/{NAME}"] and home.state_file("key-names.json") == listed
        assert files_with(home, KEY) == []
    with when("the keyring is back"):
        keychain_is(home, "")
    with then("the key works again"):
        assert with_key(home, [NAME], ["sh", "-c", f'printf %s "${NAME}" | wc -c']).stdout.split() == [
            str(len(KEY.encode()))]


def test_a_user_who_stores_no_key_pays_nothing(home):
    with when("hub is installed, a chat starts and runs a command, and the user checks the setup"):
        home.install()
        home.send("claude_code", "SessionStart", dict(load_fixture("claude_code", "SessionStart.json"),
                                                              cwd=home.work))
        assert home.hook("claude_code", "PreToolUse", "ls").ran
        home.step("doctor")
        listed = home.step("key", "list").stdout
    with then("nothing asked the keychain, and the list says how to store a first key"):
        assert calls(home) == []
        assert "No key is stored" in listed and "~/.local/state/claude-hub/store-key" in listed
        assert not os.path.exists(os.path.join(home.state, "key-names.json"))

    with when("with-key starts"):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import with_key; "
                "print([name for name in sys.modules if name.split('.')[0] == 'hub'])")
        loaded = home.run([sys.executable, "-c", code, PART]).stdout
    with then("it has loaded none of hub's other code"):
        assert loaded == "[]\n"


@pytest.mark.parametrize("part_is_on", [True, False])
def test_the_programs_follow_the_switch_and_the_keys_stay_the_users(home, part_is_on):
    with given("two stored keys"):
        home.install()
        store(home, KEY)
        store(home, "another made up key", "OTHER_KEY")
        programs = [program(home, "store-key"), program(home, "with-key")]
        assert os.path.isfile(os.path.join(skill_folder(home), "SKILL.md"))
        assert [os.path.realpath(path).startswith(os.path.realpath(home.plugin)) for path in programs] == [True, True]

    with when("someone deletes a program's link, and hub applies its settings again"):
        os.unlink(programs[1])
        home.step("apply")
    with then("the link is back, and the part stays on"):
        assert with_key(home, [NAME], ["sh", "-c", f"echo ${NAME}"]).stdout == f"[{NAME} hidden]\n"

    with when("the user turns the key store off"):
        home.step("off", "key_store")
    with then("both programs, the skill and the list are gone, and the keys stay"):
        assert not any(os.path.lexists(path) for path in (*programs, skill_folder(home)))
        assert "key_store is off" in home.step("key", "list", check=False).stderr
        assert len(items(home)) == 2

    if part_is_on:
        with when("the user says undo that"):
            home.step("undo")
        with then("the same key works again, with nothing stored a second time"):
            assert with_key(home, [NAME], ["true"]).returncode == 0
            assert all(map(os.path.lexists, programs))
        with and_("a chat has the skill again"):
            assert os.path.isfile(os.path.join(skill_folder(home), "SKILL.md"))

    with when("the user uninstalls hub"):
        printed = home.step("uninstall").stdout
    with then("the programs go, the keys stay, and each key has its line that deletes it without hub"):
        assert not any(os.path.lexists(path) for path in (*programs, skill_folder(home))) and len(items(home)) == 2
        assert f"Your keys stay in the {home.system.called}, because they are yours. {home.system.to_delete}\n" in printed
        assert f"  {home.system.delete}{NAME}\n" in printed and f"  {home.system.delete}OTHER_KEY\n" in printed
        assert sorted(home.state_file("key-names.json")["keys"]) == ["OTHER_KEY", NAME]
        assert files_with(home, KEY) == [] and not holds(printed, KEY)
    with and_("those lines work"):
        home.run((home.system.delete + NAME).split())
        assert list(items(home)) == ["claude-hub/OTHER_KEY"]


def skill_folder(home):
    return os.path.join(home.root, ".claude", "skills", "hub-key_store")


CURL = """#!/bin/sh
printf '%s\\n' "$@" > curl-words
cat | tee curl-input
"""
WEATHER = """#!/bin/sh
echo "$1 ${WEATHER_API_KEY:-none} ${API_TOKEN:-none}"
"""


def test_every_command_in_the_skill_works_as_the_skill_says(home):
    with given("hub is installed, the project has weather.sh, and curl shows what it is given"):
        home.install()
        for path, text in ((os.path.join(home.work, "weather.sh"), WEATHER),
                           (os.path.join(home.root, "tools", "curl"), CURL)):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as handle:
                handle.write(text)
            os.chmod(path, 0o755)
        home.env["PATH"] = os.path.join(home.root, "tools") + os.pathsep + home.env["PATH"]

    with when("a chat reads the skill that came with the part"):
        with open(os.path.join(skill_folder(home), "SKILL.md"), encoding="utf-8") as handle:
            text = handle.read()
        key_list, store_line, window_line, run, run_renamed, run_curl, remove_line = re.findall(r"```sh\n(.*)\n```", text)
        mark = f"[{NAME} hidden]"

    def chat(command):
        return home.run(["bash", "-c", command], check=False)

    with then("its list shows no key, and the command stops with the same store line as the skill"):
        assert "No key is stored" in chat(key_list).stdout and store_line in chat(key_list).stdout
        missing = chat(run)
        assert missing.returncode == 125 and missing.stderr.endswith(f"in your own Terminal with {store_line}\n")
    with when("the user runs the store line in their own Terminal and pastes the key"):
        terminal = Terminal(home, ["bash", "-c", store_line])
        terminal.wait_for(PROMPT)
        terminal.type(KEY + "\r")
        assert terminal.end() == 0
    with then("the list has the name, and a second run prints the line from the skill that replaces the key"):
        assert chat(key_list).stdout.startswith(f"{NAME}  stored ")
        again = Terminal(home, ["bash", "-c", store_line])
        assert again.end() == 1 and f"{store_line} --replace" in again.shown and f"`{store_line} --replace`" in text
    with and_("the line for the window is the same one with --window and --for, and it knows the key is there or has no "
              "window"):
        assert window_line.startswith(f"{store_line} --window --for '") and "with `--replace` added" in text
        assert "at least 180 seconds (180000 ms)" in text and "ask before you open it again" in text
        assert {"macOS": "already stored", "Linux": "no window"}[home.system.name] in chat(window_line).stderr
    with and_("the script gets the key under its own name, or under the other one"):
        assert chat(run).stdout == f"today {mark} none\n" and chat(run_renamed).stdout == f"today none {mark}\n"
    with and_("curl gets it through the pipe as one header, and not in its words"):
        assert chat(run_curl).stdout == f"Authorization: Bearer {mark}\n"
        with open(os.path.join(home.work, "curl-input")) as handle:
            assert handle.read() == f"Authorization: Bearer {KEY}\n"
        with open(os.path.join(home.work, "curl-words")) as handle:
            assert handle.read().split() == ["-sS", "-H", "@-", "https://api.example.com/today"]
    with and_("the variable is empty when the chat's own shell fills it in, as the skill warns"):
        bare = f'"${NAME}"'
        assert f"Never write a bare `{bare}` after the `--`" in text
        assert chat(run.replace("today", bare)).stdout == f" {mark} none\n"
    with and_("the one rule it proposes is the whole command, and the open rule is there only as a warning"):
        assert re.findall(r"`Bash\((.*?)\)`", text) == [run]
        assert re.findall(r"(\w+ \w+) `[^`]*with-key \*", text) == ["Never propose"]
    with and_("the removal it shows is one that hub knows, and hub refuses it here, where no user asked"):
        assert set(re.findall(r"(?:`|hub_switch\.py )key (\w+)", text)) == {"list", "remove"}
        assert set(re.findall(r"--\w+", text)) == {"--replace", "--window", "--for", "--words"}
        refused = chat(remove_line)
        assert f"key remove {NAME} --words " in remove_line and f'"Remove {NAME}"' in text
        assert refused.returncode == 1 and "Only the chat that speaks for the user" in refused.stderr
        assert list(items(home)) == [f"claude-hub/{NAME}"]


def load_with_key():
    sys.path.insert(0, PART)
    try:
        spec = importlib.util.spec_from_file_location("with_key_under_test", os.path.join(PART, "with_key.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(PART)


def test_the_mask_finds_a_key_at_every_cut_and_holds_back_only_the_start_of_one():
    with given("a mask for two keys that share a text, where one ends with its own first letter"):
        module = load_with_key()
        values = {"FIRST_KEY": b"abc-made/up+a", "SECOND_KEY": b"up+another one"}
        first, second = values.values()
        texts = {b"x " + first + b" y": b"x [FIRST_KEY hidden] y", b"x " + first[:-1] + b" y": None,
                 second + b"\n": b"[SECOND_KEY hidden]\n", b"abc-made/up+another one": b"[FIRST_KEY hidden]"}
        for before in range(3):
            whole = b"t " + base64.b64encode(b"u" * before + first + b"tail") + b" y"
            texts[whole] = module.Mask(values).passed(whole, at_end=True)
            assert b"[FIRST_KEY hidden]" in texts[whole]
            assert not any(trace in texts[whole] for trace in traces(first.decode()))
    with then("each text comes out the same, wherever it is cut in two"):
        for text, expected in texts.items():
            for cut in range(len(text) + 1):
                mask = module.Mask(values)
                assert mask.passed(text[:cut]) + mask.passed(text[cut:]) + mask.passed(b"", at_end=True) \
                    == (text if expected is None else expected), (text, cut)
    with and_("a normal log line is shown at once, and only a tail that could become a key waits"):
        mask = module.Mask(values)
        assert mask.passed(b"200 OK in 3 ms\n") == b"200 OK in 3 ms\n"
        assert mask.passed(b"key abc-ma") == b"key "
        assert mask.passed(b"tter\n") == b"abc-matter\n"
    with and_("when nothing more is read, a tail that waits is hidden, because its rest may follow"):
        for cut in range(1, len(first) + 1):
            mask, escaped_mask = module.Mask(values), module.Mask(values)
            assert mask.passed(b"x " + first[:cut]) + mask.cut_off() == b"x [FIRST_KEY hidden]", cut
            escaped = b"".join(b"\\" + first[index:index + 1] for index in range(cut))
            assert escaped_mask.passed(b"x " + escaped) + escaped_mask.cut_off() == b"x [FIRST_KEY hidden]", cut
        assert module.Mask(values).cut_off() == b""
    with and_("a key is hidden with a backslash before any of its characters, also when it comes byte by byte"):
        for key in (b"abc-made/up+a", b"\\a+b.c~d'e\\\\f\\"):
            for every, number in itertools.product(range(1, 5), range(1, 4)):
                escaped = b"".join(b"\\" * (number if index % every == 0 else 0) + bytes([character])
                                   for index, character in enumerate(key))
                half = escaped[:len(escaped) // 2]
                text = b"x " + escaped + b" y " + half + b"z\\n \\"
                shown = b"x [K hidden] y " + half + b"z\\n \\"
                mask = module.Mask({"K": key})
                pieces = [mask.passed(text[index:index + 1]) for index in range(len(text))]
                assert b"".join(pieces) + mask.passed(b"", at_end=True) == shown, text
                assert module.Mask({"K": key}).passed(text, at_end=True) == shown, text
    with and_("a backslash after the key stays, because it belongs to the text around it"):
        text = b'{\\"key\\": \\"abc-made/up+a\\"}'
        assert module.Mask({"K": b"abc-made/up+a"}).passed(text) == b'{\\"key\\": \\"[K hidden]\\"}'
    with and_("a text of only backslashes does not wait without end"):
        mask = module.Mask({"K": b"abc-made/up+a"})
        assert len(b"".join(mask.passed(b"\\" * 65536) for _ in range(20))) > 18 * 65536
    with and_("a key is hidden as zsh on a Mac and kubectl print it, and as bash prints it in a plain locale"):
        mask = module.Mask({"FIRST_KEY": b"'two''quotes'", "SECOND_KEY": b"#a $b,!c",
                            "THIRD_KEY": "a'b \\c é!".encode(), "FOURTH_KEY": b"made&up<one>"})
        for printed, shown in ((rb"true \''two'\'\''quotes'\'", b"two"), (rb"\#a\ \$b,!c", b"b,!c"),
                               (rb"K=$'a\'b \\c \303\251!'", b"303"),
                               (rb'"k": "made\u0026up\u003cone\u003e"', b"made")):
            assert shown not in mask.passed(printed, at_end=True)


def test_the_mask_leaves_the_escapes_of_other_text_as_they_are_and_does_not_wait_for_them():
    module = load_with_key()
    with given("a key that starts with a letter, and one that starts with ~"):
        letter, tilde = ({"K": value} for value in (b"xyz8Q~abcdef", b"~xyz8Qabcdef"))
    with then("a progress log shows at once, also when it ends in % or in a half escape"):
        for tail in (b"\rloading 50%", b"\rloading 100%", b" %7", rb" \u", rb" \u00", rb" \ud83d"):
            mask = module.Mask(letter)
            assert mask.passed(tail) == tail and mask.passed(b" next\n") == b" next\n"
    with and_("only a half escape that could start a key waits, and it comes out when it does not"):
        for half in (b"%", b"%7", rb"\u", rb"\u007"):
            mask = module.Mask(tilde)
            assert mask.passed(b"at 50" + half) == b"at 50" and mask.passed(b" next") == half + b" next"
    with and_("a key is hidden when it makes an escape together with the text beside it"):
        for key, text, shown in ((b"41~abcdef", b"100%41~abcdef", b"100%[K hidden]"),
                                 (b"0041~abcdef", rb"C:\u0041~abcdef", rb"C:\u[K hidden]"),
                                 (b"~abcdef%", b"k=~abcdef%41", b"k=[K hidden]41")):
            assert module.Mask({"K": key}).passed(text, at_end=True) == shown
    with and_("what echo makes of a short key hides no other text"):
        for key in (rb"\n\n\nabc", rb"\tthe\n\nkey\n", rb"\0141\0142\0143", rb"a\n\n\n\n\n\n\nb"):
            text = b"abc the key\nthe\n\nkey a b\na\n\n\n\n\n\n\nb\tabc\n"
            assert module.Mask({"K": key}).passed(text, at_end=True) == text
    with and_("a text full of escapes comes out byte for byte, in pieces of any size"):
        text = (rb"%41%zz%%7%7E %e2%82%ac 100%% \u0041\\u00e9\u00zz \ud83d\ude00\ud83d \ude00\udcff\uDBFF\u0041 "
                rb"\U0001f600 C:\users\\new %5C%5c\u005C\\\\ ~xyz8Q%7 xyz8Q%7Eab "
                rb"\u007exyz8Q%61" + bytes(range(256))) * 40
        for values in (letter, tilde, {"K": b"\\u0041%41+abcdef\\"}):
            for size in (1, 2, 3, 7, 1000, len(text)):
                mask = module.Mask(values)
                pieces = [mask.passed(text[start:start + size]) for start in range(0, len(text), size)]
                assert b"".join(pieces) + mask.passed(b"", at_end=True) == text, (values, size)


def test_a_key_that_ends_in_a_backslash_stays_hidden_when_it_comes_twice_and_is_cut():
    module = load_with_key()
    for key in (b"abcXXXabc\\", b"~bcXXX~bc\\"):
        for between in (b"", b"\\", b"%5C"):
            text = b"v " + key + between + key + b"XXXyyy end"
            with when(f"{text!r} is cut in three at every two places"):
                whole = module.Mask({"K": key}).passed(text, at_end=True)
                for first, second in itertools.combinations(range(len(text)), 2):
                    mask = module.Mask({"K": key})
                    shown = (mask.passed(text[:first]) + mask.passed(text[first:second]) + mask.passed(text[second:])
                             + mask.passed(b"", at_end=True))
                    assert shown == whole == b"v [K hidden]XXXyyy end", (first, second)


def test_the_setup_guard_looks_behind_with_key(home):
    with given("a hub maintainer's setup, with a new hook in a clone of the config repo"):
        home.install()
        home.step("set", "setup_guard.hub_repo", "example/hub")
        repos = SetupRepos(home)
        repos.write(repos.second, "hooks/photo_export.sh", "echo export\n")
        home.git("add", "hooks/photo_export.sh", cwd=repos.second)
    for start in (program(home, "with-key"), "~/.local/state/claude-hub/with-key",
                  '"$HOME/.local/state/claude-hub/with-key"'):
        with when("a chat commits it through with-key"):
            result = repos.checked(f"{start} GITHUB_TOKEN={NAME} -- git commit -m 'Add the hook'", repos.second)
        with then("the guard refuses it like the bare command"):
            assert result.refused and "hooks/photo_export.sh" in result.reason

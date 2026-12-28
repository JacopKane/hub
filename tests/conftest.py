"""Fixtures for the behavior scenarios.

`home` is a fresh temporary HOME with a copy of the plugin, its own config,
state and git config, and a `claude` replay first on PATH. launchctl,
systemctl, caffeinate, osascript, security and secret-tool are the recording
fakes in tests/fakes/os_tools.py, with their calls in $HUB_FAKE_TOOLS, so the
cleanup of an older hub's jobs never touches a real one, and no test keeps the
machine awake, drives a terminal or reaches a real keychain. The fake keychain
is in $HUB_FAKE_KEYCHAIN, beside the home.
Every program runs as a real process.

pytest's own process also gets a temporary HOME and XDG folders, for code a
test imports. At the end of the run, hub's real settings and state folders
must still be absent if they were absent at the start, and the real Claude
Code folders must hold no hub- entry they did not hold at the start, or the
run fails.

A run ends the private tmux servers it started when it finishes or gets
SIGTERM or SIGINT, and a watcher ends them when the run is killed. It starts
by ending the servers that runs which have ended left behind
(tests/tmux_servers.py). Fake chats end by themselves once the run named in
$HUB_FAKE_RUN is gone.
"""
import argparse
import itertools
import json
import os
import pwd
import shlex
import shutil
import subprocess
import sys

import pytest

import tmux_servers

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(REPO, "tests", "fixtures")
PLUGIN = os.path.join(REPO, "plugins", "hub")
# The README links to these pages, which hold the parts it no longer shows in full.
FLAGS_PAGE = os.path.join(REPO, "docs", "feature-flags.md")
FEATURES_PAGE = os.path.join(REPO, "docs", "features.md")
LIMITS_PAGE = os.path.join(REPO, "docs", "limits.md")
INSTALL_PAGE = os.path.join(REPO, "docs", "install.md")
with open(os.path.join(PLUGIN, "lib", "hub", "config_name")) as _name_file:
    CONFIG_NAME = _name_file.read().strip()  # the settings and state folders' name, under ~/.config and ~/.local/state
OLD_NAME = "hubctl"  # the name both folders had before they moved
DASH = chr(0x2014)  # the em dash, never typed as itself in this repo
# git's own options that take the next word as their value, before its action, each with a value it could take.
# They are the ones git.c reads this way today, and --super-prefix, which git read this way up to 2.39.
GIT_OPTION_VALUES = {"-C": ".", "-c": "color.ui=always", "--config-env": "color.ui=TERM", "--git-dir": ".git",
                     "--work-tree": ".", "--namespace": "main", "--attr-source": "HEAD", "--super-prefix": "sub/",
                     "--shallow-file": "shallow"}

TOOL_CALL_MARKERS = ("AI_AGENT",)
XDG_FOLDERS = {"XDG_CONFIG_HOME": ".config", "XDG_STATE_HOME": os.path.join(".local", "state"),
               "XDG_DATA_HOME": os.path.join(".local", "share"), "XDG_CACHE_HOME": ".cache"}


def commit(message):
    return "git commit -m " + shlex.quote(message)


def real_home():
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


def watched_folders():
    """hub's real settings and state folders, from the real home and the XDG values pytest started with."""
    # Both folder names under .config and .local/state: the one hub uses, and the one an earlier hub used.
    names = (CONFIG_NAME, OLD_NAME)
    folders = {os.path.join(real_home(), base, name) for base in (".config", os.path.join(".local", "state"))
               for name in names}
    for name, folder in [(variable, folder) for variable in ("XDG_CONFIG_HOME", "XDG_STATE_HOME") for folder in names]:
        if os.environ.get(name):
            folders.add(os.path.join(os.environ[name], folder))
    return sorted(folders)


TOOL_FOLDERS = [os.path.join(".claude", "skills"), os.path.join(".claude", "agents")]


def hub_entries(home):
    """The hub- entries in the tool folders of a home."""
    found = set()
    for folder in TOOL_FOLDERS:
        path = os.path.join(home, folder)
        if os.path.isdir(path):
            found.update(os.path.join(path, name) for name in os.listdir(path) if name.startswith("hub-"))
    return found


def new_hub_entries(before, after):
    return sorted(after - before)


def part_of_the_suite(text):
    """(part, parts) from a text such as 2/5, the second of five parts."""
    try:
        part, parts = (int(number) for number in text.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError("--part takes a part and the number of parts, such as 2/5") from None
    if not 1 <= part <= parts:
        raise argparse.ArgumentTypeError(f"--part {text} is outside 1 to {parts}")
    return part, parts


def pytest_addoption(parser):
    parser.addoption("--part", type=part_of_the_suite, help="run one part of the scenarios, such as 2/5")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Keep every n-th scenario in the order of the names, so each scenario is in exactly one part, and the slow
    scenarios of one file spread over the parts."""
    if not config.getoption("part"):
        return
    part, parts = config.getoption("part")
    chosen = {item.nodeid for item in sorted(items, key=lambda item: item.nodeid)[part - 1::parts]}
    config.hook.pytest_deselected(items=[item for item in items if item.nodeid not in chosen])
    items[:] = [item for item in items if item.nodeid in chosen]


def pytest_configure(config):
    config.addinivalue_line("markers", "lab: runs the real claude binary against a local mock API (tests/lab)")


def pytest_ignore_collect(collection_path, config):
    """tests/lab runs the real claude binary, so only `-m lab` collects it."""
    lab = os.path.join(REPO, "tests", "lab")
    inside = str(collection_path) == lab or str(collection_path).startswith(lab + os.sep)
    if inside and "lab" not in (config.getoption("markexpr", default="") or ""):
        return True
    return None


def pytest_sessionstart(session):
    tmux_servers.end_stale_servers()
    tmux_servers.end_own_servers_on_signals()
    session.config.hub_tmux_watcher = tmux_servers.end_own_servers_when_killed()
    session.config.hub_absent = [folder for folder in watched_folders() if not os.path.exists(folder)]
    session.config.hub_entries = hub_entries(real_home())


def pytest_sessionfinish(session, exitstatus):
    try:
        tmux_servers.end_own_servers()
    finally:
        leaked = [folder for folder in getattr(session.config, "hub_absent", []) if os.path.exists(folder)]
        leaked += new_hub_entries(getattr(session.config, "hub_entries", set()), hub_entries(real_home()))
        if leaked:
            print("\nA test wrote into a real hub folder: " + ", ".join(leaked), file=sys.stderr)
            session.exitstatus = 1


class HookResult:
    def __init__(self, tool, process):
        self.tool = tool
        self.process = process
        self.output = json.loads(process.stdout) if process.stdout.strip() else {}
        specific = self.output.get("hookSpecificOutput", {})
        self.refused = specific.get("permissionDecision") == "deny"
        self.reason = specific.get("permissionDecisionReason", "")
        self.context = specific.get("additionalContext", "")

    @property
    def ran(self):
        return not self.refused


class Home:
    _ids = itertools.count(1)

    def __init__(self, root):
        root = os.path.realpath(str(root))
        if root == real_home() or root.startswith(real_home() + os.sep + ".") or root == os.path.realpath(
            os.environ.get("HOME", "")
        ):
            raise RuntimeError("refusing to run in the real HOME")
        self.root = root
        self.plugin = os.path.join(root, "plugin-copy", "hub")
        self.config = os.path.join(root, ".config", CONFIG_NAME)
        self.state = os.path.join(root, ".local", "state", CONFIG_NAME)
        self.work = os.path.join(root, "work", "demo")
        replay = os.path.join(root, "replay-bin")
        os.makedirs(replay)
        shutil.copy(os.path.join(FIXTURES, "claude_replay.py"), os.path.join(replay, "claude"))
        os.chmod(os.path.join(replay, "claude"), 0o755)
        # No test may reach a real job runner, terminal, keep-awake or keychain: these are the recording fakes.
        for name in ("launchctl", "systemctl", "caffeinate", "osascript", "security", "secret-tool"):
            shutil.copy(os.path.join(REPO, "tests", "fakes", "os_tools.py"), os.path.join(replay, name))
            os.chmod(os.path.join(replay, name), 0o755)
        # hub's listing of every process on the machine is the fake ps too, kept off PATH, so no test sees the
        # `claude agents` windows of the machine it runs on. A folder that is missing until a test makes it stands
        # in for /proc, so hub reads that ps on Linux as well.
        fake_ps = os.path.join(root, "fake-ps")
        os.makedirs(fake_ps)
        shutil.copy(os.path.join(REPO, "tests", "fakes", "os_tools.py"), os.path.join(fake_ps, "ps"))
        os.chmod(os.path.join(fake_ps, "ps"), 0o755)
        os.makedirs(os.path.join(root, "fake-tools"))
        os.makedirs(os.path.join(root, "run"), mode=0o700)
        with open(os.path.join(root, ".gitconfig"), "w") as handle:
            handle.write("[user]\n\tname = Sam\n\temail = sam@example.com\n[init]\n\tdefaultBranch = main\n")
        self.env = {
            "HOME": root,
            "PATH": replay + os.pathsep + os.environ.get("PATH", ""),
            "GIT_CONFIG_GLOBAL": os.path.join(root, ".gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "LANG": "C.UTF-8",
            "HUB_REPLAY_DIR": os.path.join(FIXTURES, "claude_replay"),
            "HUB_FAKE_TOOLS": os.path.join(root, "fake-tools"),
            "HUB_FAKE_KEYCHAIN": root + "-keychain",
            "HUB_FAKE_RUN": str(os.getpid()),
            "HUB_TEST_PROCESSES": os.path.join(fake_ps, "ps"),
            "HUB_TEST_PROC": os.path.join(root, "fake-proc"),
            # no volume is mounted until a test writes this file, so no test sees the drives of its machine
            "HUB_TEST_VOLUMES": os.path.join(root, "fake-volumes.json"),
            "XDG_RUNTIME_DIR": os.path.join(root, "run"),
            **{name: os.path.join(root, folder) for name, folder in XDG_FOLDERS.items()},
            # tmux sockets stay where tmux_servers looks for them
            **({"TMUX_TMPDIR": os.environ["TMUX_TMPDIR"]} if os.environ.get("TMUX_TMPDIR") else {}),
        }
        os.makedirs(self.work)
        self.git("init", "-q", cwd=self.work)
        self.git("commit", "-q", "--allow-empty", "-m", "start", cwd=self.work)

    # programs

    def run(self, args, cwd=None, stdin=None, check=True):
        process = subprocess.run(
            args, cwd=cwd or self.work, env=self.env, input=stdin, capture_output=True, text=True, timeout=60
        )
        if check and process.returncode != 0:
            raise AssertionError(f"{args} exited {process.returncode}\n{process.stdout}\n{process.stderr}")
        return process

    def git(self, *args, cwd=None):
        return self.run(["git", *args], cwd=cwd)

    def record_claude(self):
        """Put a `claude` first on PATH that records each call. Returns the calls file."""
        shutil.copy(os.path.join(REPO, "tests", "fakes", "claude_recorder.py"),
                    os.path.join(self.root, "replay-bin", "claude"))
        return os.path.join(self.root, "claude-calls.jsonl")

    def claude_calls(self):
        path = os.path.join(self.root, "claude-calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return [json.loads(line) for line in handle]

    def install(self, source=PLUGIN, demo_refusal=False):
        """Copy the plugin, plus demo_gate: a made-up guard part with a mode, children, options and signals.

        No real part has that shape, and the scenarios for modes, scopes, guards and the tuner need one.
        It has no handler, so it never checks or stops a command.

        With demo_refusal, it also copies demo_refusal: a made-up gate that refuses a shell command holding
        REFUSE_ME. The scenarios for refusals, call locks and broken handlers need a refusal they control. It goes in before the first apply, so it starts on and is no offer.
        """
        shutil.copytree(source, self.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        demo_gate = os.path.join(self.plugin, "parts", "demo_gate")
        if not os.path.exists(demo_gate):
            shutil.copytree(os.path.join(FIXTURES, "demo_gate"), demo_gate)
        if demo_refusal:
            shutil.copytree(os.path.join(FIXTURES, "demo_refusal"), os.path.join(self.plugin, "parts", "demo_refusal"))
        self.step("apply")

    def step(self, *args, cwd=None, check=True):
        return self.run([sys.executable, os.path.join(self.plugin, "lib", "hub_switch.py"), *args], cwd=cwd, check=check)

    def set_by(self, by, flag_id, value, check=True):
        """Write a value the way setup or the tuner does, through changes.set_flag with that setter."""
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from hub import changes; "
                "changes.set_flag(sys.argv[2], json.loads(sys.argv[3]), by=sys.argv[4], door=sys.argv[4])")
        return self.run([sys.executable, "-I", "-c", code, os.path.join(self.plugin, "lib"), flag_id,
                         json.dumps(value), by], check=check)

    def step_from_mod(self, *args, cwd=None, check=True):
        """The step as the mod runs it for a change the user typed or clicked: no tool-call marker, no
        terminal and nothing on stdin."""
        env = {name: value for name, value in self.env.items() if name not in TOOL_CALL_MARKERS}
        process = subprocess.run([sys.executable, "-I", os.path.join(self.plugin, "lib", "hub_switch.py"), *args],
                                 cwd=cwd or self.work, env=env, input="", capture_output=True, text=True,
                                 timeout=60)
        if check and process.returncode != 0:
            raise AssertionError(f"{args} exited {process.returncode}\n{process.stdout}\n{process.stderr}")
        return process

    def step_from_mod_started(self, *args):
        """The step started as step_from_mod starts it, and not waited for, so several can run at once."""
        env = {name: value for name, value in self.env.items() if name not in TOOL_CALL_MARKERS}
        process = subprocess.Popen([sys.executable, "-I", os.path.join(self.plugin, "lib", "hub_switch.py"), *args],
                                   cwd=self.work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        process.stdin.close()
        return process

    def step_process(self, *args):
        return subprocess.Popen(
            [sys.executable, os.path.join(self.plugin, "lib", "hub_switch.py"), *args],
            cwd=self.work, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    def hook_input(self, tool, event, command, cwd=None, session=None, tool_use_id=None):
        tool_use_id = tool_use_id or f"call_{next(self._ids):06d}"
        cwd = cwd or self.work
        data = load_fixture(tool, f"{event}.Bash.json")
        data.update(cwd=cwd, tool_use_id=tool_use_id)
        data["tool_input"] = {"command": command, "description": "Run it"}
        if session:
            data["session_id"] = session
        return data

    def hook(self, tool, event, command, errors_expected=False, **options):
        data = self.hook_input(tool, event, command, **options)
        return self.send(tool, event, data, errors_expected=errors_expected)

    def send(self, tool, event, data, errors_expected=False):
        script = os.path.join(self.plugin, "lib", "hub", "dispatch.py")
        args = [sys.executable, "-I", script, event]
        process = self.run(args, cwd=data.get("cwd"), stdin=json.dumps(data))
        errors = os.path.join(self.state, "errors.log")
        if os.path.exists(errors) and not errors_expected:
            raise AssertionError("the dispatcher logged an error:\n" + open(errors).read())
        return HookResult(tool, process)

    # files

    def errors(self):
        path = os.path.join(self.state, "errors.log")
        if not os.path.exists(path):
            return ""
        with open(path) as handle:
            return handle.read()

    @property
    def user_file(self):
        return os.path.join(self.config, "hub.json")

    def settings(self):
        with open(self.user_file) as handle:
            return json.load(handle)

    def state_file(self, name):
        with open(os.path.join(self.state, name)) as handle:
            return json.load(handle)

    def signals(self):
        path = os.path.join(self.state, "signals.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return [json.loads(line) for line in handle]

    def history(self):
        path = os.path.join(self.state, "history.jsonl")
        with open(path) as handle:
            return [json.loads(line) for line in handle]

    def show(self, *args):
        return json.loads(self.step("show", "--json", *args).stdout)

    def write_json(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            json.dump(data, handle, indent=2)

    def switch_on(self, *flag_ids):
        """Turn flags on in the user's settings file, as the user does by hand. Runs no apply.

        Before install it gives a user who already pinned these parts on.
        """
        self._pin("on", flag_ids)

    def install_without(self, *flag_ids):
        """Install for a user who already turned these parts off, as a hub with few parts running."""
        self._pin("off", flag_ids)
        self.install()

    def _pin(self, value, flag_ids):
        data = self.settings() if os.path.exists(self.user_file) else {"version": 1, "flags": {}}
        for flag_id in flag_ids:
            data.setdefault("flags", {})[flag_id] = {"by": "user", "value": value}
        self.write_json(self.user_file, data)

    def edit_manifest(self, part, change):
        path = os.path.join(self.plugin, "parts", part, "part.json")
        with open(path) as handle:
            data = json.load(handle)
        change(data)
        self.write_json(path, data)


def load_fixture(*parts):
    with open(os.path.join(FIXTURES, "hook_input", *parts)) as handle:
        data = json.load(handle)
    return {key: value for key, value in data.items() if not key.startswith("_")}


@pytest.fixture(scope="session", autouse=True)
def temp_home_for_pytest(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("pytest-home"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", root)
        for name, folder in XDG_FOLDERS.items():
            patch.setenv(name, os.path.join(root, folder))
        for name in TOOL_CALL_MARKERS:  # a run started from a chat's tool call must not look like one
            patch.delenv(name, raising=False)
        yield root


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "home")


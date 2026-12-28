"""Chats for the slice 10 scenarios: hook input for any tool, fake chat processes and a fake chat listing.

A chat in a test is the hook input that chat would send, fed to the real
dispatcher. A chat that must be alive, such as a coordinator whose process
can end, is a small process (tests/fakes/chat_process.py) that runs its
SessionStart hook as a child, the way Claude Code does, and then waits.

The listing is what `claude agents --json` prints. Slice 0 recorded it in a
fresh HOME, where it printed `[]`, so the rows here follow the documented
fields (docs/agent-view.md, "List sessions as JSON"): cwd, kind, startedAt,
pid, status, sessionId and name.
"""
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from conftest import EVAL_FAKES, REPO, load_fixture

FAKES = os.path.join(REPO, "tests", "fakes")

SESSIONS = {"LOBBY": "00000000-0000-4000-8000-0000000000a1", "WEB": "00000000-0000-4000-8000-0000000000a2",
            "DOCS": "00000000-0000-4000-8000-0000000000a3", "API": "00000000-0000-4000-8000-0000000000a4",
            "HUB": "00000000-0000-4000-8000-0000000000a5", "MAIL": "00000000-0000-4000-8000-0000000000a6",
            "CI": "00000000-0000-4000-8000-0000000000a7", "PAY": "00000000-0000-4000-8000-0000000000a8",
            "WIKI":"00000000-0000-4000-8000-0000000000a9", "NEWS": "00000000-0000-4000-8000-0000000000b1"}


class FakeChat:
    def __init__(self, name, session, process, address, answer_path=None, dispatch=None):
        self.name = name
        self.session = session
        self.process = process
        self.address = address
        self.answer_path = answer_path
        self.dispatch = dispatch

    @property
    def start_context(self):
        """The context its SessionStart hook gave the chat."""
        with open(self.answer_path) as handle:
            text = handle.read().strip()
        return json.loads(text).get("hookSpecificOutput", {}).get("additionalContext", "") if text else ""

    @property
    def pid(self):
        return self.process.pid

    def run(self, args, env=None):
        """Run a command as the chat's own child. Returns (exit code, stdout, stderr)."""
        self.process.stdin.write(json.dumps(list(args)) + "\n")
        self.process.stdin.flush()
        reply = json.loads(self.process.stdout.readline())
        return reply["code"], reply["stdout"], reply["stderr"]

    def hook(self, event, data):
        """Send one hook event from inside the chat's process, as Claude Code runs a hook: through sh, as its child.
        The chat must run commands. Returns (exit code, stdout, stderr)."""
        path = f"{self.answer_path[:-len('.answer.json')]}.{event}.json"
        with open(path, "w") as handle:
            json.dump(data, handle)
        return self.run(["sh", "-c", f"{shlex.quote(sys.executable)} -I {shlex.quote(self.dispatch)} {event} "
                                     f"< {shlex.quote(path)}"])

    def end(self):
        self.process.terminate()
        self.process.wait(timeout=10)


class Chats:
    def __init__(self, home):
        self.home = home
        self.calls = 0
        self.processes = []
        self.process_by_name = {}
        self.sockets = []
        self.folder = tempfile.mkdtemp(prefix="hubchats", dir="/tmp")  # short, so a socket path fits
        self.listing_file = os.path.join(home.root, "listing.json")
        replay_bin = os.path.join(home.root, "replay-bin")
        shutil.copy(os.path.join(EVAL_FAKES, "claude_replay.py"), os.path.join(replay_bin, "claude-replay"))
        shutil.copy(os.path.join(EVAL_FAKES, "claude_listing.py"), os.path.join(replay_bin, "claude"))
        os.chmod(os.path.join(replay_bin, "claude"), 0o755)
        home.env["HUB_FAKE_LISTING"] = self.listing_file
        self.set_listing([])

    # hook input

    def input(self, name, event, tool_name=None, tool_input=None, **extra):
        session = SESSIONS.get(name, name)
        if event == "SessionStart":
            data = load_fixture("claude_code", "SessionStart.json")
        else:
            data = load_fixture("claude_code", "PreToolUse.Bash.json")
            data.pop("tool_name", None)
            data.pop("tool_input", None)
            data.pop("tool_use_id", None)
            data["hook_event_name"] = event
        data.update(session_id=session, cwd=self.home.work,
                    transcript_path=os.path.join(self.home.root, ".claude", "projects", "demo", session + ".jsonl"))
        if tool_name is not None:
            self.calls += 1
            data.update(tool_name=tool_name, tool_input=tool_input or {}, tool_use_id=f"toolu_{self.calls:024d}")
        data.update(extra)
        return data

    def send(self, name, event, tool_name=None, tool_input=None, **extra):
        """Send one hook event of the chat. A live chat's process ends with its SessionEnd. While the process runs,
        hub reads a SessionEnd from the test's process as another window of the chat that closes."""
        process = self.process_by_name.pop(name, None) if event == "SessionEnd" else None
        if process is not None:
            process.terminate()
            process.wait(timeout=10)
        return self.home.send("claude_code", event, self.input(name, event, tool_name, tool_input, **extra))

    def tool(self, name, tool_name, tool_input, **extra):
        return self.send(name, "PreToolUse", tool_name, tool_input, **extra)

    def start(self, name, title=None, live=False, inbox=False, socket_name=None, commands=False, window=None):
        """Start a chat. A live chat is a process that waits; an inbox is a real socket the test listens on.

        socket_name names the inbox, so a resumed chat can get a new address, as a real resume does.
        A chat with commands runs FakeChat.run commands as its own children.
        window names one more window of the same chat: its own process, inbox and input files. The test sends
        its events with FakeChat.hook, and send() leaves its process alone.
        """
        label = name if window is None else f"{name}-{window}"
        data = self.input(name, "SessionStart", source="startup")
        if title is not None:
            data["session_title"] = title
        if not live:
            return self.home.send("claude_code", "SessionStart", data)
        address = None
        env = dict(self.home.env)
        if inbox:
            address = os.path.join(self.folder, (socket_name or label.lower()) + ".sock")
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(address)
            listener.listen(8)
            self.sockets.append(listener)
            env["CLAUDE_CODE_MESSAGING_SOCKET"] = address
        input_path = os.path.join(self.home.root, f"start-{label}.json")
        with open(input_path, "w") as handle:
            json.dump(data, handle)
        dispatch = os.path.join(self.home.plugin, "lib", "hub", "dispatch.py")
        process = subprocess.Popen([sys.executable, os.path.join(FAKES, "chat_process.py"), sys.executable,
                                    dispatch, input_path, *(["--commands"] if commands else [])],
                                   cwd=self.home.work, env=env, stdin=subprocess.PIPE if commands else None,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        line = process.stdout.readline()
        if line.strip() != "ready":
            raise AssertionError(f"the fake chat {name} did not start: {line}{process.stderr.read()}")
        self.processes.append(process)
        if window is None:
            self.process_by_name[name] = process
        return FakeChat(name, data["session_id"], process, address, input_path + ".answer.json", dispatch)

    # the listing

    def row(self, name, pid=None, status="idle", kind="interactive", session=None):
        row = {"cwd": self.home.work, "kind": kind, "startedAt": int(time.time() * 1000) - 60000,
               "sessionId": session or SESSIONS.get(name, name), "name": name}
        if pid is not None:
            row.update(pid=pid, status=status)
        return row

    def set_listing(self, rows, delay=0, exit_code=0, raw=None, background=(), then=None, started=()):
        """What the fake `claude agents --json` prints: the rows, or the raw text when it is given.

        background holds (name, session, pid) for each chat that ran in the background before. A background resume
        of it shows it live under that pid (evals/fakes/claude_listing.py). then holds the rows that every call
        after the first one gets, as when a chat opens right after one look at the listing. started holds (name, pid)
        for each new background chat that shows live under that pid once a `claude --bg -n <name>` starts it."""
        def listing_of(rows, delay, exit_code):
            return {"rows": rows, "delay": delay, "exit": exit_code,
                    "background": {session: pid for _, session, pid in background},
                    "names": {session: name for name, session, _ in background},
                    "started_background": dict(started)}
        listing = listing_of(rows, delay, exit_code)
        if raw is not None:
            listing["raw"] = raw
        if then is not None:
            listing["then"] = listing_of(then, 0, 0)
        with open(self.listing_file + ".part", "w") as handle:  # whole, so a listing call never reads half of it
            json.dump(listing, handle)
        os.replace(self.listing_file + ".part", self.listing_file)
        cache = os.path.join(self.home.state, "sessions", "listing.json")
        if os.path.exists(cache):
            os.unlink(cache)

    def set_version(self, version):
        """What `claude --version` prints, as a chat's SessionStart reads it."""
        with open(self.listing_file + ".version", "w") as handle:
            handle.write(f"{version} (Claude Code)\n")

    def listing_calls(self):
        path = self.listing_file + ".calls"
        if not os.path.exists(path):
            return 0
        with open(path) as handle:
            return len(handle.read().splitlines())

    def doctor_log(self):
        path = os.path.join(self.home.state, "doctor.log")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return handle.read().splitlines()

    def close(self):
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
        for listener in self.sockets:
            listener.close()
        shutil.rmtree(self.folder, ignore_errors=True)

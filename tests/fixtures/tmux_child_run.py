"""One test for tests/test_tmux_cleanup.py to run in a pytest run of its own.

It runs only when HUB_TMUX_CHILD names a folder. With HUB_TMUX_CHILD_MODE
"quick" it passes at once, so the run does nothing but start and end. With
"hold" or "leave" it starts a private tmux server named for this run, as the
suite's own tests do, and does not end it. "hold" then waits to be stopped,
and "leave" returns at once. "hold-chats" starts a fake background chat, a
fake window and a fake chat process too, writes their pids to a file named
pids, and waits as "hold" does. The folder gets a file named ready once the
server runs.
"""
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from conftest import REPO, Home

FAKES = os.path.join(REPO, "tests", "fakes")


def start_fake_chats(folder):
    """A background chat, a window on one and a chat process, which have no terminal that could end them."""
    chats = os.path.join(folder, "chats")
    os.makedirs(os.path.join(chats, "status"))
    env = {**Home(os.path.join(folder, "home")).env, "HUB_FAKE_CHATS": chats}
    claude = [sys.executable, os.path.join(FAKES, "claude_restart.py")]
    subprocess.run([*claude, "--bg", "--session-id", "00000000-0000-4000-8000-0000000000a1", "-n", "LOBBY"], env=env,
                   check=True)
    window = subprocess.Popen([*claude, "agents"], env=env, start_new_session=True)
    for name, text in (("dispatch.py", ""), ("start.json", "{}")):
        with open(os.path.join(folder, name), "w") as handle:
            handle.write(text)
    chat = subprocess.Popen([sys.executable, os.path.join(FAKES, "chat_process.py"), sys.executable,
                             os.path.join(folder, "dispatch.py"), os.path.join(folder, "start.json")], env=env,
                            stdout=subprocess.DEVNULL, start_new_session=True)
    events = os.path.join(chats, "events.jsonl")
    while not os.path.exists(events) or not open(events).read().endswith("\n"):
        time.sleep(0.1)
    with open(os.path.join(folder, "pids"), "w") as handle:
        json.dump([json.loads(open(events).read())["pid"], window.pid, chat.pid], handle)


def test_a_run_that_starts_a_tmux_server():
    folder = os.environ.get("HUB_TMUX_CHILD")
    if not folder:
        pytest.skip("runs only inside tests/test_tmux_cleanup.py")
    mode = os.environ.get("HUB_TMUX_CHILD_MODE", "quick")
    if mode == "quick":
        return
    server = f"zzt{os.getpid()}c"
    subprocess.run([shutil.which("tmux"), "-L", server, "-f", os.devnull, "new-session", "-d", "-s", "main",
                    "sleep 600"], check=True)
    if mode == "hold-chats":
        start_fake_chats(folder)
    with open(os.path.join(folder, "ready.tmp"), "w") as handle:
        handle.write(server)
    os.rename(os.path.join(folder, "ready.tmp"), os.path.join(folder, "ready"))
    if mode.startswith("hold"):
        time.sleep(120)

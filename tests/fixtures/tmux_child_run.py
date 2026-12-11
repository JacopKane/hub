"""One test for tests/test_tmux_cleanup.py to run in a pytest run of its own.

It runs only when HUB_TMUX_CHILD names a folder. With HUB_TMUX_CHILD_MODE
"quick" it passes at once, so the run does nothing but start and end. With
"hold" or "leave" it starts a private tmux server named for this run, as the
suite's own tests do, and does not end it. "hold" then waits to be stopped,
and "leave" returns at once. The folder gets a file named ready once the
server runs.
"""
import os
import shutil
import subprocess
import time

import pytest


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
    with open(os.path.join(folder, "ready"), "w") as handle:
        handle.write(server)
    if mode == "hold":
        time.sleep(120)

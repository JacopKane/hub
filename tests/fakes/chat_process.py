#!/usr/bin/env python3
"""A stand-in for a running chat's own process.

    chat_process.py <python> <dispatch.py> <SessionStart input file> [--commands]

It runs the SessionStart hook as a child through sh, as Claude Code runs its
hooks, so the hook finds this process as its chat. The hook's answer goes to
<input file>.answer.json, as the chat would read it. It prints "ready" and then
waits until it is stopped, so a test can end the chat by ending the process.
It also ends once the pytest run whose pid is in $HUB_FAKE_RUN is gone.
With --commands it reads one JSON list of arguments per line on stdin, runs
each as its own child, as a chat's Bash tool does, and prints one JSON line
with the exit code and the output.

A SIGTERM ends it at once, wherever it is. Python runs a signal handler only
between steps of the script, so a SIGTERM that lands just before a blocking
read of stdin would wait for the next line, which never comes. The signal
also writes a byte to a pipe, and every wait watches that pipe too.
"""
import json
import os
import select
import shlex
import signal
import subprocess
import sys

python, dispatch, input_path = sys.argv[1:4]
command = f"{shlex.quote(python)} -I {shlex.quote(dispatch)} SessionStart < {shlex.quote(input_path)}"
with open(input_path + ".answer.json", "w") as answer:
    subprocess.run(["sh", "-c", command], check=True, stdout=answer)
signal_pipe, signal_writer = os.pipe()
os.set_blocking(signal_writer, False)
signal.set_wakeup_fd(signal_writer)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))


def wait_for(sources, seconds=None):
    """The sources that can be read now, after up to that many seconds. Ends the process when a SIGTERM came."""
    readable, _, _ = select.select([*sources, signal_pipe], [], [], seconds)
    if signal_pipe in readable and signal.SIGTERM in os.read(signal_pipe, 64):
        sys.exit(0)
    return [source for source in readable if source != signal_pipe]


print("ready", flush=True)
if "--commands" in sys.argv[4:]:
    unread = b""
    while True:
        if not wait_for([sys.stdin.fileno()]):
            continue
        chunk = os.read(sys.stdin.fileno(), 65536)
        if not chunk:
            sys.exit(0)
        *lines, unread = (unread + chunk).split(b"\n")
        for line in lines:
            done = subprocess.run(json.loads(line), capture_output=True, text=True)
            print(json.dumps({"code": done.returncode, "stdout": done.stdout, "stderr": done.stderr}), flush=True)
while True:
    wait_for([], 1)
    if os.environ.get("HUB_FAKE_RUN"):
        try:
            os.kill(int(os.environ["HUB_FAKE_RUN"]), 0)
        except ProcessLookupError:
            sys.exit(0)

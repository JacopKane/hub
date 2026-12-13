"""One real add, read, replace and delete in a macOS keychain or a Linux keyring, with a made-up key. Only CI runs it.

    HUB_REAL_KEYCHAIN_SMOKE=1 python3 tests/keychain_smoke.py /usr/bin/python3

The argument is the Python that runs with-key, which must work with the old one that macOS ships.
On Linux it runs inside a D-Bus session with an unlocked keyring, as the linux CI job starts it.
pytest does not collect this file, and it refuses to run anywhere but on a GitHub machine, because it
writes to the keychain or keyring of the user it runs as.
"""
import os
import pty
import secrets
import select
import subprocess
import sys
import tempfile
import time

PART = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "hub", "parts", "key_store")
NAME = "HUB_SMOKE_KEY"
if sys.platform == "darwin":
    ITEM, STORE, NOT_THERE = ["-s", "claude-hub", "-a", NAME], "keychain", 44
    LOOK, DELETE = ["security", "find-generic-password", *ITEM], ["security", "delete-generic-password", *ITEM]
else:
    ITEM, STORE, NOT_THERE = ["service", "claude-hub", "account", NAME], "keyring", 1
    LOOK, DELETE = ["secret-tool", "lookup", *ITEM], ["secret-tool", "clear", *ITEM]
SECONDS = 60


def read_piece(terminal, deadline):
    """What the terminal shows next, or nothing when the program closed it. macOS repeats that nothing forever."""
    assert select.select([terminal], [], [], max(0, deadline - time.monotonic()))[0], "the program took too long"
    try:
        return os.read(terminal, 4096)
    except OSError:
        return b""


def in_terminal(words, environment, value=None):
    """Run a program of the key store on a real pseudo-terminal, and return what the terminal showed.

    With a value, it waits for the prompt and types the value there."""
    ours, theirs = pty.openpty()
    process = subprocess.Popen([sys.executable, os.path.join(PART, words[0]), *words[1:]], env=environment,
                               stdin=theirs, stdout=theirs, stderr=theirs)
    os.close(theirs)
    deadline = time.monotonic() + SECONDS
    shown = b""
    try:
        while value is not None and b"press Enter" not in shown:
            piece = read_piece(ours, deadline)
            assert piece, f"{words} ended before it asked for the key, after {shown!r}"
            shown += piece
        if value is not None:
            os.write(ours, value.encode() + b"\n")
        while True:
            piece = read_piece(ours, deadline)
            if not piece:
                break
            shown += piece
        assert process.wait(SECONDS) == 0, f"{words} failed"
    finally:
        process.kill()
        os.close(ours)
    return shown.decode()


def main():
    if os.environ.get("HUB_REAL_KEYCHAIN_SMOKE") != "1" or os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("This writes to a real keychain or keyring, so it runs only in CI.")
    value = f"made up \"é\" $x \\ {secrets.token_hex(12)}"
    with tempfile.TemporaryDirectory() as state:
        environment = dict(os.environ, XDG_STATE_HOME=state)
        try:
            for typed, option, answer in ((value, [], "Stored"), (value + " and more", ["--replace"], "Replaced")):
                shown = in_terminal(["store_key.py", NAME, *option], environment, typed)
                assert f"{answer} {NAME}" in shown and value not in shown, "store-key showed the wrong text"
                found = subprocess.run(LOOK, capture_output=True)
                assert found.returncode == 0, f"the key is not in the {STORE}"
                printed = subprocess.run(
                    [sys.argv[1], os.path.join(PART, "with_key.py"), NAME, "--", "/bin/sh", "-c",
                     f'printf "%s" "${NAME}"; printf "%s" "${NAME}" | wc -c; exit 7'],
                    env=environment, capture_output=True, timeout=SECONDS)
                size = str(len(typed.encode()))
                assert printed.returncode == 7, f"with-key gave {printed.returncode}"
                assert printed.stdout.decode().split("]")[0] == f"[{NAME} hidden", "with-key did not hide the key"
                assert printed.stdout.decode().split("]")[1].strip() == size, "the command got another value"
            shown = in_terminal(["key_cli.py", "remove", NAME], environment)
            assert f"Removed {NAME} from the {STORE}" in shown, "key remove showed the wrong text"
            left = subprocess.run(LOOK, capture_output=True)
            assert left.returncode == NOT_THERE, f"the key is still in the {STORE}"
        finally:
            subprocess.run(DELETE, capture_output=True)
    print(f"A made-up key went into the {STORE}, was replaced, reached a command, was hidden in its output and was "
          "removed.")


if __name__ == "__main__":
    main()

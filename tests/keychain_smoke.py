"""One real add, read and delete in a macOS keychain, with a made-up key. Only the macos CI job runs it.

    HUB_REAL_KEYCHAIN_SMOKE=1 python3 tests/keychain_smoke.py /usr/bin/python3

The argument is the Python that runs with-key, which must work with the old one that macOS ships.
pytest does not collect this file, and it refuses to run anywhere but on a GitHub machine, because it
writes to the login keychain of the user it runs as.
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
ITEM = ["-s", "claude-hub", "-a", NAME]
SECONDS = 60


def read_piece(terminal, deadline):
    """What the terminal shows next, or nothing when the program closed it. macOS repeats that nothing forever."""
    assert select.select([terminal], [], [], max(0, deadline - time.monotonic()))[0], "store-key took too long"
    try:
        return os.read(terminal, 4096)
    except OSError:
        return b""


def store(value, environment):
    """Type the value into store-key on a real pseudo-terminal, and return what the terminal showed."""
    ours, theirs = pty.openpty()
    process = subprocess.Popen([sys.executable, os.path.join(PART, "store_key.py"), NAME], env=environment,
                               stdin=theirs, stdout=theirs, stderr=theirs)
    os.close(theirs)
    deadline = time.monotonic() + SECONDS
    shown = b""
    try:
        while b"press Enter" not in shown:
            piece = read_piece(ours, deadline)
            assert piece, "store-key ended before it asked for the key"
            shown += piece
        os.write(ours, value.encode() + b"\n")
        while piece:
            piece = read_piece(ours, deadline)
            shown += piece
        assert process.wait(SECONDS) == 0, "store-key failed"
    finally:
        process.kill()
        os.close(ours)
    return shown.decode()


def main():
    if os.environ.get("HUB_REAL_KEYCHAIN_SMOKE") != "1" or os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("This writes to a real keychain, so it runs only in the macos CI job.")
    value = f"made up \"é\" $x \\ {secrets.token_hex(12)}"
    with tempfile.TemporaryDirectory() as state:
        environment = dict(os.environ, XDG_STATE_HOME=state)
        try:
            shown = store(value, environment)
            assert f"Stored {NAME}" in shown and value not in shown, "store-key showed the wrong text"
            printed = subprocess.run(
                [sys.argv[1], os.path.join(PART, "with_key.py"), NAME, "--", "/bin/sh", "-c",
                 f'printf "%s" "${NAME}"; printf "%s" "${NAME}" | wc -c; exit 7'],
                env=environment, capture_output=True, timeout=SECONDS)
            size = str(len(value.encode()))
            assert printed.returncode == 7, f"with-key gave {printed.returncode}"
            assert printed.stdout.decode().split("]")[0] == f"[{NAME} hidden", "with-key did not hide the key"
            assert printed.stdout.decode().split("]")[1].strip() == size, "the command got another value"
        finally:
            deleted = subprocess.run(["security", "delete-generic-password", *ITEM], capture_output=True)
        assert deleted.returncode == 0, "the key was not in the keychain"
        left = subprocess.run(["security", "find-generic-password", *ITEM], capture_output=True)
        assert left.returncode == 44, "the key is still in the keychain"
    print("A made-up key went into the keychain, reached a command, was hidden in its output and was deleted.")


if __name__ == "__main__":
    main()

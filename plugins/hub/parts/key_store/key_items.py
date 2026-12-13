"""The keys the user stored: their values in the macOS keychain, their names in hub's state folder.

A value lives only in the login keychain, as an item of the service
claude-hub with the key's name as its account. hub reaches it through macOS's
`security` command, found on PATH. The item holds `hub1:` and the base64 of
the value, because `security` prints a value with unusual characters as hex
and does not say so.

A write goes to `security -i` on stdin, so the value is in no command line.
That mode answers 0 also when its command failed, so each write is read back.
key-names.json holds each name with the time it was stored, and no value.

Every failure is a KeyStoreError. Its text never holds a value, and it holds a
word the user typed only when that has the form of a name. with_key.py loads
this file alone and may run on Python 3.9, so hub's own modules load only in
the functions that need them.
"""
import base64
import binascii
import datetime
import os
import re
import subprocess
import sys

SERVICE = "claude-hub"
NAMES_FILE = "key-names.json"
ENCODING_MARK = "hub1:"
KEY_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,99}")
# `security -i` reads lines of at most 4,096 bytes, and base64 makes a value a third longer.
LONGEST_VALUE = 2800
SHORTEST_VALUE = 8
ANSWER_SECONDS = 30
ITEM_MISSING, ASKING_NOT_ALLOWED, WRONG_PASSWORD, WINDOW_CLOSED = 44, 36, 51, 128  # exit codes of `security`


class KeyStoreError(Exception):
    """Why a key could not be stored or read, as one line for the user. It never holds a value."""


def is_key_name(text):
    return bool(KEY_NAME.fullmatch(text))


def run_security(arguments, typed=None):
    """The exit code and the bytes `security` printed. Its own error text stays out of hub's messages."""
    given = {"stdin": subprocess.DEVNULL} if typed is None else {"input": typed}
    try:
        answer = subprocess.run(["security", *arguments], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=ANSWER_SECONDS, **given)
    except FileNotFoundError:
        raise KeyStoreError("hub keeps keys in the macOS keychain, and this computer has no `security` command "
                            "on its PATH. Nothing was stored or read.") from None
    except subprocess.TimeoutExpired:
        raise KeyStoreError(f"The keychain gave no answer in {ANSWER_SECONDS} seconds. If macOS shows a window, "
                            "answer it on that Mac and run this again.") from None
    except OSError:
        raise KeyStoreError("The `security` command did not start, so nothing was stored or read.") from None
    return answer.returncode, answer.stdout


def place(name):
    return ["-s", SERVICE, "-a", name]


def delete_line(name):
    """The shell line that deletes a key without hub."""
    return " ".join(["security", "delete-generic-password", *place(name)])


def is_stored(name):
    """Whether the keychain holds the key. It asks for no value, so macOS shows no window."""
    code, _printed = run_security(["find-generic-password", *place(name)])
    if code not in (0, ITEM_MISSING):
        raise KeyStoreError(f"The keychain did not answer (code {code}). Unlock it in your own Terminal with "
                            "`security unlock-keychain`, then run this again.")
    return code == 0


def encoded(value):
    return ENCODING_MARK + base64.b64encode(value).decode("ascii")


def read(name):
    """The value as bytes."""
    code, printed = run_security(["find-generic-password", *place(name), "-w"])
    if code == ITEM_MISSING:
        raise KeyStoreError(f"{name} is not in the keychain. Store it in your own Terminal with "
                            f"{shown_command('store-key')} {name}")
    if code in (ASKING_NOT_ALLOWED, WRONG_PASSWORD):
        raise KeyStoreError("The keychain is locked. Unlock it in your own Terminal with "
                            "`security unlock-keychain`, then run this again.")
    if code == WINDOW_CLOSED:
        raise KeyStoreError("The keychain's window was closed without a yes. Run this again and allow it.")
    if code != 0:
        raise KeyStoreError(f"The keychain did not give {name} (code {code}). Unlock it in your own Terminal with "
                            "`security unlock-keychain`, then run this again.")
    mark, stored = printed[:len(ENCODING_MARK)], printed[len(ENCODING_MARK):].rstrip(b"\n")
    try:
        value = base64.b64decode(stored, validate=True) if mark == ENCODING_MARK.encode("ascii") else b""
    except binascii.Error:
        value = b""
    if not value.decode("utf-8", "replace").strip():
        raise KeyStoreError(f"{name} in the keychain was changed outside hub, so hub can not read it. Delete it with "
                            f"`{delete_line(name)}` and store it again.")
    return value


def replace(name, value):
    """Put a new value in the item in one step, so the old one stays when the keychain refuses, and read it back."""
    command = " ".join(["add-generic-password", "-U", *place(name), "-w", encoded(value)]) + "\n"
    again = f"{shown_command('store-key')} {name}"
    try:
        run_security(["-i"], typed=command.encode("ascii"))
        came_back = read(name) == value
    except KeyStoreError as error:
        try:
            gone = not is_stored(name)
        except KeyStoreError:
            gone = False
        if gone:
            raise KeyStoreError(f"The keychain holds no {name} any more, neither the old value nor the new one. "
                                f"Store it with {again}") from None
        raise KeyStoreError(f"hub could not check which value {name} has now, the old one or the new one. {error} "
                            f"To be sure, run {again} --replace") from None
    if not came_back:
        raise KeyStoreError(f"The keychain did not take the new value, so {name} keeps its old one. Run {again} "
                            "--replace to try again.")


def remove(name):
    """Delete the key from the keychain, and then its name from the list. False when the keychain did not hold it."""
    held = is_stored(name)
    if held:
        code, _printed = run_security(["delete-generic-password", *place(name)])
        if is_stored(name):
            raise KeyStoreError(f"The keychain did not delete {name} (code {code}), so it is still stored. Delete it in "
                                f"your own Terminal with `{delete_line(name)}`")
    elif name not in stored_names():
        raise KeyStoreError(f"No key is stored as {name}, so nothing was removed.")
    forget_name(name)
    return held


def missing_names(names):
    """The listed names that the keychain does not hold. It asks for no value, so macOS shows no window."""
    return [name for name in names if not is_stored(name)]


def write(name, value):
    """Store a value under a name the keychain does not hold yet, and read it back."""
    command = " ".join(["add-generic-password", *place(name), "-w", encoded(value)]) + "\n"
    replace_line = f"{shown_command('store-key')} {name} --replace"
    try:
        run_security(["-i"], typed=command.encode("ascii"))
        came_back = read(name) == value
    except KeyStoreError as error:
        raise KeyStoreError(f"hub could not check that {name} was stored. {error} If hub then says that {name} is "
                            f"already stored, run {replace_line}") from None
    if not came_back:
        raise KeyStoreError(f"The keychain holds another value for {name}, so hub did not store yours. To put yours in "
                            f"its place, run {replace_line}")


def load_files():
    """hub's own file helpers, loaded only where a name or a path is needed."""
    library = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "lib")
    if library not in sys.path:
        sys.path.insert(0, library)
    from hub import files
    return files


def shown_command(command):
    """The stable path of store-key or with-key, with ~ for the home folder."""
    files = load_files()
    path, home = files.state_path(command), files.home()
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def stored_names():
    """{name: the time it was stored}, with only the entries that have the shape of a name."""
    files = load_files()
    try:
        listed = (files.read_json(files.state_path(NAMES_FILE)) or {}).get("keys", {})
        return {name: str(entry["stored"]) for name, entry in sorted(listed.items()) if is_key_name(name)}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        raise KeyStoreError(f"hub could not read {files.state_path(NAMES_FILE)}, which lists the names of your keys. "
                            f"The keys are in the keychain under {SERVICE}.") from None


def note_name(name):
    """Add a name to the list, with the time now."""
    files = load_files()
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with files.locked("key-names.lock", wait=10):
            listed = {known: {"stored": stored} for known, stored in stored_names().items()}
            listed[name] = {"stored": now}
            files.write_json(files.state_path(NAMES_FILE), {"keys": listed})
    except (OSError, KeyStoreError):
        raise KeyStoreError(f"{name} is in the keychain, but hub could not add its name to "
                            f"{files.state_path(NAMES_FILE)}. `{delete_line(name)}` deletes it.") from None


def forget_name(name):
    """Take a name off the list."""
    files = load_files()
    try:
        with files.locked("key-names.lock", wait=10):
            listed = {known: {"stored": stored} for known, stored in stored_names().items() if known != name}
            files.write_json(files.state_path(NAMES_FILE), {"keys": listed})
    except (OSError, KeyStoreError):
        raise KeyStoreError(f"{name} is not in the keychain any more, but hub could not take its name off "
                            f"{files.state_path(NAMES_FILE)}. Run this again.") from None


def delete_lines():
    """For hub's uninstall: how to delete each key without hub, or no line when none was stored."""
    try:
        names = stored_names()
    except KeyStoreError as error:
        return [str(error)]
    if not names:
        return []
    return ["Your keys stay in the keychain, because they are yours. To delete one, run its line:",
            *(f"  {delete_line(name)}" for name in names)]

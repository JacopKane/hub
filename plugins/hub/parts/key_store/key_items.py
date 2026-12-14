"""The keys the user stored: their values in the system's own store, their names in hub's state folder.

A value lives only in the login keychain of macOS, or in the keyring of a Linux
desktop, such as GNOME Keyring. It is an item of the service claude-hub with the
key's name as its account. hub reaches the keychain through the `security`
command and the keyring through `secret-tool`, each found on PATH. Keychain and
Keyring below hold all that differs, and the line that sets STORE picks one.

An item holds `hub1:` and the base64 of the value, because `security` prints a
value with unusual characters as hex and does not say so.

A write goes to the command on stdin, so the value is in no command line. Each
write is read back, because `security` answers 0 also when its write failed.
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
import time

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


def run_tool(arguments, typed=None, errors=False):
    """The exit code of the store's command and the bytes it printed, or with errors the bytes of its error text."""
    given = {"stdin": subprocess.DEVNULL} if typed is None else {"input": typed}
    kept, dropped = ("stderr", "stdout") if errors else ("stdout", "stderr")
    try:
        answer = subprocess.run([STORE.tool, *arguments], timeout=ANSWER_SECONDS,
                                **{kept: subprocess.PIPE, dropped: subprocess.DEVNULL}, **given)
    except FileNotFoundError:
        raise KeyStoreError(f"{STORE.no_tool} Nothing was stored or read.") from None
    except subprocess.TimeoutExpired:
        raise KeyStoreError(f"The {STORE.called} gave no answer in {ANSWER_SECONDS} seconds. {STORE.window}") from None
    except OSError:
        raise KeyStoreError(f"The `{STORE.tool}` command did not start, so nothing was stored or read.") from None
    return answer.returncode, getattr(answer, kept)


class Keychain:
    """The login keychain of macOS."""
    called, tool = "keychain", "security"
    key_window = True  # store-key --window works here
    no_tool = "hub keeps keys in the macOS keychain, and this computer has no `security` command on its PATH."
    window = "If macOS shows a window, answer it on that Mac and run this again."
    unlock = "Unlock it in your own Terminal with `security unlock-keychain`, then run this again."
    to_delete = "To delete one, run its line:"

    def place(self, name):
        return ["-s", SERVICE, "-a", name]

    def holds(self, name):
        code, _printed = run_tool(["find-generic-password", *self.place(name)])
        if code not in (0, ITEM_MISSING):
            raise KeyStoreError(f"The keychain did not answer (code {code}). {self.unlock}")
        return code == 0

    def item(self, name):
        """What the item holds, or None when there is none."""
        code, printed = run_tool(["find-generic-password", *self.place(name), "-w"])
        if code == ITEM_MISSING:
            return None
        if code in (ASKING_NOT_ALLOWED, WRONG_PASSWORD):
            raise KeyStoreError(f"The keychain is locked. {self.unlock}")
        if code == WINDOW_CLOSED:
            raise KeyStoreError("The keychain's window was closed without a yes. Run this again and allow it.")
        if code != 0:
            raise KeyStoreError(f"The keychain did not give {name} (code {code}). {self.unlock}")
        return printed

    def put(self, name, item, replacing):
        """Write the item. `security -i` does not say whether that worked."""
        words = ["add-generic-password", *(["-U"] if replacing else []), *self.place(name), "-w", item]
        run_tool(["-i"], typed=f"{' '.join(words)}\n".encode("ascii"))

    def delete(self, name):
        """Delete the item. Returns what to say when it is still there after that."""
        code, _printed = run_tool(["delete-generic-password", *self.place(name)])
        return (f"The keychain did not delete {name} (code {code}), so it is still stored. Delete it in your own "
                f"Terminal with `{self.delete_line(name)}`")

    def delete_line(self, name):
        return " ".join([self.tool, "delete-generic-password", *self.place(name)])


class Keyring:
    """The keyring of a Linux desktop. secret-tool exits 1 for each failure, so only its search tells them apart."""
    called, tool = "keyring", "secret-tool"
    key_window = False
    no_tool = ("hub keeps keys in this computer's keyring, and there is no `secret-tool` command on its PATH. Install it "
               "with your package manager, as libsecret-tools on Debian and Ubuntu or libsecret on Fedora and Arch.")
    window = "If your desktop shows a window, answer it and run this again."
    unlock = "Unlock it on this computer's own screen, such as in its app for passwords, then run this again."
    to_delete = "To delete one, unlock the keyring if it is locked, and run its line:"

    def place(self, name):
        return ["service", SERVICE, "account", name]

    def holds(self, name):
        """search prints the value on stdout, which hub throws away. Its error text has a line for each attribute.

        In a keyring that is locked since the login, the attributes are hashes, so the name itself is not there.
        """
        code, text = run_tool(["search", *self.place(name)], errors=True)
        if code != 0:
            reason = ("This computer runs no keyring, such as GNOME Keyring or KWallet, so hub has no safe place for a key."
                      if b"org.freedesktop.secrets" in text else
                      "secret-tool could not reach a keyring. Most often there is no D-Bus session, as on a server or in "
                      "a container.")
            raise KeyStoreError(f"{reason} Nothing was stored or read. hub never writes a key to a plain file.")
        return any(line.startswith(b"attribute.") for line in text.splitlines())

    def item(self, name):
        """What the item holds, or None when there is none."""
        code, printed = run_tool(["lookup", *self.place(name)])
        if code == 0:
            return printed
        if not self.holds(name):
            return None
        raise KeyStoreError(f"The keyring did not give {name}. It is locked, or its window was closed. {self.unlock}")

    def put(self, name, item, replacing):
        """Write the item. secret-tool always replaces one with the same name, in one step.

        So a new name is looked up once more here, since another terminal may have stored it while this one waited for
        the paste. Then nothing is written, and hub finds the other value when it reads the item back.
        """
        if not replacing and self.holds(name):
            return
        code, _printed = run_tool(["store", f"--label={SERVICE} {name}", *self.place(name)], typed=item.encode("ascii"))
        if code != 0:
            raise KeyStoreError(f"The keyring did not take {name}. It is locked or not set up yet, or its window was "
                                f"closed. {self.unlock}")

    def delete(self, name):
        """Delete the item. Returns what to say when it is still there after that. No window opens for a locked one."""
        run_tool(["clear", *self.place(name)])
        return f"The keyring did not delete {name}, so it is still stored. It may be locked. {self.unlock}"

    def delete_line(self, name):
        return " ".join([self.tool, "clear", *self.place(name)])


STORE = Keychain() if sys.platform == "darwin" else Keyring()


def is_stored(name):
    """Whether the store holds the key. Neither the keychain nor GNOME Keyring shows a window for that, and hub
    never takes the value."""
    return STORE.holds(name)


def encoded(value):
    return ENCODING_MARK + base64.b64encode(value).decode("ascii")


def read(name):
    """The value as bytes."""
    printed = STORE.item(name)
    if printed is None:
        raise KeyStoreError(f"{name} is not in the {STORE.called}. Store it in your own Terminal with "
                            f"{shown_command('store-key')} {name}")
    mark, stored = printed[:len(ENCODING_MARK)], printed[len(ENCODING_MARK):].rstrip(b"\n")
    try:
        value = base64.b64decode(stored, validate=True) if mark == ENCODING_MARK.encode("ascii") else b""
    except binascii.Error:
        value = b""
    if not value.decode("utf-8", "replace").strip():
        raise KeyStoreError(f"{name} in the {STORE.called} was changed outside hub, so hub can not read it. Delete it "
                            f"with `{STORE.delete_line(name)}` and store it again.")
    return value


def replace(name, value):
    """Put a new value in the item in one step, so the old one stays when the store refuses, and read it back."""
    again = f"{shown_command('store-key')} {name}"
    try:
        STORE.put(name, encoded(value), replacing=True)
        came_back = read(name) == value
    except KeyStoreError as error:
        try:
            gone = not is_stored(name)
        except KeyStoreError:
            gone = False
        if gone:
            raise KeyStoreError(f"The {STORE.called} holds no {name} any more, neither the old value nor the new one. "
                                f"Store it with {again}") from None
        raise KeyStoreError(f"hub could not check which value {name} has now, the old one or the new one. {error} "
                            f"To be sure, run {again} --replace") from None
    if not came_back:
        raise KeyStoreError(f"The {STORE.called} did not take the new value, so {name} keeps its old one. Run {again} "
                            "--replace to try again.")


def remove(name):
    """Delete the key from the store, and then its name from the list.

    Returns whether the store held it, and a line for the user when the list was damaged, else None."""
    held = is_stored(name)
    if held:
        still_there = STORE.delete(name)
        if is_stored(name):
            raise KeyStoreError(still_there)
    elif name not in stored_names():
        raise KeyStoreError(f"No key is stored as {name}, so nothing was removed.")
    return held, forget_name(name)


def missing_names(names):
    """The listed names that the store does not hold. Neither the keychain nor GNOME Keyring shows a window for that."""
    return [name for name in names if not is_stored(name)]


def write(name, value):
    """Store a value under a name the store does not hold yet, and read it back."""
    replace_line = f"{shown_command('store-key')} {name} --replace"
    try:
        STORE.put(name, encoded(value), replacing=False)
        if STORE.item(name) is None:
            raise KeyStoreError(f"The {STORE.called} did not take it. Most often that means it is locked. {STORE.unlock}")
        came_back = read(name) == value
    except KeyStoreError as error:
        raise KeyStoreError(f"hub could not check that {name} was stored. {error} If hub then says that {name} is "
                            f"already stored, run {replace_line}") from None
    if not came_back:
        raise KeyStoreError(f"The {STORE.called} holds another value for {name}, so hub did not store yours. To put yours in "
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


def is_entry(name, entry):
    return is_key_name(name) and isinstance(entry, dict) and "stored" in entry


def is_names_list(data):
    listed = data.get("keys", {}) if isinstance(data, dict) else None
    return isinstance(listed, dict) and all(is_entry(name, entry) for name, entry in listed.items())


def stored_names():
    """{name: the time it was stored}, with only the entries that have the shape of one."""
    files = load_files()
    try:
        listed = (files.read_json(files.state_path(NAMES_FILE)) or {}).get("keys", {})
        return {name: str(entry["stored"]) for name, entry in sorted(listed.items()) if is_entry(name, entry)}
    except (OSError, ValueError, AttributeError):
        raise KeyStoreError(f"hub could not read {files.state_path(NAMES_FILE)}, which lists the names of your keys. "
                            f"The keys are in the {STORE.called} under {SERVICE}. If that file is damaged, "
                            "leave it there. The next key you store starts a new list.") from None


def names_to_change(files):
    """The names a change of the list starts from, and a line for the user when the list was damaged, else None.

    A damaged list is kept under another name, with the good names in the new one. So is an empty one, since that copy
    shows later that the list may lack names (may_lack_names). One that hub may not read stays as it is, with an
    OSError. Call it under the list's lock."""
    path = files.state_path(NAMES_FILE)
    try:
        names = stored_names()
    except KeyStoreError:
        names = None
    aside = files.set_aside_damaged(path, is_names_list)
    if aside is None:
        files.read_text(path)
        if names is not None:
            return names, None
        aside = f"{path}{files.BROKEN_MARK}{time.time_ns()}"
        os.replace(path, aside)
    return names or {}, (f"hub's list of key names was damaged, so hub wrote a new one. The old one is now {aside}. A key "
                         f"that key list no longer shows is still in the {STORE.called} under {SERVICE}, and with-key "
                         "still finds it by its name.")


def may_lack_names():
    """Whether the list is damaged now or was once, so a key the store holds may not be on it."""
    files = load_files()
    path = files.state_path(NAMES_FILE)
    return files.is_damaged(path, is_names_list) or bool(files.set_aside_copies(path))


def note_name(name):
    """Add a name to the list, with the time now. Returns a line for the user when the list was damaged, else None."""
    files = load_files()
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with files.locked("key-names.lock", wait=10):
            names, damaged = names_to_change(files)
            names[name] = now
            files.write_json(files.state_path(NAMES_FILE), {"keys": {each: {"stored": names[each]} for each in names}})
            return damaged
    except OSError:
        raise KeyStoreError(f"{name} is in the {STORE.called}, but hub could not add its name to "
                            f"{files.state_path(NAMES_FILE)}. `{STORE.delete_line(name)}` deletes it.") from None


def forget_name(name):
    """Take a name off the list. Returns a line for the user when the list was damaged, else None."""
    files = load_files()
    try:
        with files.locked("key-names.lock", wait=10):
            names, damaged = names_to_change(files)
            names.pop(name, None)
            files.write_json(files.state_path(NAMES_FILE), {"keys": {each: {"stored": names[each]} for each in names}})
            return damaged
    except OSError:
        raise KeyStoreError(f"{name} is not in the {STORE.called} any more, but hub could not take its name off "
                            f"{files.state_path(NAMES_FILE)}. Run this again.") from None


def delete_lines():
    """For hub's uninstall: how to delete each key without hub, or no line when none was stored."""
    try:
        names = stored_names()
    except KeyStoreError as error:
        return [str(error)]
    if not names:
        return []
    return [f"Your keys stay in the {STORE.called}, because they are yours. {STORE.to_delete}",
            *(f"  {STORE.delete_line(name)}" for name in names)]

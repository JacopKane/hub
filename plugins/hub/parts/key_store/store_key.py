#!/usr/bin/env python3
"""store-key: the user puts a key into the keychain of macOS or the keyring of Linux.

    ~/.local/state/claude-hub/store-key WEATHER_API_KEY
    ~/.local/state/claude-hub/store-key WEATHER_API_KEY --replace
    ~/.local/state/claude-hub/store-key WEATHER_API_KEY --window --for "the weather script. Get it at weather.example"

The second form puts a new value in the place of the stored one. The old value
is then gone, and hub keeps no copy. Until the store takes the new one, the old
one stays.

The prompt shows nothing while the key is pasted or typed. It reads key by key
with echo off, because a normal Terminal line stops at 1,024 bytes. Enter ends
the key. When more text follows the line break, the paste was not one key, so
hub reads the rest away, stores nothing, and no part of it reaches the shell.

With --window, also together with --replace, a window on the Mac's own screen
takes the key instead. A chat may run that form, because the key goes from the
window to hub, and the chat sees only the name and the length. The window shows
the line after --for, which says what the key is for and where to get it. A chat
has to give that line, because the user may not know the key by its name.

There is no way to give the value as a word, through a pipe or in the text of a
chat. Space around the key is left out, and hub says so. Each refusal is
one line with the fix. It repeats what was typed only when that has the form of
a name. It exits with 0 when the key is stored, 130 when the user stopped, and 1
for everything else.
"""
import os
import re
import select
import signal
import sys
import termios

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import key_items  # noqa: E402
import key_window  # noqa: E402
from key_items import KeyStoreError  # noqa: E402

REST_OF_PASTE_SECONDS = 0.3  # a paste arrives at once, so a longer quiet time means it ended
ENTER = (b"\r", b"\n")
ERASE = (b"\x7f", b"\x08")
CLEAR = b"\x15"  # Control U
REPLACE, WINDOW, FOR = "--replace", "--window", "--for"
LINE_BREAK = re.compile("[\r\n\u2028\u2029]")
MORE_LINES = ("The paste has more than one line, so nothing was stored. A key is one line. Copy only the key and run this "
              "again. Keep a key file as a file.")
STOP = (b"\x03", b"\x04", b"")  # Control C, Control D, and a terminal that closed
STOPPED = "Stopped. Nothing was stored."
TYPED_VALUE = ("If you typed the key itself, it may now be in your shell's history or in a chat, "
               "so make a new key to be safe.")
EXAMPLE_PURPOSE = "what the key is for, and where the user gets it"  # copied as it is, it counts as missing


class Stopped(Exception):
    """The user ended the prompt or the window without a key."""


def wanted_name(words):
    store_line = f"{key_items.shown_command('store-key')} NAME"
    if len(words) > 1:
        raise KeyStoreError(f"hub takes only the name of a key, and asks for the key itself after that. {TYPED_VALUE} "
                            f"Run {store_line}")
    if not words:
        raise KeyStoreError(f"Give the key a name, such as WEATHER_API_KEY. Run {store_line}")
    if not key_items.is_key_name(words[0]):
        raise KeyStoreError("A key's name has only capital letters, digits and _, starts with a letter and is at most "
                            f"100 long, such as WEATHER_API_KEY. {TYPED_VALUE}")
    return words[0]


def taken_purpose(words):
    """(what the key is for, or None without --for, and the other words)"""
    if FOR not in words:
        return None, words
    place = words.index(FOR)
    return " ".join(words[place + 1:place + 2]), words[:place] + words[place + 2:]


def read_hidden(prompt):
    """The bytes the user pasted or typed, up to Enter, with nothing shown."""
    terminal = sys.stdin.fileno()
    before = termios.tcgetattr(terminal)
    hidden = termios.tcgetattr(terminal)
    hidden[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
    hidden[6][termios.VMIN], hidden[6][termios.VTIME] = 1, 0
    typed = bytearray()
    try:
        termios.tcsetattr(terminal, termios.TCSAFLUSH, hidden)
        print(prompt, end="", file=sys.stderr, flush=True)
        while True:
            char = os.read(terminal, 1)
            if char in ENTER:
                break
            if char in STOP:
                raise Stopped
            if char == CLEAR:
                typed.clear()
            elif char in ERASE:
                while typed and typed.pop() & 0xC0 == 0x80:  # the later bytes of one character
                    pass
            else:
                typed += char
        rest = bytearray()
        while select.select([terminal], [], [], REST_OF_PASTE_SECONDS)[0]:
            piece = os.read(terminal, 4096)
            if not piece:
                break
            rest = rest or bytearray(piece.strip(b"\r\n"))
    finally:
        termios.tcsetattr(terminal, termios.TCSAFLUSH, before)
        print(file=sys.stderr)
    if rest:
        raise KeyStoreError(MORE_LINES)
    return bytes(typed)


def checked_text(value):
    """The value as text without the space around it, or the reason hub does not take it."""
    try:
        text = value.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise KeyStoreError("The paste is not plain text, so nothing was stored. Copy the key and run this "
                            "again.") from None
    if not text:
        raise KeyStoreError("The key is empty, so nothing was stored. Copy the key and run this again.")
    if LINE_BREAK.search(text):
        raise KeyStoreError(MORE_LINES)
    if len(text) < key_items.SHORTEST_VALUE:
        raise KeyStoreError(f"A key has at least {key_items.SHORTEST_VALUE} characters, because hiding a shorter one "
                            "would blank normal output. Nothing was stored. Copy the whole key and run this again.")
    if len(text.encode("utf-8")) > key_items.LONGEST_VALUE:
        raise KeyStoreError(f"A key has at most {key_items.LONGEST_VALUE:,} bytes, so nothing was stored. Keep a "
                            "longer one in a file.")
    if any(ord(char) < 32 or 127 <= ord(char) < 160 for char in text):
        raise KeyStoreError("The paste has a tab or another control character in it, so nothing was stored. Copy only "
                            "the key and run this again.")
    return text


def store(words):
    purpose, words = taken_purpose(words)
    purpose = None if purpose == EXAMPLE_PURPOSE else purpose
    replacing, by_window = REPLACE in words, WINDOW in words
    names = [word for word in words if word not in (REPLACE, WINDOW)]
    example = f" {FOR} '{EXAMPLE_PURPOSE}'"
    purpose_rule = f"{FOR} goes with {WINDOW} and takes {key_window.PURPOSE_FORM}. Nothing was stored."
    if len(names) > 1 and (purpose is not None or any(word.startswith(f"{FOR}=") for word in names)):
        raise KeyStoreError(f"Beside the options, hub takes only the name of a key. {purpose_rule} {TYPED_VALUE}")
    name = wanted_name(names)
    store_line = f"{key_items.shown_command('store-key')} {name}"
    own_line = f"Run this in your own Terminal: {store_line}{' ' + REPLACE if replacing else ''}"
    if purpose is not None and not (by_window and key_window.is_purpose(purpose)):
        raise KeyStoreError(purpose_rule)
    window = f" {WINDOW}{example if purpose else ''}" if by_window else ""
    old_stays = f" {name} keeps its old value." if replacing else ""
    if by_window and not key_items.STORE.key_window:
        raise KeyStoreError(f"hub has no window for keys on Linux. {own_line}")
    in_chat = key_items.load_files().in_tool_call()
    if not by_window and in_chat:
        without = f" without {WINDOW}" if key_items.STORE.key_window else ""
        raise KeyStoreError(f"A chat can not store a key{without}, because the key would stay in the chat. {own_line}")
    if not by_window and not sys.stdin.isatty():
        raise KeyStoreError(f"store-key reads the key from a terminal only, and there is none here. {own_line}")
    stored = key_items.is_stored(name)
    if stored and not replacing:
        raise KeyStoreError(f"{name} is already stored, and its value stays as it is. To put a new value in its place, "
                            f"run {store_line} {REPLACE}{window}")
    if replacing and not stored:
        raise KeyStoreError(f"The {key_items.STORE.called} holds no {name}, so there is nothing to replace. To store it, run "
                            f"{store_line}{window}")
    if by_window and in_chat and purpose is None:
        raise KeyStoreError("The window has to say what to paste, so nothing was stored. Run "
                            f"{store_line}{' ' + REPLACE if replacing else ''} {WINDOW}{example}")
    try:
        pasted = key_window.read_hidden(name, replacing, purpose) if by_window else read_hidden(
            f"Paste {'the new ' if replacing else ''}{name} and press Enter. Nothing shows while you paste: ")
        text = checked_text(pasted)
    except KeyStoreError as error:
        raise KeyStoreError(f"{error}{old_stays}") from None
    except key_window.NoWindow:
        raise KeyStoreError(f"The window did not open or gave no whole answer, so nothing was stored.{old_stays} {own_line}") from None
    except key_window.Cancelled as cancelled:
        raise Stopped(f"{cancelled}{old_stays}") from None
    except (Stopped, KeyboardInterrupt):
        raise Stopped(f"{STOPPED}{old_stays}") from None
    value = text.encode("utf-8")
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # so Control C can not cut a write that has begun
    (key_items.replace if replacing else key_items.write)(name, value)
    damaged_list = key_items.note_name(name)
    if value != pasted:
        print("The space around the key was left out.")
    print(f"{'Replaced' if replacing else 'Stored'} {name} ({len(text):,} characters). "
          f"{'The old value is gone. ' if replacing else ''}"
          f"Chats see only its name{' and its length' if by_window else ''}.")
    if damaged_list:
        print(damaged_list)


def main():
    try:
        store(sys.argv[1:])
    except KeyStoreError as error:
        print(f"store-key: {error}", file=sys.stderr)
        return 1
    except (Stopped, KeyboardInterrupt) as stopped:
        print(f"store-key: {str(stopped) or STOPPED}", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())

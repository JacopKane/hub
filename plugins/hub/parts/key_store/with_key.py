#!/usr/bin/env python3
"""with-key: run one command with stored keys in its environment, and hide them in what it prints.

    ~/.local/state/claude-hub/with-key WEATHER_API_KEY -- ./weather.sh today
    ~/.local/state/claude-hub/with-key GITHUB_TOKEN=WORK_TOKEN -- ./release.sh

The second form gives the stored WORK_TOKEN under the name GITHUB_TOKEN. When
any key can not be read, the command does not start and with-key exits with
125. A command that is not found gives 127, and one that may not run gives 126.
Otherwise the exit code is the command's own, or 128 and the signal's number.

stdin and signals go to the command. Its stdout and stderr each pass through
a Mask, which puts `[WEATHER_API_KEY hidden]` in place of the key. The mask also
finds a key whose special characters are written as in a URL or in JSON, such as
%7E or \\u007e for ~. It finds the key in shell quotes, with backslashes between
its characters, without the space around it, and in base64, also inside a longer
encoded text. It still finds a key after the echo of sh has turned each \\n in it
into a line break, and after a program that turns only \\n into one. It misses
such a key when fewer than 8 characters are left, or when the key also holds
\\c, \\e, \\x or a backslash before a digit from 1 to 7.
A key that the command cuts up, quotes twice, URL-encodes twice, changes or
encodes in another way, writes to a file or sends away is not hidden.

with-key ends when everything that holds the command's output has ended, so a
server the command leaves behind stays masked too. Once the command itself has
ended, a signal ends with-key after the output that is already there. When
another program still holds the output, the code is 128 and the signal's number.

This file loads only key_items.py and the standard library, and runs on Python
3.9, because a timer may start it with an old Python, such as the one macOS ships.
"""
import base64
import bisect
import contextlib
import functools
import itertools
import json
import os
import re
import select
import selectors
import signal
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import key_items  # noqa: E402
from key_items import KeyStoreError  # noqa: E402

NOT_STARTED, NOT_ALLOWED, NOT_FOUND = 125, 126, 127
VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
USAGE = "Use with-key KEY_NAME -- command, or with-key VARIABLE=KEY_NAME -- command."
PASSED_SIGNALS = ("SIGINT", "SIGQUIT", "SIGTERM", "SIGHUP", "SIGUSR1", "SIGUSR2")
FROM_THE_KEYBOARD = ("SIGINT", "SIGQUIT")
READ_SIZE = 65536
# A %XX, a \uXXXX, or two \uXXXX that make one character. A lone half of such a pair stays as it is.
ESCAPE = re.compile(rb"%HH|\\u(?:d[89ab]HH\\{1,8}ud[c-f]HH|dc[89a-f]H|(?!d[89a-f])HHHH)"
                    .replace(b"H", b"[0-9a-f]"), re.IGNORECASE)
HALF_ESCAPE = re.compile(rb"(?:%H?|\\ud[89ab]HH|(?:\\ud[89ab]HH)?\\{1,8}(?:uH{0,3})?)\Z"
                         .replace(b"H", b"[0-9a-f]"), re.IGNORECASE)
LONGEST_HALF = 18  # \ud83d, eight backslashes and the start of ude00
BACKSLASHES = re.compile(rb"(\\+)")
ESCAPE_OR_BACKSLASHES = re.compile(rb"(" + ESCAPE.pattern + rb"|\\+(?!u)|\\)", re.IGNORECASE)
ENCODED_BACKSLASHES = re.compile(rb"(?:%5c|\\u005c|\\)*", re.IGNORECASE)
ECHO_ESCAPE = re.compile(rb"\\(?:([abfnrtv\\])|0([0-7]{0,3}))")
ECHO_LETTERS = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v", b"\\": b"\\"}


def forms_of(value):
    """Every form of the value the mask looks for, as the bare text of a Reading.

    A shell or a script often drops the space around a value, and an unquoted $KEY also makes one space of several.
    A value can itself hold the characters %7E, so each form is there twice, as it is and decoded.
    What echo makes of a value is left out when it is too short to hide, such as abc for \\n\\n\\nabc. The same goes
    for what a program makes of it that turns only \\n into a line break.
    """
    printed, forms = {value}, set()
    for echoed in (echo_form(value).strip(), value.replace(rb"\n", b"\n").strip()):
        if len(b" ".join(echoed.split())) >= key_items.SHORTEST_VALUE:
            printed.add(echoed)
    for text in (one.decode("utf-8", "surrogateescape") for one in printed):
        stripped = text.strip()
        for spaced in {text, stripped, " ".join(stripped.split())}:
            forms.update(encoded_forms(spaced.encode("utf-8", "surrogateescape")))
    return {Reading(form, decode).bare for form in forms for decode in (False, True)} - {b""}


class Reading:
    """A text with its bare text, which is what the mask compares. That has no backslash, and with decode no escape."""

    def __init__(self, text, decode):
        self.text = text
        self.left_out = ESCAPE_OR_BACKSLASHES if decode else BACKSLASHES
        self.bare = (ESCAPE.sub(lambda found: meaning(found.group()), text) if decode else text).replace(b"\\", b"")

    @functools.cached_property
    def shifts(self):
        """The places in the bare text before which the text has more, and how much more it has by then."""
        parts = self.left_out.split(self.text)
        written = parts[1::2]
        parts[1::2] = [b"" if found.endswith(b"\\") else meaning(found).replace(b"\\", b"") for found in written]
        more = (len(found) - len(bare) for found, bare in zip(written, parts[1::2]))
        return list(itertools.accumulate(map(len, parts)))[:-1:2], [0, *itertools.accumulate(more)]

    def place_in_text(self, place):
        """Where a place in the bare text is in the text. A key starts before its first escape or backslash."""
        if place == len(self.bare) and not self.text.endswith((b"\\", b"c", b"C")):  # no backslash, %5C or \u005C
            return len(self.text)
        places, more = self.shifts
        return place + more[bisect.bisect_left(places, place)]


@functools.lru_cache(maxsize=4096)
def meaning(escape):
    """The bytes that a %XX, a \\uXXXX or a pair of them stands for."""
    if escape.startswith(b"%"):
        return bytes.fromhex(escape[1:].decode("ascii"))
    digits = re.sub(rb"[\\uU]", b"", escape).decode("ascii")
    return bytes.fromhex(digits).decode("utf-16-be", "surrogatepass").encode("utf-8", "surrogateescape")


def echo_form(value):
    """The value as the echo of dash and of macOS sh prints it, with a line break for each \\n in it."""
    return ECHO_ESCAPE.sub(
        lambda found: ECHO_LETTERS[found[1]] if found[1] else bytes([int(found[2] or b"0", 8) % 256]), value)


def encoded_forms(value):
    """The value, and the forms that the mask can not get by decoding a %XX or a \\uXXXX."""
    text = value.decode("utf-8", "surrogateescape")
    yield from (value, value.replace(b" ", b"+"), *shell_forms(value))
    in_json = json.dumps(text, ensure_ascii=False)[1:-1].encode("utf-8", "surrogateescape")  # a line break is \n
    yield from (in_json, in_json.replace(b" ", b"+"))
    for encode in (base64.b64encode, base64.urlsafe_b64encode):
        yield encode(value)
        yield from unchanging_base64(value, encode)


def shell_forms(value):
    """The value with the quotes that bash, dash, zsh and git add for a quote in it, and with bash's octal letters.

    The quotes at both ends are left out, because they differ and give nothing of the key away. The mask ignores
    the backslashes that a shell adds. A value that is quoted twice has no form here.
    """
    yield value.replace(b"'", rb"'\''").strip(b"'")  # bash
    yield re.sub(rb"['!]", rb"'\\\g<0>'", value).strip(b"'")  # git, as in GIT_TRACE
    yield re.sub(rb"'+", rb"""'"\g<0>"'""", value).strip(b"'")  # dash, which is sh on Debian and Ubuntu
    yield re.sub(rb"'+", lambda found: b"'" + rb"\'" * len(found.group()) + b"'", value).strip(b"'")  # zsh
    yield re.sub(rb"[\x80-\xff]", lambda found: b"\\%03o" % found.group()[0], value)  # \u00e9 in a plain locale


def unchanging_base64(value, encode):
    """The part of the base64 that stays the same inside a longer text, for each place the value can start.

    Three bytes become four characters of six bits, so a value starts 0, 1 or
    2 bytes into such a group. A character that also holds bits of the text
    before or after the value changes with that text, so it is left out.
    """
    for bytes_before in range(3):
        encoded = encode(b"\0" * bytes_before + value)
        first = -(-bytes_before * 8 // 6)
        after_last = (bytes_before + len(value)) * 8 // 6
        yield encoded[first:after_last]


class Mask:
    """Replaces the keys in one stream, also when a key arrives in pieces.

    It holds back only a tail that could still become a key, so a log streams.
    It looks for the keys in the text as it is, and in the text with each %XX and
    \\uXXXX decoded once. Both are compared without backslashes, because a
    program may put some before any character of a key.
    """

    def __init__(self, values):
        marks = {}
        self.end_in_backslash = [f"[{name} hidden]".encode("ascii") for name, value in values.items()
                                 if value.rstrip().endswith(b"\\")]
        for name, value in values.items():
            for form in forms_of(value):
                marks.setdefault(form, f"[{name} hidden]".encode("ascii"))
        self.marks = sorted(marks.items(), key=lambda mark: len(mark[0]), reverse=True)
        self.longest = max((len(form) for form in marks), default=0)
        # Programs do not encode A to Z or 0 to 9, so a key that starts with one never starts with an escape.
        self.can_start_encoded = any(not start[:1].isalnum() for start in (*marks, *values.values()))
        self.waiting = b""

    def found(self, reading):
        """[start, end, mark] of each key in the text of a reading."""
        for form, mark in self.marks:
            start = reading.bare.find(form)
            while start >= 0:
                end = reading.place_in_text(start + len(form))
                if mark in self.end_in_backslash:
                    end = ENCODED_BACKSLASHES.match(reading.text, end).end()
                yield [reading.place_in_text(start), end, mark]
                start = reading.bare.find(form, start + 1)

    def unfinished(self, bare):
        """Where a tail starts that could be the beginning of a key, or the end of the bare text.

        After a key that ends in a backslash more of them can still come, so then the whole key waits too.
        """
        earliest = len(bare)
        tail_start = max(0, len(bare) - self.longest)
        for form, mark in self.marks:
            start = bare.find(form[:1], tail_start, earliest)
            while start >= 0:
                if len(bare) - start < len(form) + (mark in self.end_in_backslash) and form.startswith(bare[start:]):
                    earliest = start
                    break
                start = bare.find(form[:1], start + 1, earliest)
        return earliest

    def readings(self, text, at_end=False):
        """The text as it is, and the text decoded, up to an escape that is cut off at the end."""
        yield Reading(text, decode=False)
        if b"%" in text or b"\\u" in text:
            half = None if at_end else HALF_ESCAPE.search(text, max(0, len(text) - LONGEST_HALF))
            yield Reading(text[:half.start()] if half else text, decode=True)

    def passed(self, piece, at_end=False):
        """What can be shown after this piece of output."""
        text = self.waiting + piece
        shown_until, places = len(text), []
        for reading in self.readings(text, at_end):
            places += self.found(reading)
            tail = self.unfinished(reading.bare)
            if tail < len(reading.bare) or len(reading.text) == len(text) or self.can_start_encoded:
                shown_until = min(shown_until, reading.place_in_text(tail))
        if at_end or len(text) - shown_until > READ_SIZE:  # no key is that long, so most of it is backslashes
            shown_until = len(text)
        shown, position = [], 0
        for start, end, mark in joined(places):
            if start < shown_until < end:
                shown_until = start
            if end <= shown_until:
                shown += [text[position:start], mark]
                position = end
        self.waiting = text[shown_until:]
        shown.append(text[position:shown_until])
        return b"".join(shown)

    def cut_off(self):
        """The mark for a tail held back when a signal stops with-key, because the rest of that key may still come."""
        tails = [reading.bare for reading in self.readings(self.waiting) if self.waiting]
        return next((mark for form, mark in self.marks for tail in tails if form in tail or form.startswith(tail)), b"")


def joined(places):
    """The places in order. Places that overlap become one."""
    apart = []
    for spot in sorted(places, key=lambda spot: (spot[0], -spot[1])):
        if apart and spot[0] < apart[-1][1]:
            apart[-1][1] = max(apart[-1][1], spot[1])
        else:
            apart.append(spot)
    return apart


def read_words(words):
    """({variable: key name}, the command's words).

    An error here repeats no word, because it could be a key. A word that has the form of a name passes, and when
    the store does not hold it, that error names it, so the user knows which key to store.
    """
    if "--" not in words:
        raise KeyStoreError(f"There is no -- before the command, so nothing ran. {USAGE}")
    split = words.index("--")
    wanted, command = words[:split], words[split + 1:]
    if not wanted or not command:
        raise KeyStoreError(f"with-key needs the name of a key and a command, so nothing ran. {USAGE}")
    names = {}
    for word in wanted:
        variable, separator, name = word.partition("=")
        name = name if separator else variable
        if not VARIABLE_NAME.fullmatch(variable) or not key_items.is_key_name(name):
            raise KeyStoreError("A word before -- is not the name of a key, so nothing ran. A name has only capital "
                                f"letters, digits and _. {USAGE} If the word was a key, make a new one to be safe.")
        names[variable] = name
    return names, command


def keyboard_reaches_the_command():
    """Whether Control C in this terminal already goes to the command too, as part of the same group."""
    try:
        terminal = os.open("/dev/tty", os.O_RDONLY | os.O_NOCTTY)
    except OSError:
        return False
    try:
        return os.tcgetpgrp(terminal) == os.getpgrp()
    except OSError:
        return False
    finally:
        os.close(terminal)


def start(command, environment, stopped_by, wake):
    """The running command, with each signal that reaches with-key passed on to it.

    Once the command has ended, a signal goes into stopped_by, and a byte into wake.
    """
    started, early = [], []

    def pass_on(number, _frame):
        if not started:
            early.append(number)
        elif started[0].poll() is not None:
            stopped_by.append(number)
            os.write(wake, b"\0")
        elif signal.Signals(number).name not in FROM_THE_KEYBOARD or not keyboard_reaches_the_command():
            started[0].send_signal(number)

    for name in PASSED_SIGNALS:
        if signal.getsignal(getattr(signal, name)) is not signal.SIG_IGN:  # nohup keeps its meaning
            signal.signal(getattr(signal, name), pass_on)
    process = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
    started.append(process)
    for number in early:
        process.send_signal(number)
    return process


def write_all(target, text, stopped_by):
    """Write it all, also when the reader is slow.

    Once a signal ends with-key, it gives up on a reader that takes nothing for a second.
    """
    rest = memoryview(text)
    while rest:
        if select.select([], [target], [], 1)[1]:
            with contextlib.suppress(BlockingIOError):  # another program filled the pipe first
                rest = rest[os.write(target, rest[:select.PIPE_BUF]):]
        elif stopped_by:
            raise TimeoutError


def show_output(process, values, stopped_by, woken):
    """Pass both output streams on through a mask each, and say whether both ended.

    Once a signal stops with-key, it takes only what is already there, at most one full pipe from each.
    """
    rounds_left, given_up = 2, False  # one for a full pipe, and one to see that it ended
    with selectors.DefaultSelector() as waiting:
        waiting.register(woken, selectors.EVENT_READ)
        for source, target in ((process.stdout, 1), (process.stderr, 2)):
            waiting.register(source, selectors.EVENT_READ, (target, Mask(values)))
        while len(waiting.get_map()) > 1 and rounds_left:
            if stopped_by:
                rounds_left -= 1
            for ready, _events in waiting.select():
                if ready.fd == woken:  # its byte stays unread, so after a signal no select waits for more
                    continue
                target, mask = ready.data
                piece = os.read(ready.fd, READ_SIZE)
                try:
                    write_all(target, mask.passed(piece, at_end=not piece), stopped_by)
                except OSError as error:  # nobody reads this stream any more, so the command hears it too
                    piece, given_up = b"", given_up or isinstance(error, TimeoutError)
                if not piece:
                    waiting.unregister(ready.fileobj)
                    ready.fileobj.close()
        for still_open in waiting.get_map().values():
            if still_open.fd != woken:
                target, mask = still_open.data
                with contextlib.suppress(OSError):
                    write_all(target, mask.cut_off(), stopped_by)
        return len(waiting.get_map()) == 1 and not given_up


def run(words):
    names, command = read_words(words)
    values = {name: key_items.read(name) for name in dict.fromkeys(names.values())}
    environment = dict(os.environb)
    for variable, name in names.items():
        environment[variable.encode("ascii")] = values[name]
    stopped_by = []
    woken, wake = os.pipe()
    try:
        process = start(command, environment, stopped_by, wake)
    except FileNotFoundError:
        print("with-key: The command was not found, so nothing ran.", file=sys.stderr)
        return NOT_FOUND
    except (OSError, ValueError):
        print("with-key: The command may not run as a program, so nothing ran.", file=sys.stderr)
        return NOT_ALLOWED
    if not show_output(process, values, stopped_by, woken):
        return 128 + stopped_by[0]
    code = process.wait()
    return code if code >= 0 else 128 - code


def fill_closed_numbers():
    """Open /dev/null for each of stdin, stdout and stderr that is closed, so no pipe of with-key gets its number."""
    while True:
        number = os.open(os.devnull, os.O_RDWR)
        if number > 2:
            return os.close(number)


def main():
    fill_closed_numbers()
    try:
        return run(sys.argv[1:])
    except KeyStoreError as error:
        print(f"with-key: {error}", file=sys.stderr)
        return NOT_STARTED
    except KeyboardInterrupt:
        return 128 + signal.SIGINT


if __name__ == "__main__":
    sys.exit(main())

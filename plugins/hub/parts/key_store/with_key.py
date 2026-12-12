#!/usr/bin/env python3
"""with-key: run one command with stored keys in its environment, and hide them in what it prints.

    ~/.local/state/claude-hub/with-key WEATHER_API_KEY -- ./weather.sh Berlin
    ~/.local/state/claude-hub/with-key GITHUB_TOKEN=WORK_TOKEN -- ./release.sh

The second form gives the stored WORK_TOKEN under the name GITHUB_TOKEN. When
any key can not be read, the command does not start and with-key exits with
125. A command that is not found gives 127, and one that may not run gives 126.
Otherwise the exit code is the command's own, or 128 and the signal's number.

stdin and signals go to the command. Its stdout and stderr each pass through
a Mask, which puts `[WEATHER_API_KEY hidden]` in place of the key, its URL and
JSON forms, its shell quotes and its base64, also inside a longer encoded text
and without the space around it. A key that the command cuts up, changes or
encodes in another way, writes to a file or sends away is not hidden.

with-key ends when everything that holds the command's output has ended, so a
server the command leaves behind stays masked too. Once the command itself has
ended, a signal ends with-key, with 128 and the signal's number.

This file loads only key_items.py and the standard library, and runs on Python
3.9, because a timer may start it with the Python that macOS ships.
"""
import base64
import contextlib
import json
import os
import re
import select
import selectors
import signal
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import key_items  # noqa: E402
from key_items import KeyStoreError  # noqa: E402

NOT_STARTED, NOT_ALLOWED, NOT_FOUND = 125, 126, 127
VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
USAGE = "Use with-key KEY_NAME -- command, or with-key VARIABLE=KEY_NAME -- command."
PASSED_SIGNALS = ("SIGINT", "SIGQUIT", "SIGTERM", "SIGHUP", "SIGUSR1", "SIGUSR2")
FROM_THE_KEYBOARD = ("SIGINT", "SIGQUIT")
READ_SIZE = 65536
# What printf %q puts a backslash before, in bash and in zsh.
BACKSLASHED = (rb"""[ "$&'()*;<>?[\\\]^`{|}!,]""", rb"""[ "$&'()*;<>?[\\\]^`{|}#]""")


def forms_of(value):
    """Every form of the value the mask looks for, as bytes.

    A shell or a script often drops the space around a value, and an unquoted $KEY also makes one space of several.
    """
    text = value.decode("utf-8", "surrogateescape")
    stripped = text.strip()
    forms = set()
    for spaced in {text, stripped, " ".join(stripped.split())}:
        forms |= encoded_forms(spaced.encode("utf-8", "surrogateescape"))
    return forms


def encoded_forms(value):
    text = value.decode("utf-8", "surrogateescape")
    forms = {value, *shell_forms(value)}
    for unchanged in ("", "/", "!'()*"):  # what Python, curl and JavaScript leave as it is
        quoted = urllib.parse.quote(value, safe=unchanged)
        for url_form in (quoted, quoted.replace("%20", "+")):
            forms.add(url_form.encode("ascii"))
            forms.add(re.sub("%[0-9A-F]{2}", lambda found: found.group().lower(), url_form).encode("ascii"))
    for only_ascii in (True, False):
        json_form = json.dumps(text, ensure_ascii=only_ascii)[1:-1]
        for written in (json_form, json_form.replace("/", "\\/")):
            forms.add(written.encode("utf-8", "surrogateescape"))
    for encode in (base64.b64encode, base64.urlsafe_b64encode):
        forms.add(encode(value))
        forms.update(unchanging_base64(value, encode))
    return forms


def shell_forms(value):
    """The value as sh, bash and zsh quote it in set -x, set, export -p and printf %q.

    The quotes at both ends are left out, because they differ and give nothing of the key away.
    """
    yield value.replace(b"'", rb"'\''").strip(b"'")  # bash
    yield re.sub(rb"'+", rb"""'"\g<0>"'""", value).strip(b"'")  # dash, which is sh on Debian and Ubuntu
    yield re.sub(rb"'+", lambda found: b"'" + rb"\'" * len(found.group()) + b"'", value).strip(b"'")  # zsh
    yield re.sub(rb'["$\\`]', rb"\\\g<0>", value)  # export -p in bash
    for backslashed in BACKSLASHED:
        yield re.sub(backslashed, rb"\\\g<0>", value)
    in_octal = re.sub(rb"[\\']", rb"\\\g<0>", value)  # bash, for a letter such as \u00e9 in a plain locale
    yield re.sub(rb"[\x80-\xff]", lambda found: b"\\%03o" % found.group()[0], in_octal)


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
    """

    def __init__(self, values):
        marks = {}
        for name, value in values.items():
            for form in forms_of(value):
                marks.setdefault(form, f"[{name} hidden]".encode("ascii"))
        self.marks = sorted(marks.items(), key=lambda mark: len(mark[0]), reverse=True)
        self.longest = max((len(form) for form in marks), default=0)
        self.waiting = b""

    def found(self, text):
        """[start, end, mark] of each place that holds a key, with places that overlap as one."""
        places = []
        for form, mark in self.marks:
            start = text.find(form)
            while start >= 0:
                places.append([start, start + len(form), mark])
                start = text.find(form, start + 1)
        joined = []
        for spot in sorted(places, key=lambda spot: (spot[0], -spot[1])):
            if joined and spot[0] < joined[-1][1]:
                joined[-1][1] = max(joined[-1][1], spot[1])
            else:
                joined.append(spot)
        return joined

    def unfinished(self, text):
        """Where a tail starts that could be the beginning of a key, or the end of the text."""
        earliest = len(text)
        tail_start = max(0, len(text) - self.longest + 1)
        for form, _mark in self.marks:
            start = text.find(form[:1], tail_start, earliest)
            while start >= 0:
                if len(text) - start < len(form) and form.startswith(text[start:]):
                    earliest = start
                    break
                start = text.find(form[:1], start + 1, earliest)
        return earliest

    def passed(self, piece, at_end=False):
        """What can be shown after this piece of output."""
        text = self.waiting + piece
        places = self.found(text)
        shown_until = len(text) if at_end else self.unfinished(text)
        for start, end, _mark in places:
            if start < shown_until < end:
                shown_until = start
        self.waiting = text[shown_until:]
        shown, position = [], 0
        for start, end, mark in places:
            if end <= shown_until:
                shown += [text[position:start], mark]
                position = end
        shown.append(text[position:shown_until])
        return b"".join(shown)

    def cut_off(self):
        """The mark for a tail held back when a signal stops with-key, because the rest of that key may still come."""
        tail = self.waiting
        return next((mark for form, mark in self.marks if tail and (form in tail or form.startswith(tail))), b"")


def read_words(words):
    """({variable: key name}, the command's words).

    An error here repeats no word, because it could be a key. A word that has the form of a name passes, and when
    the keychain does not hold it, that error names it, so the user knows which key to store.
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
    """Pass both output streams on through a mask each, until both end or a signal stops with-key."""
    with selectors.DefaultSelector() as waiting:
        waiting.register(woken, selectors.EVENT_READ)
        for source, target in ((process.stdout, 1), (process.stderr, 2)):
            waiting.register(source, selectors.EVENT_READ, (target, Mask(values)))
        while len(waiting.get_map()) > 1 and not stopped_by:
            for ready, _events in waiting.select():
                if ready.fd == woken:
                    continue
                target, mask = ready.data
                piece = os.read(ready.fd, READ_SIZE)
                try:
                    write_all(target, mask.passed(piece, at_end=not piece), stopped_by)
                except OSError:  # nobody reads this stream any more, so the command hears it too
                    piece = b""
                if not piece:
                    waiting.unregister(ready.fileobj)
                    ready.fileobj.close()
        for still_open in waiting.get_map().values():
            if still_open.fd != woken:
                target, mask = still_open.data
                with contextlib.suppress(OSError):
                    write_all(target, mask.cut_off(), stopped_by)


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
    show_output(process, values, stopped_by, woken)
    if stopped_by:
        return 128 + stopped_by[0]
    code = process.wait()
    return code if code >= 0 else 128 - code


def main():
    try:
        return run(sys.argv[1:])
    except KeyStoreError as error:
        print(f"with-key: {error}", file=sys.stderr)
        return NOT_STARTED
    except KeyboardInterrupt:
        return 128 + signal.SIGINT


if __name__ == "__main__":
    sys.exit(main())

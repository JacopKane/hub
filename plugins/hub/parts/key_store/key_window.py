"""The window on a Mac's own screen in which the user pastes a key, for store-key --window.

The window is AppleScript's `display dialog` with a hidden text field, shown by
macOS's own osascript. The script goes there on stdin, and the key comes back
through a pipe. So the key is in no command line, environment variable or file.

The script turns each end of the window into words of its own:

    typed <the text>  the user pressed the button that stores
    closed            `gave up`, which is true only when the time limit closed it
    cancelled         error -128, which is Cancel or Escape
    no window         any other error, such as -1713 over SSH

osascript adds one line break after that, also after a text that ends in one, so
hub takes off exactly one. Without that line break, or with an exit code other
than 0, the text may not be whole, so hub takes none of it and says that the
window did not open or gave no whole answer. Its error text is thrown away
unread.
"""
import re
import signal
import subprocess

import key_items

OSASCRIPT = "/usr/bin/osascript"
WINDOW_SECONDS = 100  # a chat's tool call ends after 120 when the chat sets no longer limit
GRACE_SECONDS = 5  # for an osascript that does not end by itself after that
STOPPING_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
TYPED = b"typed "
ASK_FIRST = "A chat asks the user before it opens the window again."
PURPOSE = re.compile(r"[ !#-\[\]-~]{1,200}")  # printable ASCII without " and \, which would end AppleScript's text
PURPOSE_FORM = ('one line in quotes, of at most 200 plain characters, with no " or \\, no double spaces and no - at the '
                "start")
# The window comes to the front also while the user types elsewhere, and then Enter may send half a sentence. A new key
# can be replaced, so Enter stores it. On replace the old value would be lost, so that takes a click.
ENTER_STORES = 'default button "Store" '
# activate brings osascript's window in front of the app the user is in, even a full screen one. Without it the
# window can open out of sight and close at its time limit.
SCRIPT = """\
try
    activate
    set reply to display dialog "{text}" with title "hub key store" default answer "" with hidden answer \
buttons {{"Cancel", "{button}"}} {enter}cancel button "Cancel" giving up after {seconds}
    if gave up of reply then return "closed"
    return "typed " & text returned of reply
on error number problem
    if problem is -128 then return "cancelled"
    return "no window"
end try
"""


class NoWindow(Exception):
    """The window did not open, or it gave no whole answer."""


class Cancelled(Exception):
    """The user closed the window without a key."""


def is_purpose(text):
    """Whether the window can show this line from a chat as it is. Extra spaces could push hub's own text away."""
    return bool(PURPOSE.fullmatch(text)) and text == " ".join(text.split()) and text[0] != "-"


def script(name, replacing, purpose):
    """The AppleScript. Only the name and the purpose come from outside. is_key_name and is_purpose have passed them,
    so they hold no quote."""
    parts = [f"hub asks for {'a new value for ' if replacing else 'the key '}{name}."]
    if purpose:
        parts.append(f"The chat says: {purpose}")
    if replacing:
        parts.append("Paste the new value below and click Replace. Enter does nothing here, because the old value will "
                     "be gone.")
    else:
        parts.append("Paste the key below and click Store or press Enter.")
    parts.append("It goes into this Mac's keychain. Chats see only the name and the length.")
    parts.append(f"Not sure what to paste? Click Cancel. {'The old value stays' if replacing else 'Nothing is stored'}, "
                 f"and you can ask in the chat. This window closes by itself after {WINDOW_SECONDS} seconds.")
    return SCRIPT.format(text="\\n\\n".join(parts), button="Replace" if replacing else "Store",
                         enter="" if replacing else ENTER_STORES, seconds=WINDOW_SECONDS)


def read_hidden(name, replacing, purpose):
    """The bytes the user pasted into the window. A signal that stops hub closes the window first."""
    started, stopped_by = [], []

    def stop(number, _frame):
        stopped_by.append(number)
        for process in started:
            process.kill()

    before = {number: signal.getsignal(number) for number in STOPPING_SIGNALS}
    for number, handler in before.items():
        if handler is not signal.SIG_IGN:  # nohup keeps its meaning
            signal.signal(number, stop)
    try:
        printed = run(script(name, replacing, purpose), started, stopped_by)
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if stopped_by:
        raise KeyboardInterrupt
    if not printed.endswith(b"\n"):
        raise NoWindow
    answer = printed[:-1]
    if answer.startswith(TYPED):
        return answer[len(TYPED):]
    if answer == b"cancelled":
        raise Cancelled(f"The window was cancelled, so nothing was stored. {ASK_FIRST}")
    if answer == b"closed":
        raise key_items.KeyStoreError(f"The window closed by itself after {WINDOW_SECONDS} seconds, so nothing was "
                                      f"stored. {ASK_FIRST}")
    raise NoWindow


def run(text, started, stopped_by):
    """What osascript printed for this script, or nothing when it failed. It never stays behind."""
    try:
        process = subprocess.Popen([OSASCRIPT], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL)
    except OSError:
        raise NoWindow from None
    with process:
        started.append(process)
        if stopped_by:  # the signal came before the window
            process.kill()
        try:
            printed = process.communicate(text.encode("ascii"), timeout=WINDOW_SECONDS + GRACE_SECONDS)[0]
            return printed if process.returncode == 0 else b""
        except subprocess.TimeoutExpired:
            return b"closed\n"
        finally:
            process.kill()

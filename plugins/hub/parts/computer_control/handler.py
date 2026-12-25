"""computer_control: points a shell call of cua-driver back to the computer tools, while the user blocks it.

The computer tools run cua-driver bounded away from blocked apps, and check each step
the user blocks. A chat that runs cua-driver itself skips both. While the user
turns on computer_control.blocks.driver_in_bash, this hook refuses cua-driver by
any path, in any letter case, with any command but --version, --help, status,
list-tools, describe and telemetry status. It also refuses `open` of the
CuaDriver app. By design it does not see python or node subprocesses, a
renamed copy of the binary, osascript, or a direct connection to the
launcher's daemon socket. With the block off, as it starts, it refuses nothing.

For computer unblock and computer reset it also leaves the pass with which the
chat that speaks for the user may run them once, as the key store's hook does
for key remove. An unblock of a shipped row always needs the user's words, and
while the user turns on computer_control.blocks.app_words, so does every
unblock and a reset that drops one of the user's blocks. computer_cli.py takes the pass, and
checks the words of the command against the user's newest message.
"""
import os
import re
import shlex

DRIVER = "cua-driver"
READ_ONLY = {"status", "list-tools", "describe", "help"}
READ_ONLY_OPTIONS = {"--version", "-V", "--help", "-h"}
WRAPPERS = {"sudo", "env", "exec", "command", "nohup", "time", "nice", "caffeinate"}
OPERATORS = set(";&|()<>")
NEEDS_WORDS = re.compile(r"\bcomputer\W+(?:unblock|reset)\b")
WORDS_PASS = "computer-words"  # the folder of the pass in hub's state, which computer_cli.py takes
BLOCKS = "computer_control.blocks."
DRIVER_IN_BASH, APP_WORDS = BLOCKS + "driver_in_bash", BLOCKS + "app_words"
REFUSAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "text", "bash_refused.md")


def refusal_text():
    with open(REFUSAL, encoding="utf-8") as handle:
        return handle.read().strip()


def segments(command):
    """The simple commands of a shell line, each as a list of words."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    found, current = [], []
    for word in lexer:
        if set(word) <= OPERATORS:
            found, current = found + [current], []
        else:
            current = current + [word]
    return [words for words in found + [current] if words]


def program_and_args(words):
    """The program a simple command runs, past variable settings and wrappers such as sudo, and its arguments."""
    rest = list(words)
    while rest and ("=" in rest[0] and not rest[0].startswith("=") or os.path.basename(rest[0]) in WRAPPERS
                    or (rest[0].startswith("-") and len(rest) < len(words))):
        rest = rest[1:]
    return (os.path.basename(rest[0]), rest[1:]) if rest else ("", [])


def runs_driver(arguments):
    """Whether the cua-driver arguments do more than read."""
    verbs = [word for word in arguments if not word.startswith("-")]
    if not verbs:
        return not all(word in READ_ONLY_OPTIONS for word in arguments)
    if verbs[0] == "telemetry":
        return verbs[1:2] != ["status"]
    return verbs[0] not in READ_ONLY


def opens_driver(arguments):
    return any("cuadriver" in word.lower().replace("-", "") or "trycua" in word.lower() for word in arguments)


def refuses(command):
    try:
        parts = segments(command)
    except ValueError:  # an unclosed quote: judge the words as they are
        parts = [command.split()]
    for words in parts:
        program, arguments = program_and_args(words)
        if program.lower() == DRIVER and runs_driver(arguments):  # a Mac disk ignores letter case
            return True
        if program.lower() == "open" and opens_driver(arguments):
            return True
    return False


def leave_words_pass(hook_input, flags):
    from hub import user_words  # only a call that could lift a block needs it
    session, transcript = hook_input.get("session_id"), hook_input.get("transcript_path")
    user_words.take_pass(WORDS_PASS, session)  # an earlier pass never serves a later call, such as one from an agent
    if isinstance(transcript, str) and user_words.speaks_for_user(hook_input, flags):
        user_words.leave_pass(WORDS_PASS, session, transcript)


def handle(event, hook_input, flags, answer):
    command = (hook_input.get("tool_input") or {}).get("command")
    if event != "PreToolUse" or not isinstance(command, str):
        return
    if NEEDS_WORDS.search(command):
        leave_words_pass(hook_input, flags)
    if flags.runs(DRIVER_IN_BASH) and refuses(command):
        answer.refuse(refusal_text())

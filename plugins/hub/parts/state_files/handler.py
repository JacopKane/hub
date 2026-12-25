"""state_files: refuses a new working-state file in a project's Claude folder.

The guarded folder is the folder of the chat's transcript, at any depth. A
new .md file there is refused when its name, split into words, has a state
word, such as notes, findings, progress or log. The check reads three ways a
file gets made:

- the Write tool;
- an Edit on a file that does not exist;
- plain shell forms with a literal path: >, >>, tee, touch, cp and mv,
  with quotes, ~, $HOME and a path relative to a cd earlier in the call.

These pass: existing files, the ledger (context_budget.store_size.ledger,
ledger.md by default, so hub's ledger append and a first open item can make
it), memory/, Claude Code's subagents/, tool-results/ and workflows/,
files that are not .md, and paths on the allowed list. A command with a quote
that never closes, such as a here-document with an apostrophe in its text, is
checked up to that quote. Any error goes to errors.log and the call runs.

No chat or agent changes the allowed list on its own. A shell call that runs
hub's set on the list is refused in every chat; the user's own set, typed
outside a chat, fires no hook. The guard reads allow-file as hub's command
when the call names hub's step, even with quotes inside its name, or when
a word could stand in for it, such as a variable or a pattern: a word
before allow-file that is not an option, or any word of another command in
the same call. A search or another program with a verb of that name runs.
The allow-file command runs only in the coordinator chat, or in an interactive
main chat while no coordinator chat runs, never from an agent, and only
when its --words name the path and are the user's own: a prompt typed in
this chat, or an answer picked in this chat's question dialog, read from the
last part of its transcript. Words that only an assistant wrote, or that
came in a message from another chat, do not count.

No chat or agent lowers the guard on its own either. A shell call that runs
hub's off or set to off on a state_files flag, or an undo that would turn one
off or put a path back on the allowed list, is refused. The coordinator chat,
or an interactive main chat while no coordinator chat runs, may run it when
the user's newest message there, typed or picked in its dialog, names the
state files guard and holds no word that could take it back, such as no,
keep or undo. A word like that in another answer of the same dialog refuses
it too. An agent may not, and neither may a background chat that
is not the coordinator. An on passes. The user's own off, set or undo, typed
outside a chat, fires no hook.

Like every hub check, this is a hint, not a boundary: a chat could still
write hub's settings file itself. A brief on the command line that starts an
interactive chat also looks like words the user typed there.
"""
import os
import re
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files  # noqa: E402
from hub.user_words import any_takes_back, coordinator, loaded, newest_texts, speaks_for_user, user_texts  # noqa: E402

PART = "state_files"
CHECK = f"{PART}.check"
ALLOWED = f"{PART}.allowed"
ALLOW_COMMAND = "allow-file"
STEP_NAME = "hub_switch"  # hub's step, in the call's text or in a word after quotes are taken out
STAND_IN_SIGNS = "$*?`[{"  # a word with one of these could name hub's step without its name
OPTION_STAND_IN_SIGNS = "$`"  # an option can still carry the step's path, as env -S'python3 $S' does
STATE_WORDS = frozenset(["notes", "state", "findings", "ledger", "roadmap", "progress", "log", "map", "todo",
                         "status", "facts", "rules"])
PASSING_FOLDERS = frozenset(["memory", "subagents", "tool-results", "workflows"])
NAME_WORDS = re.compile(r"[a-z]+")
WRITERS = frozenset([">", ">>", ">|", "&>", "&>>"])
SEPARATORS = frozenset([";", "&&", "||", "|", "&", "(", ")", "\n"])
HOME_VARIABLE = re.compile(r"^\$(?:HOME\b|\{HOME\})")
# One piece of a shell command. A word is made of the quoted, escaped, hash and plain pieces that touch.
PIECE = re.compile(r"""(?P<space>[ \t\r]+)|(?P<newline>\n)|(?P<signs>[();<>|&]+)|'(?P<single>[^']*)'"""
                   r"""|"(?P<double>[^"\\]*(?:\\.[^"\\]*)*)"|\\(?P<escaped>.)|(?P<hash>\#)"""
                   r"""|(?P<plain>[^ \t\r\n();<>|&'"\\\#]+)""", re.DOTALL)
ESCAPED_IN_DOUBLE = re.compile(r'\\(["\\\n])')


def handle(event, hook_input, flags, answer):
    if event != "PreToolUse" or not flags.runs(CHECK):
        return
    tool_input = hook_input.get("tool_input") or {}
    tool = hook_input.get("tool_name")
    if tool == "Bash":
        text = change_refusal(hook_input, flags, tool_input.get("command"))
        if text:
            answer.refuse(text)
            answer.signal(CHECK, "refused")
            return
    folder = project_folder(hook_input)
    if folder is None:
        return
    if tool == "Write" or tool == "Edit":
        paths = [tool_input.get("file_path")]
    elif tool == "Bash":
        paths = shell_targets(tool_input.get("command"), hook_input.get("cwd"))
    else:
        return
    passing = passing_paths(folder, flags)
    for path in paths:
        if isinstance(path, str) and refused(path, folder, passing):
            text = flags.text(f"{PART}.refusal")
            answer.refuse(text.replace("{path}", path)
                          .replace("{ledger}", os.path.join(folder, ledger_name(flags)))
                          .replace("{memory}", os.path.join(folder, "memory"))
                          .replace("{coordinator}", coordinator().coordinator_name(flags)))
            answer.signal(CHECK, "refused")
            return


def allow_command():
    """The allow-file command's module, for its path and words rules."""
    return loaded("allow_cli", os.path.join(os.path.dirname(os.path.abspath(__file__)), "allow_cli.py"))


# the allowed list: only the user's own words add a path

def change_refusal(hook_input, flags, command):
    """The refusal for a shell call that changes the allowed list without the user's words, or that lowers
    the guard without them, or None."""
    found = readings(command)
    names_step = isinstance(command, str) and (STEP_NAME in command or any(
        STEP_NAME in word for segments in found for words in segments for word in words))
    for segments in found:
        for words in segments:
            if ALLOW_COMMAND in words and (names_step or stands_in_for_step(words, segments)):
                text = allow_file_refusal(hook_input, flags, words[words.index(ALLOW_COMMAND) + 1:])
            elif "set" in words and ALLOWED in words[words.index("set") + 1:]:
                text = change_text(flags)
            elif lowers_guard(words):
                text = lower_refusal(hook_input, flags)
            else:
                text = None
            if text:
                return text
    return None


def stands_in_for_step(words, segments):
    """Whether a word of the call could stand in for hub's step, such as "$S" or a pattern like hub_[s]witch.py:
    a word before allow-file in its own simple command, or any word of another simple command, since a pipe,
    a set -- or a $( ) can carry the verb and the step's path from one to the other. An option before
    allow-file counts only for a variable or a backtick, so --include=*.py stays harmless."""
    before = [(word, OPTION_STAND_IN_SIGNS if word.startswith("-") else STAND_IN_SIGNS)
              for word in words[:words.index(ALLOW_COMMAND)]]
    others = [(word, STAND_IN_SIGNS) for segment in segments if segment is not words for word in segment]
    return any(sign in word for word, signs in before + others for sign in signs)


# lowering the guard: only the user's own step, or the chat that speaks for the user with their newest words

SWITCH_PROGRAM = "hub_switch.py"
SWITCH_OPTIONS_WITH_VALUE = ("--scope", "--because-of-bug")
NAMES_GUARD = re.compile(r"state[\s_-]*files?(?![a-z])", re.IGNORECASE)


def guard_flag(flag_id):
    return isinstance(flag_id, str) and (flag_id == PART or flag_id.startswith(PART + "."))


def takes_value(argument):
    """Whether the next word is this option's value. The step takes a shortened option too, such as --because."""
    return len(argument) > 2 and any(option.startswith(argument) for option in SWITCH_OPTIONS_WITH_VALUE)


def switch_words(words):
    """The verb and its plain words when the simple command runs hub's switch step, else None."""
    for index, word in enumerate(words):
        if os.path.basename(word) == SWITCH_PROGRAM:
            plain, rest = [], iter(words[index + 1:])
            for argument in rest:
                if takes_value(argument):
                    next(rest, None)
                elif not argument.startswith("-"):
                    plain.append(argument)
            return plain or None
    return None


def lowers_guard(words):
    """Whether hub's off, set or undo in these words would lower a state_files flag."""
    plain = switch_words(words)
    if not plain:
        return False
    verb, arguments = plain[0], plain[1:]
    if verb == "off":
        return bool(arguments) and guard_flag(arguments[0])
    if verb == "set":
        return len(arguments) == 2 and guard_flag(arguments[0]) and arguments[1] == "off"
    if verb == "undo":
        return undo_lowers(arguments[0] if arguments else None)
    return False


def undo_lowers(line_id):
    """Whether undoing this change, or the newest one, would turn a state_files flag off or add a path back."""
    from hub import history
    try:
        line = history.undoable(line_id) if line_id else history.last_undoable()
    except ValueError:
        return False  # the switch step itself says why it can not undo
    if not line or not guard_flag(line.get("flag")):
        return False
    old, new = line.get("old"), line.get("new")
    if isinstance(old, list):
        return any(item not in (new if isinstance(new, list) else []) for item in old)
    return old == "off" and new != "off"


def lower_refusal(hook_input, flags):
    """The chat that speaks for the user lowers the guard when a text of the user's newest message there names it
    and no text of that message may take it back, as "Keep the state files guard on" does, or a "No" picked for
    another question of the same dialog."""
    if not speaks_for_user(hook_input, flags):
        return change_text(flags)
    transcript = hook_input.get("transcript_path")
    try:
        texts = newest_texts(transcript) if isinstance(transcript, str) else []
    except OSError:
        texts = []
    if any(NAMES_GUARD.search(text) for text in texts) and not any_takes_back(texts):
        return None
    return change_text(flags)


def change_text(flags, path=None):
    """The one line for every refused change to the guard. It names the path when allow-file was tried with one."""
    return (flags.text(f"{PART}.change_refusal")
            .replace("{coordinator}", coordinator().coordinator_name(flags))
            .replace("{path}", path or "the file's path"))


def allow_file_refusal(hook_input, flags, words):
    """allow-file runs in the chat that speaks for the user, with the user's own words that name the path."""
    if not speaks_for_user(hook_input, flags):
        return change_text(flags)
    allow = allow_command()
    found = allow.arguments(words)
    full = allow.usable(found[0]) if found else None
    if full is None:
        return change_text(flags, found[0] if found else None)
    quoted = found[1]
    if "$" in quoted or "`" in quoted or not allow.names(quoted, full) or not user_wrote(hook_input, quoted):
        return change_text(flags, full)
    return None


def user_wrote(hook_input, quoted):
    """Whether the words are in a prompt the user typed in this chat, or in an answer picked in its dialog."""
    transcript = hook_input.get("transcript_path")
    if not isinstance(transcript, str):
        return False
    try:
        texts = user_texts(transcript)
    except OSError:
        return False
    wanted = " ".join(quoted.split())
    return any(wanted in " ".join(text.split()) for text in texts)


def project_folder(hook_input):
    transcript = hook_input.get("transcript_path")
    if not isinstance(transcript, str) or not os.path.isabs(transcript):
        return None
    return os.path.normpath(os.path.dirname(transcript))


def ledger_name(flags):
    record = flags.record("context_budget.store_size.ledger") or {}
    return os.path.basename(str(record.get("value") or "ledger.md"))


def passing_paths(folder, flags):
    """The full paths that pass even when new: the ledger and the allowed list."""
    passing = {os.path.join(folder, ledger_name(flags))}
    for path in flags.value(f"{PART}.allowed") or []:
        if isinstance(path, str):
            passing.add(full_path(path, None))
    return {path for path in passing if path}


def refused(path, folder, passing):
    path = full_path(path, None)
    if not path or os.path.exists(path) or path in passing:
        return False
    relative = os.path.relpath(path, folder)
    parts = relative.split(os.sep)
    if relative.startswith("..") or parts[0] in PASSING_FOLDERS:
        return False
    name = parts[-1].lower()
    if not name.endswith(".md"):
        return False
    return bool(STATE_WORDS.intersection(NAME_WORDS.findall(name[:-3])))


def full_path(path, cwd):
    if not path:
        return None
    if path == "~" or path.startswith("~/"):
        path = files.home() + path[1:]
    path = HOME_VARIABLE.sub(lambda match: files.home(), path)
    if "$" in path or "`" in path:
        return None
    if not os.path.isabs(path):
        if not cwd:
            return None
        path = os.path.join(cwd, path)
    return os.path.normpath(path)


def readings(command):
    """The segments of a shell call, read in two ways. The guard refuses a call when either way gives it a reason.

    The first way takes the call as one line and stops at the first #. The second reads comments and continued
    lines as the shell does. The first way stays because it catches a few calls that the second lets pass.
    """
    if not isinstance(command, str):
        return []
    ways = (False, True) if "#" in command or "\\\n" in command else (False,)
    return [segments(tokens(command, as_the_shell)) for as_the_shell in ways]


def tokens(command, as_the_shell):
    """The words and signs of a command, up to the first quote that never closes. readings explains the two ways.

    This does not use shlex, which is slow on a long quoted text."""
    if not as_the_shell:
        command = command.replace("\n", " ; ")
    found, word, position = [], None, 0  # word holds the pieces of the word that is open
    while position < len(command):
        piece = PIECE.match(command, position)
        if piece is None:
            return found
        kind, text, position = piece.lastgroup, piece[piece.lastgroup], piece.end()
        if kind in ("space", "newline", "signs"):
            if word is not None:
                found.append("".join(word))
            word = None
            if kind != "space":
                found.append(";" if kind == "newline" else text)
        elif kind == "hash" and (word is None or not as_the_shell):  # a comment, up to the end of its line
            line_end = command.find("\n", position)
            position = len(command) if line_end == -1 else line_end
        elif kind == "escaped" and text == "\n":
            continue  # the next line goes on with this one
        else:
            if kind == "double":
                text = ESCAPED_IN_DOUBLE.sub(lambda escape: escape[1].strip("\n"), text)
            word = [] if word is None else word
            word.append(text.replace("\n", " ; "))
    return found if word is None else found + ["".join(word)]


def segments(tokens_found):
    """The words of each simple command, in order."""
    found, segment = [], []
    for token in tokens_found + [";"]:
        if token in SEPARATORS or set(token) <= set(";&|()"):
            if segment:
                found.append(segment)
            segment = []
        else:
            segment.append(token)
    return found


def shell_targets(command, cwd):
    """The literal paths the plain shell forms in a command would write."""
    targets = []
    for found in readings(command):
        folder = cwd
        for words in found:
            folder = segment_targets(words, folder, targets)
    return targets


def segment_targets(words, cwd, targets):
    """Adds the paths one simple command writes to targets, and returns the folder after it."""
    plain = []
    index = 0
    while index < len(words):
        word = words[index]
        if word.lstrip("0123456789") in WRITERS and index + 1 < len(words):
            targets.append(full_path(words[index + 1], cwd))
            index += 2
            continue
        if word.lstrip("0123456789") in ("<", "<<", "<<<", ">&", "<&"):
            index += 2
            continue
        plain.append(word)
        index += 1
    if not plain:
        return cwd
    name, arguments = os.path.basename(plain[0]), [word for word in plain[1:] if not word.startswith("-")]
    if name == "cd" and arguments:
        return full_path(arguments[0], cwd) or cwd
    if name in ("tee", "touch"):
        targets.extend(full_path(word, cwd) for word in arguments)
    elif name in ("cp", "mv") and len(arguments) >= 2:
        destination = full_path(arguments[-1], cwd)
        if destination and (os.path.isdir(destination) or arguments[-1].endswith("/")):
            targets.extend(os.path.join(destination, os.path.basename(source)) for source in arguments[:-1])
        else:
            targets.append(destination)
    return cwd

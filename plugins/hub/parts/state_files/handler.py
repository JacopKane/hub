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
files that are not .md, and paths on the allowed list. A command the reader
can not split passes. Any error goes to errors.log and the call runs.

No chat or agent changes the allowed list on its own. A shell call that runs
hub's set on the list is refused in every chat; the user's own set, typed
outside a chat, fires no hook. The allow-file command runs only in the
coordinator chat, or in an interactive main chat while no coordinator chat
runs, never from an agent, and only when its --words name the path and are
the user's own: a prompt typed in this chat, or an answer picked in this
chat's question dialog, read from the last part of its transcript. Words that
only an assistant wrote, or that came in a message from another chat, do not
count.

No chat or agent lowers the guard on its own either. A shell call that runs
hub's off or set to off on a state_files flag, or an undo that would turn one
off or put a path back on the allowed list, is refused. The coordinator chat,
or an interactive main chat while no coordinator chat runs, may run it when
the user's newest message there, typed or picked in its dialog, names the
state files guard. An agent may not, and neither may a background chat that
is not the coordinator. An on passes. The user's own off, set or undo, typed
outside a chat, fires no hook.

Like every hub check, this is a hint, not a boundary: a chat could still
write hub's settings file itself. A brief on the command line that starts an
interactive chat also looks like words the user typed there.
"""
import importlib.util
import os
import re
import shlex
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import closed_chats, files, prompts  # noqa: E402

PART = "state_files"
CHECK = f"{PART}.check"
ALLOWED = f"{PART}.allowed"
ALLOW_COMMAND = "allow-file"
TRANSCRIPT_TAIL = 8 * 1024 * 1024  # the user's words are looked for this far back in the transcript
DIALOG = "AskUserQuestion"
STATE_WORDS = frozenset(["notes", "state", "findings", "ledger", "roadmap", "progress", "log", "map", "todo",
                         "status", "facts", "rules"])
PASSING_FOLDERS = frozenset(["memory", "subagents", "tool-results", "workflows"])
NAME_WORDS = re.compile(r"[a-z]+")
WRITERS = frozenset([">", ">>", ">|", "&>", "&>>"])
SEPARATORS = frozenset([";", "&&", "||", "|", "&", "(", ")", "\n"])
HOME_VARIABLE = re.compile(r"^\$(?:HOME\b|\{HOME\})")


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


LOADED = {}


def loaded(name, path):
    """A module loaded by path once per call, so the logic of another part or command keeps one copy."""
    if name not in LOADED:
        spec = importlib.util.spec_from_file_location(f"hub_part_state_files_{name}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        LOADED[name] = module
    return LOADED[name]


def part_module(name):
    return loaded(name, os.path.join(files.PARTS_DIR, name, "handler.py"))


def coordinator():
    return part_module("coordinator")


def allow_command():
    """The allow-file command's module, for its path and words rules."""
    return loaded("allow_cli", os.path.join(os.path.dirname(os.path.abspath(__file__)), "allow_cli.py"))


# the allowed list: only the user's own words add a path

def change_refusal(hook_input, flags, command):
    """The refusal for a shell call that changes the allowed list without the user's words, or that lowers
    the guard without them, or None."""
    for words in segments(command):
        if ALLOW_COMMAND in words:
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


def speaks_for_user(hook_input, flags):
    """Whether this is the coordinator chat, or an interactive main chat while no coordinator chat runs.

    An agent never is. Nobody types in a background chat or a claude -p run, so neither counts. The chat
    listing must show the chat as interactive. A chat it leaves out, or a listing that fails, does not count."""
    if hook_input.get("agent_id"):
        return False
    has_coordinator = flags.runs("coordinator")
    if has_coordinator and coordinator().is_coordinator(hook_input, flags):
        return True
    from hub import sessions  # only a change to the guard needs it, not every call this hook checks
    rows = [row for row in sessions.listing(max_age=0) or [] if isinstance(row, dict)]
    if has_coordinator and any(sessions.same_name(row.get("name"), coordinator().coordinator_name(flags))
                               and sessions.live_chat(row) for row in rows):
        return False  # a coordinator in the background counts too, which mail's own check leaves out
    session = hook_input.get("session_id")
    if sessions.is_print_run((sessions.record(session) or {}).get("args")):
        return False
    return any(row.get("sessionId") == session and row.get("kind") == "interactive" for row in rows)


def lower_refusal(hook_input, flags):
    """The chat that speaks for the user lowers the guard when the user's newest message there names it."""
    if not speaks_for_user(hook_input, flags):
        return change_text(flags)
    transcript = hook_input.get("transcript_path")
    try:
        texts = user_texts(transcript) if isinstance(transcript, str) else []
    except OSError:
        texts = []
    if texts and NAMES_GUARD.search(texts[-1]):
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


def user_texts(transcript):
    """The user's own text in the transcript's last part: typed prompts and the answers picked in a dialog.

    A record Claude Code marks as meta or as a compaction summary, a prompt with a chat's or hub's mark,
    and a dialog's questions, which the assistant wrote, are left out."""
    asked, texts = set(), []
    for record in closed_chats.tail_records(transcript, [b'"user"', DIALOG.encode()], TRANSCRIPT_TAIL):
        content = (record.get("message") or {}).get("content")
        if record.get("type") == "assistant" and isinstance(content, list):
            asked.update(item.get("id") for item in content
                         if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") == DIALOG)
            continue
        if record.get("type") != "user" or record.get("isMeta") or record.get("isCompactSummary") \
                or record.get("isSidechain"):
            continue
        if isinstance(content, str):
            if prompts.typed(content):
                texts.append(content)
            continue
        if not isinstance(content, list):
            continue
        results = [item for item in content if isinstance(item, dict) and item.get("type") == "tool_result"]
        if results:
            picked = record.get("toolUseResult")
            if any(item.get("tool_use_id") in asked for item in results) and isinstance(picked, dict) \
                    and isinstance(picked.get("answers"), dict):
                texts.extend(answer for answer in picked["answers"].values() if isinstance(answer, str))
            continue
        typed = "".join(item.get("text", "") for item in content if isinstance(item, dict)
                        and item.get("type") == "text" and isinstance(item.get("text"), str))
        if typed and prompts.typed(typed):
            texts.append(typed)
    return texts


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


def segments(command):
    """The words of each simple command in a shell call, in order. [] when it can not be split."""
    if not isinstance(command, str):
        return []
    try:
        lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.wordchars += "~$/{}.-+=:@%,"
        tokens = list(lexer)
    except ValueError:
        return []
    found, segment = [], []
    for token in tokens + [";"]:
        if token in SEPARATORS or set(token) <= set(";&|()"):
            if segment:
                found.append(segment)
            segment = []
        else:
            segment.append(token)
    return found


def shell_targets(command, cwd):
    """The literal paths the plain shell forms in a command would write. [] when it can not be split."""
    targets = []
    for words in segments(command):
        cwd = segment_targets(words, cwd, targets)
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

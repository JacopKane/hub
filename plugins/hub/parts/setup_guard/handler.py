"""setup_guard: keeps a hub maintainer's new hub features out of their personal Claude config repo.

The handler loads only while the hub_repo option is set (the handler spec's
needs). It reads the Bash command with its own small shell reader, which
follows cd, git -C, the message in a heredoc, $HOME and a variable that the
same call set to a plain value before, then checks each git add,
git commit, git push and gh pr create in the call:

- A commit in a clone or worktree of the config folder's repo is stopped
  when it adds or changes a file under hooks/, scripts/, agents/, commands/
  or skills/<name>/ (unless the name matches personal_skills), and its
  message has no Personal-because: line. A Retires: line passes changes to
  files the parent commit already has, never a new file. Deletions and
  *.work.md files always pass. Files a git add earlier in the same call
  would stage count too.
- A push to the config repo's origin is stopped when the branch, since it
  left the default branch, carries such a file and no commit that touches it
  has the line. Files the upstream branch already carries do not count.

A command the reader can not follow for sure passes, with the check's
unreadable signal. So does one that meets an error in the guard itself, which
goes to errors.log. A variable set
where the shell may not get to, such as after || or in an if, still counts with
its value, and the call gets the signal too.

A command that is too long, nested too deep or too slow to check (see TooMuch)
is stopped when it names a commit, a push or gh pr create. That holds in any
repo, since the guard can not tell which one it means. The text says to run git
alone.
"""
import collections
import fnmatch
import os
import re
import subprocess
import time

from hub import claims, files, links

PART = "setup_guard"
CHECK = f"{PART}.check"
GUARDED_FOLDERS = frozenset(["hooks", "scripts", "agents", "commands"])
PERSONAL = re.compile(r"^[ \t]*Personal-because:[ \t]*\S", re.IGNORECASE | re.MULTILINE)
RETIRES = re.compile(r"^[ \t]*Retires:[ \t]*\S", re.IGNORECASE | re.MULTILINE)
MENTIONS_GIT = re.compile(r"\b(?:git|gh)\b")
NAMES_A_STEP = re.compile(r"\b(?:commit|push|pr\s+create)\b")
QUOTING = re.compile(r"\\\n|['\"\\]")  # what the shell takes out of a word, so git 'comm'it is found too
# Far above what a person or a chat writes, and low enough that the guard stays fast.
DEEPEST = 100  # groups, bodies and ( ) in each other, and scripts in each other
MOST_COMMANDS = 10_000
LONGEST_VALUE = 100_000  # characters in a variable, since A="$B$B" in a row doubles it each time
TOO_MUCH_TEXT = ("hub's setup guard stopped this command. It is a check for hub maintainers, not a safety refusal. The "
                 "command is too long, nested too deep or too slow to check, and it names a commit or a push. Run git "
                 "commit, git push or gh pr create in a call of its own. To run the command as it is, the user can say "
                 "\"turn off the setup guard\" in the coordinator chat.")
LONGEST_CHECK = 8  # seconds. The hook ends after 15, and a call whose check was cut off would run unchecked
LEAST_READING = 2  # seconds the reader always gets, so a slow git lookup before it never stops a lone git commit
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
GIT_TIMEOUT = 10
GIT_LOCATION_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
REDIRECTION = re.compile(r"&>>?|<<<|<<-|<<|<>|<&|>&|>>|>\||<|>")
FD_REDIRECTION = re.compile(r"\d+(?=[<>])")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-]")
GLOB = re.compile(r"[*?\[]")
SPLITS = re.compile(r"[\s*?\[]")
WORD_END = " \t\n;&|()<>"
# Words that come before the real command and change nothing the guard reads.
PREFIX_WORDS = frozenset(["{", "}", "!", "if", "then", "else", "elif", "do", "while", "until", "time", "command",
                          "exec", "nohup", "builtin"])
# Programs that run the command after their own options, each with the options that take the next word as a value.
RUNNERS = {"time": ("-o", "-f", "--output", "--format"), "command": (), "exec": ("-a",),
           "env": ("-u", "--unset", "-P", "-C", "--chdir"), "nice": ("-n", "--adjustment"),
           "timeout": ("-k", "-s", "--kill-after", "--signal"), "gtimeout": ("-k", "-s", "--kill-after", "--signal")}
TIME_LIMITS = frozenset(["timeout", "gtimeout"])
# Programs that run the command in a process of its own, so a cd behind one leaves the shell where it is.
OWN_PROCESS = frozenset(["env", "nice", "nohup", *TIME_LIMITS])
# Options of env that run the command in another folder, or that hold the command itself.
ENV_UNREADABLE = ("-C", "--chdir", "-S", "--split-string")
SHELLS = frozenset(["sh", "bash", "zsh", "dash"])
# The words that start and end a group or a body.
BODY_STARTS = frozenset(["{", "if", "while", "until", "for", "select", "repeat", "case"])
BODY_ENDS = frozenset(["}", "fi", "done", "esac"])
# Words that can have their { later in the same simple command, as in function f { ls; } or zsh's repeat 3 { ls; }.
BODY_HEADS = frozenset(["repeat", "for", "select", "case", "[[", "always", "function", "coproc"])
VARIABLE_USE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
COMMIT_VALUE_OPTIONS = {"--message": "message", "--file": "file", "--trailer": "trailer",
                        "--reuse-message": "unknown", "--reedit-message": "unknown", "--template": "unknown",
                        "--pathspec-from-file": "unreadable", "--author": "skip", "--date": "skip",
                        "--cleanup": "skip", "--fixup": "skip", "--squash": "skip"}
COMMIT_SHORT_VALUES = {"m": "message", "F": "file", "C": "unknown", "c": "unknown", "t": "unknown"}
STDIN_NAMES = frozenset(["-", "/dev/stdin", "/dev/fd/0"])  # git commit -F reads the call's stdin, not the hook's
PUSH_VALUE_OPTIONS = frozenset(["--repo", "-o", "--push-option", "--receive-pack", "--exec"])

Word = collections.namedtuple("Word", "value raw")  # value is None when the shell would expand it at run time


class Unreadable(Exception):
    """The command has a shape the guard can not read for sure."""


class TooMuch(Exception):
    """The command is nested deeper, is longer or takes more time than the guard allows."""


check_until = float("inf")  # when the check of this call has to end, by time.monotonic()


def stop_when_slow():
    if time.monotonic() > check_until:
        raise TooMuch


# The shell reader. It returns segments, one per simple command, each with its words and the text a heredoc or
# here-string gives it on stdin. It knows quotes, backslashes, $( ) with a heredoc inside, and redirections.

def read_segments(text, start=0, closing=False, variables=None):
    """(segments, end). With closing, it stops after the ) that closes a $( and fails when there is none.

    variables holds the values the call has set so far, by name (see note_variables). A $( ) gets a copy.
    """
    variables = {"HOME": files.home()} if variables is None else variables
    segments, pending, depth, index = [], [], 0, start
    shells, after_pipe = [], False  # the open ( ), each by the index of its sign
    current = new_segment()
    braces, unsure, chained, after_and = [], set(), set(), False

    def close(pipe=False, sign=""):
        """Ends a simple command at a sign. unsure holds the variables set where the shell may not get to, such as
        after && or in an if. After a && b, b's variables are sure until that && list ends."""
        nonlocal current, after_pipe, after_and
        stop_when_slow()
        if len(braces) + len(shells) > DEEPEST or len(segments) >= MOST_COMMANDS:
            raise TooMuch
        if current["words"]:
            first = current["words"][0].raw
            braces.extend((word, len(segments), len(shells)) for word in opening_words(current["words"]))
            names = {word.raw.partition("=")[0] for word in current["words"] if ASSIGNMENT.match(word.raw)}
            current["unsure"] = any(name in unsure for word in current["words"]
                                    for name in VARIABLE_USE.findall(word.raw))
            if after_and == "||" or braces:
                unsure.update(names)
            elif after_and == "&&":
                chained.update(names)
            piped = (pipe or after_pipe) and current["words"][0].raw != "{"
            current["shells"] = [*shells, *([index] if piped else [])]
            segments.append(current)
            note_variables(current["words"], variables, len(current["shells"]) + abs(depth))
            if first in BODY_ENDS and braces:
                opened, start_segment, level = braces.pop()
                if opened == "{" and first == "}" and pipe:  # the whole group runs in a shell of its own
                    for segment in segments[start_segment:]:
                        segment["shells"].insert(level, index)
            after_pipe = False
        after_pipe = after_pipe or pipe
        if sign != "&&" and (sign or current["words"]):  # a line break right after && ends nothing
            unsure.update(chained)
            chained.clear()
        after_and = sign if sign or current["words"] else after_and
        current = new_segment()

    while index < len(text):
        char = text[index]
        if char in " \t":
            index += 1
        elif text.startswith("\\\n", index):
            index += 2
        elif char == "#":
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline
        elif char == "\n":
            close()
            index = read_heredoc_bodies(text, index + 1, pending)
            pending = []
        elif char == ")" and closing and depth == 0:
            if pending:
                raise Unreadable("a heredoc has no body")
            close()
            return segments, index + 1
        elif char in "()":
            close()
            depth += 1 if char == "(" else -1
            if char == "(":
                shells.append(index)
            elif shells:
                shells.pop()
            after_pipe = False
            index += 1
        elif char == "|":
            close(pipe=not text.startswith("||", index), sign="||" if text.startswith("||", index) else after_and)
            index += 2 if text.startswith("||", index) else 1
        elif text.startswith("&&", index):
            close(sign="&&")
            index += 2
        elif char == ";" or (char == "&" and not text.startswith("&>", index)):
            close()
            index += 1
        elif char in "<>&" or FD_REDIRECTION.match(text, index):
            index = read_redirection(text, index, current, pending, variables)
        else:
            word, index = read_word(text, index, variables)
            current["words"].append(word)
    if closing:
        raise Unreadable("a $( is never closed")
    if pending:
        raise Unreadable("a heredoc has no body")
    close()
    return segments, index


def new_segment():
    """One simple command. shells names the ( ) and the pipe it runs in, since a cd in there ends with them."""
    return {"words": [], "stdin": None, "stdin_raw": "", "writes": [], "shells": [], "unsure": False}


def opening_words(words):
    """The {, if, for and so on that a simple command holds, also behind words such as then, time -p or function f.
    After another command, as in echo {, a { is only a word and opens nothing."""
    found, starts, headed = [], True, False  # starts says whether a command can begin at the word
    for word in words:
        headed = headed or (starts and word.raw in BODY_HEADS)
        if word.raw == "{" and not starts and headed and found and found[-1] != "{":
            found[-1] = "{"  # zsh's repeat 3 { ls; } ends with the } and has no done
        elif (word.raw == "{" and (starts or headed)) or (starts and word.raw in BODY_STARTS):
            found.append(word.raw)
        starts = word.raw == "{" or (starts and (word.raw in PREFIX_WORDS or word.raw.startswith("-")))
    return found


def note_variables(words, variables, depth):
    """Keep what a segment sets. Only NAME=value alone or after export, outside ( ) and a pipe, gives a value
    the guard trusts. A name that is set a second time, or that the segment names in another way, has no known value."""
    if words[0].value in ("eval", "source", "."):
        variables.clear()
        return
    rest = words[1:] if words[0].value == "export" else words
    plain = bool(rest) and depth == 0 and all(ASSIGNMENT.match(word.raw) for word in rest)
    for word in words:
        if len(word.value or "") > LONGEST_VALUE and ASSIGNMENT.match(word.raw):
            raise TooMuch
        name, equals, value = (word.value or word.raw).partition("=")
        start = word.raw.partition("=")[2]
        if start.startswith("~"):  # not in quotes, so the shell puts the home folder there
            value = files.home() + value[1:] if start[1:2] in ("", "/") else None
        if plain and equals and name not in variables and not name.endswith("+"):
            variables[name] = (value or None) if word.value is not None else None  # an array also looks empty here
        elif name.rstrip("+") in variables:
            variables[name.rstrip("+")] = None


def read_redirection(text, index, segment, pending, variables):
    """Reads one redirection, notes a heredoc to read at the next newline, and returns the index after it."""
    digits = FD_REDIRECTION.match(text, index)
    if digits:
        index = digits.end()
    operator = REDIRECTION.match(text, index)
    index = operator.end()
    while index < len(text) and text[index] in " \t":
        index += 1
    target, index = read_word(text, index, variables)
    if target is None:
        raise Unreadable("a redirection has no target")
    if operator.group() in ("<<", "<<-"):
        if target.value is None:
            raise Unreadable("a heredoc delimiter the guard can not read")
        quoted = any(mark in target.raw for mark in "'\"\\")
        pending.append((target.value, operator.group() == "<<-", quoted, segment))
    elif operator.group() == "<<<":
        segment["stdin"] = None if target.value is None else target.value + "\n"
        segment["stdin_raw"] = target.raw
    elif operator.group() in ("<", "<>", "<&"):
        segment["stdin"] = None
    elif operator.group() != ">&":
        segment["writes"].append(target.value)
    return index


def read_heredoc_bodies(text, index, pending):
    """Gives each pending heredoc its body, read line by line from index. Returns the index after the last one."""
    for delimiter, strip_tabs, quoted, segment in pending:
        lines = []
        while True:
            if index >= len(text):
                raise Unreadable(f"the heredoc {delimiter} is never closed")
            newline = text.find("\n", index)
            end = len(text) if newline < 0 else newline
            line = text[index:end].lstrip("\t") if strip_tabs else text[index:end]
            index = end + 1
            if line == delimiter:
                break
            lines.append(line)
        body = "".join(line + "\n" for line in lines)
        segment["stdin"] = None if not quoted and ("$" in body or "`" in body) else body
        segment["stdin_raw"] = body
    return index


def read_word(text, index, variables):
    """(Word, index after it), or (None, index) when no word starts there."""
    start, pieces, known = index, [], True
    while index < len(text) and text[index] not in WORD_END:
        char = text[index]
        if char == "\\":
            if text.startswith("\\\n", index):
                index += 2
                continue
            pieces.append(text[index + 1:index + 2] or "\\")
            index += 2
        elif char == "'":
            end = text.find("'", index + 1)
            if end < 0:
                raise Unreadable("a ' quote is never closed")
            pieces.append(text[index + 1:end])
            index = end + 1
        elif char == '"':
            value, index = read_double_quoted(text, index + 1, variables)
            known = known and value is not None
            pieces.append(value or "")
        elif char == "$":
            value, index = read_dollar(text, index, variables, quoted=False)
            known = known and value is not None
            pieces.append(value or "")
        elif char == "`":
            index = backtick_end(text, index)
            known = False
        elif char == "~" and index == start:
            end = index + 1
            while end < len(text) and text[end] not in WORD_END and text[end] != "/":
                end += 1
            if end == index + 1:
                pieces.append(files.home())
            else:
                known = False
            index = end
        else:
            pieces.append(char)
            index += 1
    if index == start:
        return None, index
    return Word("".join(pieces) if known else None, text[start:index]), index


def read_double_quoted(text, index, variables):
    """(value or None, index after the closing quote) for the text after an opening double quote."""
    pieces, known = [], True
    while index < len(text):
        char = text[index]
        if char == '"':
            return ("".join(pieces) if known else None), index + 1
        if char == "\\" and text[index + 1:index + 2] in ('$', '`', '"', '\\', '\n'):
            pieces.append("" if text[index + 1] == "\n" else text[index + 1])
            index += 2
        elif char == "$":
            value, index = read_dollar(text, index, variables, quoted=True)
            known = known and value is not None
            pieces.append(value or "")
        elif char == "`":
            index = backtick_end(text, index)
            known = False
        else:
            pieces.append(char)
            index += 1
    raise Unreadable('a " quote is never closed')


def variable_value(name, variables, quoted):
    """The value the call gave the variable, or None. A shell may split or expand an unquoted one."""
    value = variables.get(name)
    return value if quoted or (value and not SPLITS.search(value)) else None


def read_dollar(text, index, variables, quoted):
    """(value or None, index after it) for a $ at index. The guard knows $(cat <<'X' ... X), and the variables
    the call has set."""
    following = text[index + 1:index + 2]
    if following == "(":
        segments, end = read_segments(text, index + 2, closing=True, variables=dict(variables))
        return heredoc_of_cat(segments), end
    if following == "{":
        end = text.find("}", index + 2)
        if end < 0:
            raise Unreadable("a ${ is never closed")
        return variable_value(text[index + 2:end], variables, quoted), end + 1
    if following == "'":
        end = index + 2
        while end < len(text) and text[end] != "'":
            end += 2 if text[end] == "\\" else 1
        if end >= len(text):
            raise Unreadable("a $' quote is never closed")
        return None, end + 1
    if following == '"':
        return read_double_quoted(text, index + 2, variables)
    variable = VARIABLE.match(text, index + 1)
    if variable:
        return variable_value(variable.group(), variables, quoted), variable.end()
    return "$", index + 1


def backtick_end(text, index):
    end = index + 1
    while end < len(text) and text[end] != "`":
        end += 2 if text[end] == "\\" else 1
    if end >= len(text):
        raise Unreadable("a ` is never closed")
    return end + 1


def heredoc_of_cat(segments):
    """The text of $(cat <<'X' ... X), without its last newlines, or None for any other command."""
    if len(segments) == 1 and [word.value for word in segments[0]["words"]] == ["cat"] \
            and segments[0]["stdin"] is not None:
        return segments[0]["stdin"].rstrip("\n")
    return None


# The walk over the segments: cd moves the folder, and each git add, commit, push or gh pr create becomes a step.

def command_words(words):
    """The words from the real command on, after assignments, words such as env, command or {, and with-key ... --."""
    if words and words[-1].raw == "}":  # zsh also ends a group here, as in { git commit }
        words = words[:-1]
    index = 0
    while index < len(words):
        word = words[index]
        runner = os.path.basename(word.value or "")
        if ASSIGNMENT.match(word.raw):
            if word.raw.split("=", 1)[0] in GIT_LOCATION_VARIABLES:
                raise Unreadable("the command sets where git looks")
        elif os.path.basename(word.value or word.raw.strip("\"'")) in claims.WITH_KEY:
            while index < len(words) and words[index].value != "--":
                index += 1
        elif runner in RUNNERS:
            index = after_options(words, index + 1, runner)
            if runner not in TIME_LIMITS:  # these have the time before the command
                continue
        elif word.raw in BODY_HEADS and any(later.raw == "{" for later in words[index:]):
            while words[index].raw != "{":
                index += 1
        elif word.value not in PREFIX_WORDS:
            return words[index:]
        index += 1
    return []


def after_options(words, index, runner):
    """The index after the options of a program in RUNNERS. It is the end when the program only looks the command up."""
    while index < len(words) and (words[index].value or "").startswith("-"):
        option = words[index].value
        if runner == "command" and option.lower() in ("-v", "-pv"):
            return len(words)
        if runner == "env" and option.startswith(ENV_UNREADABLE):
            raise Unreadable("env runs the command in another folder, or reads it from an option")
        index += 2 if option in RUNNERS[runner] else 1
        if option == "--":
            break
    return index


def moves_the_shell(words, command):
    """Whether a cd, pushd or popd, the first word of command, moves the shell itself. Words holds the whole simple command."""
    for word in words:
        if word is command[0]:
            return True
        name = "" if ASSIGNMENT.match(word.raw) else word.value or ""
        if os.path.basename(name) in OWN_PROCESS or ("/" in name and os.path.basename(name) in RUNNERS):
            return False
    return True


def moved_folder(folder, arguments):
    """The folder after cd or pushd with these arguments, or None when it is not known."""
    targets = [word for word in arguments if not (word.value or "x").startswith("-") or word.value == "-"]
    if not targets:
        return files.home()
    target = targets[0].value
    if target is None or target == "-":
        return None
    if os.path.isabs(target):
        return os.path.normpath(target)
    return None if folder is None else os.path.normpath(os.path.join(folder, target))


def steps_of(segments, folder, level=0):
    """The git steps of a command, in order: dicts with kind add, commit, push or unreadable. level counts the
    scripts this one is in, as in bash -c or a heredoc for bash."""
    steps, shells, outside, written, unsure_folder = [], [], [], set(), False
    for segment in segments:
        found = len(steps)
        while shells != segment["shells"][:len(shells)]:
            shells.pop()
            folder = outside.pop()
        for shell in segment["shells"][len(shells):]:
            shells.append(shell)
            outside.append(folder)
        writes = {written_path(target, folder) for target in segment["writes"]}
        try:
            words = command_words(segment["words"])
        except Unreadable:
            steps.append({"kind": "unreadable"})
            written = written | (writes - {None})
            continue
        name = words[0].value if words else ""
        if name == "tee":
            writes |= {written_path(word.value, folder) for word in words[1:]}
        before, written = written, (written | writes) - {None}
        if not words:
            continue
        if name in ("cd", "pushd"):
            if moves_the_shell(segment["words"], words):
                folder = moved_folder(folder, words[1:])
                unsure_folder = unsure_folder or segment["unsure"]
        elif name == "popd":
            folder = None if moves_the_shell(segment["words"], words) else folder
        elif name is not None and os.path.basename(name) in SHELLS and script_of(words) is not None:
            steps += shell_steps(script_of(words), folder, level + 1)
        elif name is not None and os.path.basename(name) in SHELLS and reads_stdin(words):
            steps += shell_steps(Word(segment["stdin"], segment["stdin_raw"]), folder, level + 1)
        elif name is not None and os.path.basename(name) == "git":
            steps += [{**step, "written": before} for step in git_steps(words[1:], folder, segment["stdin"])]
        elif name is not None and os.path.basename(name) == "gh":
            if [word.value for word in words[1:3]] == ["pr", "create"]:
                steps.append({"kind": "push", "folder": folder, "arguments": []} if folder
                             else {"kind": "unreadable"})
        elif name is None and MENTIONS_GIT.search(words[0].raw):
            steps.append({"kind": "unreadable"})
        if len(steps) > found and (segment["unsure"] or unsure_folder):
            steps.append({"kind": "unreadable"})  # the steps before it still count with the value the call gave
    return steps


def written_path(target, folder):
    """The full path of a file a command names, or None when the guard can not know it."""
    if target is None or (folder is None and not os.path.isabs(target)):
        return None
    return os.path.realpath(os.path.join(folder or "/", target))


def script_of(words):
    """The script of sh -c, also as bash -lc or bash -o pipefail -c, or None when there is none."""
    index = 1
    while index < len(words) and (words[index].value or "").startswith("-"):
        option = words[index].value
        if "c" in option and not option.startswith("--"):
            return words[index + 1] if index + 1 < len(words) else None
        index += 2 if option.endswith("o") and not option.startswith("--") else 1
    return None


def reads_stdin(words):
    """Whether sh takes its commands from stdin, as in bash <<EOF, bash -s x or bash -. It does with no script file."""
    index = 1
    while index < len(words) and (words[index].value or "").startswith("-"):
        option = words[index].value
        if option == "-" or ("s" in option and not option.startswith("--")):
            return True
        index += 2 if option.endswith("o") and not option.startswith("--") else 1
    return index >= len(words)


def shell_steps(script, folder, level):
    if level > DEEPEST:
        raise TooMuch
    if script.value is None:
        return [{"kind": "unreadable"}] if MENTIONS_GIT.search(script.raw) else []
    try:
        return steps_of(read_segments(script.value)[0], folder, level)
    except Unreadable:
        return [{"kind": "unreadable"}]


def git_steps(arguments, folder, stdin):
    """The step of one git command, or none when it is not add, commit or push."""
    index = 0
    while index < len(arguments):
        value = arguments[index].value
        if value is None or value.startswith(("--git-dir", "--work-tree")):
            return [{"kind": "unreadable"}]
        if value == "-C":
            target = arguments[index + 1].value if index + 1 < len(arguments) else None
            if target is None:
                return [{"kind": "unreadable"}]
            if os.path.isabs(target):
                folder = os.path.normpath(target)
            elif folder is not None:
                folder = os.path.normpath(os.path.join(folder, target))
            index += 2
        elif value in ("-c", "--namespace", "--config-env", "--super-prefix"):
            index += 2
        elif value.startswith("-"):
            index += 1
        else:
            break
    if index >= len(arguments):
        return []
    kind = {"add": "add", "stage": "add", "commit": "commit", "push": "push"}.get(arguments[index].value)
    if kind is None:
        return []
    if folder is None:
        return [{"kind": "unreadable"}]
    return [{"kind": kind, "folder": folder, "arguments": arguments[index + 1:], "stdin": stdin}]


# Git, read only. Every call runs in a known folder, with git's own location variables left out.

def git(folder, *arguments):
    """git's output as text, or None when it fails."""
    # GIT_OPTIONAL_LOCKS=0 keeps git status from taking the index lock while another chat runs git.
    environment = {**{key: value for key, value in os.environ.items() if key not in GIT_LOCATION_VARIABLES},
                   "GIT_OPTIONAL_LOCKS": "0"}
    try:
        result = subprocess.run(["git", "-C", folder, "-c", "core.quotePath=false", *arguments],
                                capture_output=True, timeout=GIT_TIMEOUT, env=environment, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.decode("utf-8", "surrogateescape") if result.returncode == 0 else None


def first_line(text):
    return text.strip().split("\n", 1)[0] if text and text.strip() else None


def normalised_url(url):
    """A remote address in one form, so git@host:owner/repo.git and https://host/owner/repo match."""
    if not url:
        return None
    url = re.sub(r"^[a-z][a-z0-9+.-]*://", "", url.strip().lower())
    url = re.sub(r"^[^@/]+@", "", url).replace(":", "/")
    url = re.sub(r"\.git/?$", "", url).rstrip("/")
    return url or None


def repo_of(folder):
    """{"top", "common", "origin"} of the repo a folder is in, or None when it is no repo."""
    output = git(folder, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    lines = (output or "").strip().split("\n")
    if len(lines) != 2:
        return None
    return {"top": lines[0], "common": os.path.realpath(lines[1]),
            "origin": normalised_url(first_line(git(folder, "config", "--get", "remote.origin.url")))}


def is_config_repo(repo, config):
    return bool(repo and config and (repo["common"] == config["common"]
                                     or (config["origin"] and repo["origin"] == config["origin"])))


def verified(folder, name):
    return first_line(git(folder, "rev-parse", "--verify", "-q", f"{name}^{{commit}}"))


def name_status(output):
    """[(status letter, path)] from diff --name-status -z --no-renames."""
    tokens = (output or "").split("\0")
    return [(tokens[index][:1], tokens[index + 1]) for index in range(0, len(tokens) - 1, 2)]


def status_entries(output, tracked_only):
    """[(status letter, path)] from status --porcelain -z --no-renames."""
    entries = []
    for token in (output or "").split("\0"):
        if len(token) < 4:
            continue
        code, path = token[:2], token[3:]
        if tracked_only and code == "??":
            continue
        entries.append(("D" if "D" in code else "A" if code == "??" else "M", path))
    return entries


def paths_in(folder, tree, paths):
    if tree == EMPTY_TREE or not paths:
        return set()
    output = git(folder, "--literal-pathspecs", "ls-tree", "-r", "--full-tree", "--name-only", "-z", tree, "--",
                 *paths)
    return set(filter(None, (output or "").split("\0")))


def guarded(path, personal_skills):
    parts = path.split("/")
    if len(parts) < 2 or parts[-1].endswith(".work.md"):
        return False
    if parts[0] in GUARDED_FOLDERS:
        return True
    return parts[0] == "skills" and len(parts) >= 3 \
        and not any(fnmatch.fnmatchcase(parts[1], pattern) for pattern in personal_skills)


def changed_paths(entries, personal_skills):
    """The guarded paths a list of entries adds or changes. The last entry for a path wins."""
    latest = dict((path, status) for status, path in entries)
    return sorted(path for path, status in latest.items() if status != "D" and guarded(path, personal_skills))


# git add: the files it would stage, so a commit later in the same call counts them.

def add_entries(step, repo):
    mode, specs, after_dashes = None, [], False
    for word in step["arguments"]:
        value = word.value
        if value is None:
            raise Unreadable("a git add path the guard can not read")
        if after_dashes or not value.startswith("-"):
            specs.append(value)
        elif value == "--":
            after_dashes = True
        elif value in ("-A", "--all", "--no-ignore-removal"):
            mode = "all"
        elif value in ("-u", "--update"):
            mode = mode or "update"
        elif value in ("-n", "--dry-run"):
            return []
        elif value.startswith("--pathspec-from-file"):
            raise Unreadable("git add reads its paths from a file")
        elif not value.startswith("--"):
            mode = "all" if "A" in value else ("update" if "u" in value and not mode else mode)
            if "n" in value:
                return []
    if not specs and mode is None:
        return []
    status = git(step["folder"], "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--",
                 *(specs or [":/"]))
    if status is None:
        raise Unreadable("git status failed")
    written_later = [("A", os.path.relpath(os.path.normpath(os.path.join(step["folder"], spec)), repo["top"]))
                     for spec in specs if not spec.startswith(":") and not GLOB.search(spec)
                     and not os.path.lexists(os.path.join(step["folder"], spec))]
    return status_entries(status, mode == "update") + written_later


def under_specs(path, specs, folder, top):
    """Whether a path from the repo's top is under one of the paths given to git commit in this folder."""
    for spec in specs:
        if spec.startswith(":/"):
            full = os.path.join(top, spec[2:])
        else:
            full = os.path.join(os.path.realpath(folder), spec)
        inside = os.path.relpath(full, os.path.realpath(top))
        if inside in (".", path) or path.startswith(inside + "/") or fnmatch.fnmatchcase(path, inside):
            return True
    return False


# git commit: the files it commits and its message.

def commit_options(arguments, folder, stdin, written):
    """{"messages", "known", "amend", "all", "specs", "dry_run"} from git commit's arguments."""
    options = {"messages": [], "trailers": [], "known": True, "given": False, "amend": False, "all": False,
               "specs": [], "dry_run": False}
    words, index, after_dashes = list(arguments), 0, False

    def take(kind, word):
        if kind == "skip":
            return
        if kind == "unreadable":
            raise Unreadable("git commit reads its paths from a file")
        value = None if word is None else word.value
        if kind == "trailer":
            options["trailers"].append(value)
            return
        options["given"] = True
        if kind == "message":
            options["messages"].append(value)
        elif kind == "file":
            options["messages"].append(message_file(value, folder, stdin, written))
        else:
            options["messages"].append(None)

    while index < len(words):
        value = words[index].value
        if value is None:
            raise Unreadable("a git commit argument the guard can not read")
        following = words[index + 1] if index + 1 < len(words) else None
        if after_dashes or not value.startswith("-"):
            options["specs"].append(value)
        elif value == "--":
            after_dashes = True
        elif value == "--amend":
            options["amend"] = True
        elif value in ("-a", "--all"):
            options["all"] = True
        elif value in ("--dry-run",):
            options["dry_run"] = True
        elif value.split("=", 1)[0] in COMMIT_VALUE_OPTIONS:
            name, _, attached = value.partition("=")
            if "=" in value:
                take(COMMIT_VALUE_OPTIONS[name], Word(attached, attached))
            else:
                take(COMMIT_VALUE_OPTIONS[name], following)
                index += 1
        elif not value.startswith("--"):
            for position, letter in enumerate(value[1:], start=1):
                if letter in COMMIT_SHORT_VALUES:
                    attached = value[position + 1:]
                    if attached:
                        take(COMMIT_SHORT_VALUES[letter], Word(attached, attached))
                    else:
                        take(COMMIT_SHORT_VALUES[letter], following)
                        index += 1
                    break
                if letter in "Su":  # their value is attached, so the rest of the word is not options
                    break
                if letter == "a":
                    options["all"] = True
        index += 1
    return options


def message_file(name, folder, stdin, written):
    """The text of the message file, or None when the guard can not know it, as when the same call writes it."""
    if name is None:
        return None
    if name in STDIN_NAMES:
        return stdin
    if written_path(name, folder) in written:
        return None
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def trailer_line(trailer):
    if trailer is None:
        return None
    key, equals, value = trailer.partition("=")
    return f"{key}: {value}" if equals and ":" not in key else trailer


def commit_message(options, folder):
    """The commit's message, or None when the guard can not know it."""
    trailers = [trailer_line(trailer) for trailer in options["trailers"]]
    if options["given"]:
        parts = options["messages"]
    elif options["amend"]:
        parts = [git(folder, "log", "-1", "--format=%B", "HEAD")]
    else:
        return None
    parts = parts + trailers
    return None if any(part is None for part in parts) else "\n\n".join(parts)


def commit_verdict(step, repo, adds, personal_skills):
    """("pass" | "refuse" | "unreadable", paths, pending commit or None) for one git commit."""
    folder = step["folder"]
    options = commit_options(step["arguments"], folder, step["stdin"], step["written"])
    if options["dry_run"]:
        return "pass", [], None
    head = verified(folder, "HEAD")
    parent = (verified(folder, "HEAD^") if head else None) if options["amend"] else head
    parent = parent or EMPTY_TREE
    if options["specs"]:
        entries = name_status(git(folder, "diff", "--name-status", "-z", "--no-renames", parent, "--",
                                  *options["specs"]))
        entries += [entry for entry in adds if under_specs(entry[1], options["specs"], folder, repo["top"])]
    else:
        entries = name_status(git(folder, "diff", "--cached", "--name-status", "-z", "--no-renames", parent))
        if options["all"]:
            entries += name_status(git(folder, "diff", "--name-status", "-z", "--no-renames", parent))
        entries += adds
    paths = changed_paths(entries, personal_skills)
    message = commit_message(options, folder)
    pending = {"message": message, "paths": paths, "replaces": head if options["amend"] else None}
    if not paths:
        return "pass", [], pending
    if message is None:
        return "unreadable", paths, pending
    return message_verdict(message, paths, paths_in(folder, parent, paths)) + (pending,)


def message_verdict(message, paths, existing):
    """("pass" | "refuse", the paths that stop it) for a message over paths, where existing is in the parent."""
    if PERSONAL.search(message):
        return "pass", []
    blocked = [path for path in paths if path not in existing] if RETIRES.search(message) else paths
    return ("refuse", blocked) if blocked else ("pass", [])


# git push: the guarded files the branch carries since it left the default branch.

def push_options(arguments):
    """(remote, refspecs), or None when the push changes no branch, such as a delete or tags only."""
    positional, tags, index = [], False, 0
    while index < len(arguments):
        value = arguments[index].value
        if value is None:
            raise Unreadable("a git push argument the guard can not read")
        if value in ("--delete", "--dry-run", "--prune") or (value.startswith("-") and not value.startswith("--")
                                                             and ("d" in value or "n" in value)):
            return None
        if value in ("--all", "--mirror", "--branches"):
            raise Unreadable("a push of every branch")
        if value == "--tags":
            tags = True
        elif value in PUSH_VALUE_OPTIONS:
            index += 1
        elif not value.startswith("-"):
            positional.append(value)
        index += 1
    remote, refspecs = (positional[0] if positional else None), positional[1:]
    if tags and not refspecs:
        return None
    return remote, refspecs


def tips_of(folder, refspecs):
    """[(tip commit, source ref)] for the refspecs that push a branch."""
    tips = []
    for refspec in refspecs or ["HEAD"]:
        source = refspec.lstrip("+").split(":", 1)[0]
        if not source:
            continue
        full = first_line(git(folder, "rev-parse", "--symbolic-full-name", source)) or ""
        if full.startswith("refs/tags/"):
            continue
        tip = verified(folder, source)
        if tip is None:
            raise Unreadable(f"git can not resolve {source}")
        tips.append((tip, source))
    return tips


def commits_of(folder, range_arguments):
    """[{"hash", "message", "paths"}] for the commits in a range, newest first."""
    output = git(folder, "log", "--no-renames", "--name-only", "--format=%x01%H%x00%B%x02", *range_arguments)
    if output is None:
        raise Unreadable("git log failed")
    commits = []
    for record in output.split("\x01")[1:]:
        head, _, names = record.partition("\x02")
        commit, _, message = head.partition("\0")
        commits.append({"hash": commit, "message": message, "paths": [name for name in names.split("\n") if name]})
    return commits


def push_verdict(step, repo, pending, personal_skills, config_origin):
    """("pass" | "refuse" | "unreadable", paths) for one push."""
    folder = step["folder"]
    options = push_options(step["arguments"])
    if options is None:
        return "pass", []
    remote, refspecs = options
    branch = first_line(git(folder, "rev-parse", "--abbrev-ref", "HEAD"))
    remote = remote or first_line(git(folder, "config", "--get", f"branch.{branch}.remote")) or "origin"
    address = remote if "/" in remote or ":" in remote else first_line(
        git(folder, "config", "--get", f"remote.{remote}.url"))
    if not config_origin or normalised_url(address) != config_origin:
        return "pass", []
    blocked = []
    for tip, source in tips_of(folder, refspecs):
        blocked += blocked_in_push(folder, remote, tip, source, pending if verified(folder, "HEAD") == tip else None,
                                   personal_skills)
    return ("refuse", sorted(set(blocked))) if blocked else ("pass", [])


def push_range(folder, remote, tip, source):
    """(range arguments, base for the diff, paths the upstream already carries)."""
    default = next(filter(None, (verified(folder, f"refs/remotes/{remote}/{name}")
                                 for name in ("HEAD", "main", "master"))), None)
    upstream_name = first_line(git(folder, "rev-parse", "--symbolic-full-name", f"{source}@{{upstream}}"))
    short = first_line(git(folder, "rev-parse", "--abbrev-ref", source))
    upstream = verified(folder, upstream_name) if upstream_name else (
        verified(folder, f"refs/remotes/{remote}/{short}") if short and short != "HEAD" else None)
    if default:
        base = first_line(git(folder, "merge-base", tip, default))
        carried = set()
        if upstream:
            fork = first_line(git(folder, "merge-base", default, upstream))
            carried = set(filter(None, (git(folder, "diff", "--name-only", "-z", "--no-renames", fork, upstream)
                                        or "").split("\0"))) if fork else set()
        if base:
            return [f"{base}..{tip}"], base, carried
    elif upstream:
        base = first_line(git(folder, "merge-base", tip, upstream))
        if base:
            return [f"{base}..{tip}"], base, set()
    else:
        raise Unreadable("a push with no default branch and no upstream to start from")
    return [tip, "--not", "--remotes"], EMPTY_TREE, set()


def blocked_in_push(folder, remote, tip, source, pending, personal_skills):
    range_arguments, base, carried = push_range(folder, remote, tip, source)
    commits = commits_of(folder, range_arguments)
    entries = name_status(git(folder, "diff", "--name-status", "-z", "--no-renames", base, tip))
    if pending:
        if pending["message"] is None and pending["paths"]:
            raise Unreadable("a commit in the same call has a message the guard can not read")
        commits = [commit for commit in commits if commit["hash"] != pending["replaces"]] + [
            {"hash": None, "message": pending["message"] or "", "paths": pending["paths"]}]
        entries += [("M", path) for path in pending["paths"]]
    paths = [path for path in changed_paths(entries, personal_skills) if path not in carried]
    if not paths:
        return []
    existing = paths_in(folder, base, paths)
    passing = set()
    for commit in commits:
        if PERSONAL.search(commit["message"]):
            passing |= set(commit["paths"])
        elif RETIRES.search(commit["message"]):
            passing |= {path for path in commit["paths"] if path in existing}
    return [path for path in paths if path not in passing]


# The check over a whole command.

def verdict(command, folder, personal_skills):
    """("pass" | "refuse" | "unreadable", kind, paths). Refuse wins, then unreadable."""
    global check_until
    config = repo_of(links.claude_dir())
    if config is None:
        return "pass", None, []
    check_until = max(check_until, time.monotonic() + LEAST_READING)
    segments, _ = read_segments(command)
    repos, adds, pending, unreadable = {}, {}, {}, False
    for position, step in enumerate(steps_of(segments, folder)):
        if position:  # a lone git commit in a slow repo is never stopped for its time
            stop_when_slow()
        if step["kind"] == "unreadable":
            unreadable = True
            continue
        if step["folder"] not in repos:
            repos[step["folder"]] = repo_of(step["folder"])
        repo = repos[step["folder"]]
        try:
            if step["kind"] == "add":
                if is_config_repo(repo, config):
                    adds.setdefault(repo["top"], []).extend(add_entries(step, repo))
                continue
            if step["kind"] == "commit":
                if not is_config_repo(repo, config):
                    continue
                result, paths, pending[repo["top"]] = commit_verdict(step, repo, adds.pop(repo["top"], []),
                                                                     personal_skills)
            else:
                if repo is None:
                    continue
                result, paths = push_verdict(step, repo, pending.get(repo["top"]), personal_skills,
                                             config["origin"])
        except Unreadable:
            result, paths = "unreadable", []
        if result == "refuse":
            return "refuse", step["kind"], paths
        unreadable = unreadable or result == "unreadable"
    return ("unreadable" if unreadable else "pass"), None, []


def joined(paths):
    return paths[0] if len(paths) == 1 else ", ".join(paths[:-1]) + " and " + paths[-1]


def refusal_text(text, paths, hub_repo):
    return text.replace("{files}", joined(paths)).replace("{hub_repo}", hub_repo or "")


def handle(event, hook_input, flags, answer):
    global check_until
    check_until = time.monotonic() + LONGEST_CHECK
    if event != "PreToolUse" or hook_input.get("tool_name") != "Bash" or not flags.runs(CHECK):
        return
    tool_input = hook_input.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not MENTIONS_GIT.search(command):
        return
    folder = hook_input.get("cwd") if isinstance(hook_input.get("cwd"), str) else None
    personal_skills = [name for name in flags.value(f"{PART}.personal_skills") or [] if isinstance(name, str)]
    try:
        result, kind, paths = verdict(command, folder, personal_skills)
    except Unreadable:
        result, kind, paths = "unreadable", None, []
    except (TooMuch, RecursionError):  # $( ) in each other ends at Python's own limit, over 200 deep
        result, kind, paths = "unreadable", None, []
        if NAMES_A_STEP.search(QUOTING.sub("", command)):
            result, kind = "refuse", "too much"
    except Exception:  # the guard never stops work by its own error; the error goes to the log
        from hub import clock, private_chats  # only the log line needs them
        try:
            private = private_chats.is_private(hook_input.get("session_id"))
            entry = private_chats.error_entry(f"{clock.stamp()} {PART}", private)
            files.append_text(files.state_path("errors.log"), entry)
        except OSError:
            pass
        result, kind, paths = "unreadable", None, []
    if result == "unreadable":
        answer.signal(CHECK, "unreadable")
    elif kind == "too much":
        answer.signal(CHECK, "refused")
        answer.refuse(TOO_MUCH_TEXT)
    elif result == "refuse":
        text = flags.text(f"{PART}.refused_commit" if kind == "commit" else f"{PART}.refused_push")
        answer.signal(CHECK, "refused")
        answer.refuse(refusal_text(text, paths, flags.value(f"{PART}.hub_repo")) or joined(paths))

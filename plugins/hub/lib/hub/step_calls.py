"""hub's own step in a shell command, in each shape a chat writes it, kept as plain text rules.

The step is lib/hub_switch.py. A command runs it by its path, absolute or
relative, quoted or not, as in `python3 -I /x/lib/hub_switch.py chats find orders`.
Or it first puts that path in a shell variable and runs the variable, as in
`P=/x/lib/hub_switch.py` and then `python3 -I "$P" chats resume <session>`.
A variable counts only when the same command sets it to a value that names
hub_switch.py, since each Bash call starts a new shell. A path runs the step
when python runs it or when it starts a shell command, so a read of the file,
such as `grep x lib/hub_switch.py`, is no run.

The coordinator's handler uses these rules to see its own look for a closed
chat, the chats it brought back, and its bookkeeping. An agent's call never
counts as that look. The restart handler reads the commands auto mode refused
with them, and for a dispose or a restart it reads an agent's call too. The
same rules find another script by its file name, given as script, such as
restart.py in a chat's refused ready.
"""
import re
import shlex

SCRIPT = "hub_switch.py"
OPERATORS = ";&|()<>"
SESSION = re.compile(r"[A-Za-z0-9_-]+")
ASSIGNED = re.compile(r"(?:^|[\s;&|(])([A-Za-z_][A-Za-z0-9_]*)=([^\n;&]*)")
PYTHON = r"""(?:[^\s;&|()<>'"]*/)?python[0-9.]*(?:[ \t]+-[A-Za-z]+)*[ \t]+"""
WORDS = r"""((?:[ \t]+[^\s;&|()<>]+)*)"""
LOOK_VERBS = ("find", "resume")
# Quoted or escaped text stays, in $'...' and backticks too. A # after a blank or at the line's start begins a note,
# as in bash. The # in web#2, or one after an escaped character such as fix\(#12\), does not. An unescaped operator
# already ends the words.
QUOTED_OR_NOTE = re.compile(r"""(\$'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'[^']*'|\\.)|(?:^|[ \t]+)#.*""")


def name_pattern(script=SCRIPT):
    """The whole file name, so hub_switch.py never matches old_hub_switch.py."""
    return rf"""(?<![^\s/'"=]){re.escape(script)}(?![^\s;&|()<>'"])"""


def path_pattern(script=SCRIPT):
    name = name_pattern(script)
    return rf"""(?:"[^"\n]*{name}"|'[^'\n]*{name}'|[^\s;&|()<>'"=]*{name})"""


def holding_variables(command, script=SCRIPT):
    """The shell variables the command sets to a value that names the script."""
    name = name_pattern(script)
    return sorted({found.group(1) for found in ASSIGNED.finditer(command) if re.search(name, found.group(2))})


def variable_pattern(names):
    alternatives = "|".join(re.escape(name) for name in names)
    return rf"""["']?\$(?:\{{(?:{alternatives})\}}|(?:{alternatives})\b)["']?""" if names else None


def run_pattern(command, script=SCRIPT):
    """Where a run of the script starts: python and then the path or a variable, or the path at a command's start."""
    target = "|".join(filter(None, (path_pattern(script), variable_pattern(holding_variables(command, script)))))
    by_python = rf"(?:^|[\s;&|(]){PYTHON}(?:{target})"
    at_start = rf"(?:^|[;&|(\n])[ \t]*(?:{target})"
    return re.compile(rf"(?:{by_python}|{at_start}){WORDS}")


def unquoted(word):
    return word.strip("'\"")


def step_words(command, script=SCRIPT):
    """The words after each run of the script in the command, in order, up to the end of that shell command."""
    if not isinstance(command, str) or script not in command:
        return []
    return [[unquoted(word) for word in found.group(1).split()]
            for found in run_pattern(command, script).finditer(command)]


def step_args(command, script=SCRIPT):
    """The arguments of each run of the script, as the shell splits them, up to the end of that shell command. So a
    quoted name with a space in it stays one word. When the quotes do not close on the run's line, the words are
    split as step_words splits them. A # that starts a word outside quotes begins a note, which ends the words."""
    if not isinstance(command, str) or script not in command:
        return []
    found_args = []
    for found in run_pattern(command, script).finditer(command):
        line = QUOTED_OR_NOTE.sub(lambda part: part.group(1) or "", command[found.start(1):].split("\n", 1)[0])
        lexer = shlex.shlex(line, posix=True, punctuation_chars=OPERATORS)
        lexer.whitespace_split = True
        lexer.commenters = ""  # shlex would also cut web#2 at its #, and the note is already gone
        words = []
        try:
            for word in lexer:
                if word and set(word) <= set(OPERATORS):
                    break  # the end of this shell command
                words.append(word)
        except ValueError:
            words = [unquoted(word) for word in
                     QUOTED_OR_NOTE.sub(lambda part: part.group(1) or "", found.group(1)).split()]
        found_args.append(words)
    return found_args


def runs_step(command):
    return bool(step_words(command))


def looked(command):
    """Whether the command runs the step's chats find or chats resume."""
    return any(words[:2] in (["chats", verb] for verb in LOOK_VERBS) for words in step_words(command))


def resumed_sessions(command):
    """Every session the command brings back with the step's chats resume, in order, each once."""
    found = [words[2] for words in step_words(command)
             if words[:2] == ["chats", "resume"] and len(words) > 2 and SESSION.fullmatch(words[2])]
    return list(dict.fromkeys(found))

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
chat, the chats it brought back, and its bookkeeping. Only the coordinator's
own calls reach them, never an agent's.
"""
import re

SCRIPT = "hub_switch.py"
SESSION = re.compile(r"[A-Za-z0-9_-]+")
ASSIGNED = re.compile(r"(?:^|[\s;&|(])([A-Za-z_][A-Za-z0-9_]*)=([^\n;&]*)")
NAME = r"""(?<![^\s/'"=])hub_switch\.py(?![^\s;&|()<>'"])"""  # the whole file name, not old_hub_switch.py
PATH = rf"""(?:"[^"\n]*{NAME}"|'[^'\n]*{NAME}'|[^\s;&|()<>'"=]*{NAME})"""
PYTHON = r"""(?:[^\s;&|()<>'"]*/)?python[0-9.]*(?:[ \t]+-[A-Za-z]+)*[ \t]+"""
WORDS = r"""((?:[ \t]+[^\s;&|()<>]+)*)"""
LOOK_VERBS = ("find", "resume")


def holding_variables(command):
    """The shell variables the command sets to a value that names the step."""
    return sorted({found.group(1) for found in ASSIGNED.finditer(command) if re.search(NAME, found.group(2))})


def variable_pattern(names):
    alternatives = "|".join(re.escape(name) for name in names)
    return rf"""["']?\$(?:\{{(?:{alternatives})\}}|(?:{alternatives})\b)["']?""" if names else None


def run_pattern(command):
    """Where a run of the step starts: python and then the path or a variable, or the path at a command's start."""
    target = "|".join(filter(None, (PATH, variable_pattern(holding_variables(command)))))
    by_python = rf"(?:^|[\s;&|(]){PYTHON}(?:{target})"
    at_start = rf"(?:^|[;&|(\n])[ \t]*(?:{target})"
    return re.compile(rf"(?:{by_python}|{at_start}){WORDS}")


def unquoted(word):
    return word.strip("'\"")


def step_words(command):
    """The words after each run of the step in the command, in order, up to the end of that shell command."""
    if not isinstance(command, str) or SCRIPT not in command:
        return []
    return [[unquoted(word) for word in found.group(1).split()] for found in run_pattern(command).finditer(command)]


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

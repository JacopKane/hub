"""Claims in the coordinator's questions and replies, and the checks that back them.

A claim is a sentence in which a state word, such as "passes" or "merged",
sits within four words of an action word, such as "merge" or "delete", with
code spans, URLs and paths left out. In a reply the same sentence must also
ask, with a "?", "your yes" or "your go". These are the words, the window and
the sentence split that the replay measured on a week of coordinator replies
and dialogs, so a change to any of them needs that replay again.

A claim is backed when its paragraph, or its question in a dialog, says
"unverified", or carries a "Checked: <source>" tag whose source a recorded
call holds. That call must come after the latest start, merge or push of
every chat the claim or the tag names, and after the coordinator's own start.
Every time is hub's clock at the hook. A time written in the text is ignored.

Everything here is pure, with no file and no clock.
"""
import io
import os
import re
import shlex

ACTIONS = frozenset(["merge", "push", "publish", "release", "deploy", "delete", "retire", "prune", "uninstall"])
STATES = frozenset(["passes", "green", "merged", "ready", "waiting", "done", "fixed"])
WINDOW = 4  # words between a state word and an action word
ASK = re.compile(r"\?|\byour (?:yes|go)\b", re.I)
CODE = re.compile(r"```.*?```|`[^`\n]*`|https?://\S+|\S*/\S+", re.S)
SENTENCE = re.compile(r"(?<=[.!?;:])\s+|\n+")
PARAGRAPH = re.compile(r"\n\s*\n")
WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
TAG = re.compile(r"\bChecked:\s*(.+?)(?=\s*(?:[)\]\n]|[.;,](?:\s|$)|$))")
UNVERIFIED = re.compile(r"\bunverified\b", re.I)
SOURCE_CHARS = 2  # a shorter source would match almost any call
KEY_CHARS = 300  # of a Bash command, as the plan measured
CHECKS_KEPT = 50
GIT_OPTIONS_WITH_VALUE = frozenset(["-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"])
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
WITH_KEY = frozenset(["with-key", "with_key.py"])  # the key store's program, which runs the command after its --
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


# the classifier

def claim_sentences(text):
    """The sentences of text that pair a state word with an action word."""
    found = []
    for sentence in SENTENCE.split(CODE.sub(" ", text or "")):
        words = [word.lower() for word in WORD.findall(sentence)]
        actions = [index for index, word in enumerate(words) if word in ACTIONS]
        states = [index for index, word in enumerate(words) if word in STATES]
        if any(action != state and abs(action - state) <= WINDOW for action in actions for state in states):
            found.append(sentence.strip())
    return found


def reply_claims(text):
    """(claim, scope) for each claim in a reply that also asks in the same sentence. The scope is its paragraph."""
    return [(sentence, paragraph) for paragraph in PARAGRAPH.split(text or "")
            for sentence in claim_sentences(paragraph) if ASK.search(sentence)]


def dialog_claims(tool_input):
    """(claim, scope) for each claim in a question dialog, read field by field. The scope is the whole question."""
    found = []
    questions = (tool_input or {}).get("questions") if isinstance(tool_input, dict) else None
    for question in questions if isinstance(questions, list) else []:
        if not isinstance(question, dict):
            continue
        fields = [question.get("question"), question.get("header")]
        for option in question.get("options") or []:
            if isinstance(option, dict):
                fields += [option.get("label"), option.get("description")]
        fields = [field for field in fields if isinstance(field, str) and field]
        scope = "\n".join(fields)
        found += [(sentence, scope) for field in fields for sentence in claim_sentences(field)]
    return found


# tags and proof

def squeeze(text):
    return " ".join(str(text).casefold().split())


def tags(scope):
    """The sources of the "Checked: <source>" tags in scope, without quotes or backticks."""
    sources = []
    for match in TAG.finditer(scope or ""):
        source = match.group(1).strip().strip("`'\"").strip()
        if len(squeeze(source)) >= SOURCE_CHARS:
            sources.append(source)
    return sources


def unverified(scope):
    return bool(UNVERIFIED.search(scope or ""))


def named(text, titles):
    """The titles that text names as whole words, case and all."""
    return sorted(title for title in titles
                  if re.search(r"(?<![A-Za-z0-9_-])" + re.escape(title) + r"(?![A-Za-z0-9_-])", text or ""))


def backed(sources, checks, after):
    """Whether a recorded check after the time `after` holds one of the sources."""
    wanted = [squeeze(source) for source in sources]
    for check in checks if isinstance(checks, list) else []:
        if not isinstance(check, dict) or not isinstance(check.get("time"), (int, float)):
            continue
        key = squeeze(check.get("key") or "")
        if check["time"] > after and any(source in key for source in wanted):
            return True
    return False


def check_key(tool, tool_input, title_for=None):
    """What a call checked, as text a tag can name: a Read path, a Bash command, or a SendMessage's target.

    A message to an inbox address also gets that chat's title from title_for(address), so "Checked: API" matches it.
    """
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool == "Read":
        key = tool_input.get("file_path")
    elif tool == "Bash":
        key = str(tool_input.get("command") or "")[:KEY_CHARS]
    elif tool == "SendMessage":
        target = tool_input.get("to")
        title = title_for(target) if title_for and isinstance(target, str) else None
        key = " ".join(str(part) for part in (target, title) if part)
    else:
        return None
    return key if isinstance(key, str) and key.strip() else None


def with_check(checks, check):
    """The newest CHECKS_KEPT checks, with check last."""
    kept = [item for item in (checks if isinstance(checks, list) else []) if isinstance(item, dict)]
    return (kept + [check])[-CHECKS_KEPT:]


# merges and pushes in a Bash command

def command_lines(command):
    """The command's lines without heredoc bodies, which are text and never run."""
    lines, until = [], None
    for line in str(command or "").split("\n"):
        if until is not None:
            if line.strip() == until:
                until = None
            continue
        lines.append(line)
        found = HEREDOC.search(line)
        if found:
            until = found.group(2)
    return lines


class ShellText(io.StringIO):
    """Shell text whose comments end before their line break. shlex drops a comment with readline, and the break
    still has to end the command."""

    def readline(self, *size):
        line = super().readline(*size)
        if line.endswith("\n"):
            self.seek(self.tell() - 1)
        return line


def simple_commands(text):
    """The words of each simple command, split at ;, &&, ||, |, parentheses and the line breaks outside quotes."""
    lexer = shlex.shlex(ShellText(text.replace("\\\n", "")), posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = "#"
    commands, words = [], []
    for token in lexer:
        if token and set(token) <= set(";&|()\n"):
            commands.append(words)
            words = []
        else:
            words.append(token)
    commands.append(words)
    return [words for words in commands if words]


def commands_in(command):
    """Every simple command of a Bash call. When the text as a whole does not parse, such as for a quote form only
    the shell knows, the lines that parse on their own count."""
    lines = command_lines(command)
    try:
        return simple_commands("\n".join(lines))
    except ValueError:
        pass
    found = []
    for line in lines:
        try:
            found += simple_commands(line)
        except ValueError:
            continue
    return found


def git_subcommand(words):
    rest = iter(words[1:])
    for word in rest:
        if word in GIT_OPTIONS_WITH_VALUE:
            next(rest, None)
        elif not word.startswith("-"):
            return word
    return None


def change_kind(command):
    """"merge" or "push" when the command runs git merge, git push or gh pr merge, also behind with-key, else None.

    git merge-base, an echo of the words, a quoted text and a heredoc body do not count.
    """
    for words in commands_in(command):
        while words and ASSIGNMENT.match(words[0]):
            words = words[1:]
        if words and os.path.basename(words[0]) in WITH_KEY:
            words = words[words.index("--") + 1:] if "--" in words else []
        if not words:
            continue
        program = os.path.basename(words[0])
        if program == "git" and git_subcommand(words) in ("merge", "push"):
            return git_subcommand(words)
        if program == "gh" and [word for word in words[1:] if not word.startswith("-")][:2] == ["pr", "merge"]:
            return "merge"
    return None

"""The background chats a private chat starts are private too.

In a private chat, or in a background chat it started, a Bash command that runs `claude --bg` or
`claude --background`, or a foreground `claude -p` or `claude --print`, gets two changes before it runs. `env -u`
unsets the chat's own two variables and hub's start mark, so the new chat does not take them from the shell. One
`--settings` gives all three back with the root's id, so the new chat's SessionStart can arm it under the root
(private_chats.arm). Only a start with the start mark arms, so a chat that a daemon started with the two variables
it took from a start hub did not rewrite stays normal. The user's own last `--settings` is merged into that one:
its values stay, and ours win. A settings file is read and never written. The rest of the command stays as
typed. A command that only mentions claude in a quoted string is left alone.

Everything here is pure and takes plain values, except reading a settings file.
"""
import json
import os
import shlex

from . import private_chats, sessions

BACKGROUND_FLAGS = ("--bg", "--background")
PREFIX = f"env -u {private_chats.VARIABLE} -u {private_chats.SKIP_HISTORY} -u {private_chats.START_MARK} "
SEPARATORS = ";&|()\n"
# Words that run the next word as the command, so `nohup claude --bg` starts a background chat too. env, with its
# assignments and its -i and -u NAME, is one more.
RUNNERS = ("command", "exec", "nohup")


def segments(command):
    """The simple commands of a shell command line, each a list of (value, start, end): a word with its quotes
    taken away, and where it sits in the line. Words inside a quoted string stay one word, so a quoted mention
    never reads as a command. A # at the start of a word starts a comment."""
    found, words, place = [], [], 0
    value, start = None, None

    def end_word(end):
        nonlocal value, start, words
        if value is not None:
            words = [*words, (value, start, end)]
        value, start = None, None

    while place < len(command):
        char = command[place]
        if char in " \t":
            end_word(place)
        elif char in SEPARATORS:
            end_word(place)
            if words:
                found, words = [*found, words], []
        elif char == "#" and value is None:
            newline = command.find("\n", place)
            place = len(command) if newline < 0 else newline
            continue
        else:
            if value is None:
                value, start = "", place
            if char == "'":
                close = command.find("'", place + 1)
                close = len(command) if close < 0 else close
                value, place = value + command[place + 1:close], close + 1
                continue
            if char == '"':
                place += 1
                while place < len(command) and command[place] != '"':
                    if command[place] == "\\" and place + 1 < len(command) and command[place + 1] in '\\"$`\n':
                        place += 1
                    value, place = value + command[place], place + 1
                place += 1
                continue
            if char == "\\" and place + 1 < len(command):
                value, place = value + command[place + 1], place + 2
                continue
            value += char
        place += 1
    end_word(len(command))
    return [*found, words] if words else found


def is_assignment(word):
    name, equals, _ = word.partition("=")
    return bool(equals) and name.replace("_", "a").isalnum() and not name[0].isdigit()


def background_start(words):
    """The place of the claude word in a simple command that starts a background chat or a -p run, or None."""
    place, after_env = 0, False
    while place < len(words):
        word = words[place][0]
        if after_env and word in ("-u", "--unset"):
            place += 2  # env -u NAME
        elif is_assignment(word) or word in RUNNERS or after_env and word in ("-i", "-"):
            place += 1
        elif os.path.basename(word) == "env":
            place, after_env = place + 1, True
        else:
            break
    if place >= len(words) or os.path.basename(words[place][0]) != "claude":
        return None
    starts = any(word[0] in BACKGROUND_FLAGS or sessions.PRINT_FLAG.fullmatch(word[0]) for word in words[place + 1:])
    return place if starts else None


def settings_words(words):
    """Each --settings of the words as (first word, last word, value)."""
    found, place = [], 0
    while place < len(words):
        word = words[place][0]
        if word == "--settings" and place + 1 < len(words):
            found, place = [*found, (place, place + 1, words[place + 1][0])], place + 2
            continue
        if word.startswith("--settings="):
            found = [*found, (place, place, word.split("=", 1)[1])]
        place += 1
    return found


def read_settings(value, cwd):
    """The settings an inline JSON or a settings file holds, or None when they cannot be read as an object."""
    try:
        if value.lstrip().startswith("{"):
            settings = json.loads(value)
        else:
            with open(os.path.join(cwd or os.getcwd(), os.path.expanduser(value)), encoding="utf-8") as handle:
                settings = json.load(handle)
    except (OSError, ValueError):
        return None
    return settings if isinstance(settings, dict) else None


def merged_settings(settings, root, token):
    """The user's settings with the root's id, the history switch and this start's one-time token in their env.
    Ours win, the rest stays."""
    environment = settings.get("env") if isinstance(settings.get("env"), dict) else {}
    marks = {private_chats.VARIABLE: root, private_chats.SKIP_HISTORY: "1", private_chats.START_MARK: token}
    return dict(settings, env=dict(environment, **marks))


def edits_for(command, words, place, root, cwd, new_token):
    """The (start, end, text) edits that make one background start private. The user's last --settings is merged
    into ours and every --settings is taken out. When that last one cannot be read, such as a path with a shell
    variable in it, the user's stay as typed and ours follows them."""
    claude, arguments = words[place], words[place + 1:]
    found = settings_words(arguments)
    last = read_settings(found[-1][2], cwd) if found else {}
    ours = " --settings " + shlex.quote(json.dumps(merged_settings(last or {}, root, new_token(root))))

    def taken_out(first, final):  # the words with the blanks before them
        return len(command[:arguments[first][1]].rstrip(" \t")), arguments[final][2], ""

    if last is None:  # ours goes after theirs, so ours still wins where the last --settings counts
        after = arguments[found[-1][1]][2]
        return [(claude[1], claude[1], PREFIX), (after, after, ours)]
    removed = [taken_out(first, final) for first, final, _ in found]
    return [(claude[1], claude[1], PREFIX), (claude[2], claude[2], ours), *removed]


def rewritten(command, root, cwd=None, new_token=private_chats.new_start_token):
    """The command with each background start made private, or None when it starts none. Each start gets its own
    token from new_token(root)."""
    edits = [edit for words in segments(command) for place in [background_start(words)] if place is not None
             for edit in edits_for(command, words, place, root, cwd, new_token)]
    if not edits:
        return None
    for start, end, text in sorted(edits, key=lambda edit: (edit[0], edit[1]), reverse=True):
        command = command[:start] + text + command[end:]
    return command


def with_private_starts(result, hook_input, environment):
    """A private chat's PreToolUse answer, with updatedInput for a Bash command that starts a background chat. The
    root is the id in the chat's variable, which is its own id in the launched chat and the root's in a background
    chat. Nothing else of the answer changes."""
    root = environment.get(private_chats.VARIABLE)
    if hook_input.get("tool_name") != "Bash" or not private_chats.is_safe_id(root):
        return result
    tool_input = (result or {}).get("updated_input") or hook_input.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    changed = rewritten(command, root, hook_input.get("cwd")) if isinstance(command, str) else None
    if changed is None:
        return result
    return dict(result or {}, updated_input=dict(tool_input, command=changed))

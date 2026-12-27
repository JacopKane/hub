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
import functools
import json
import os
import shlex

from . import private_chats, sessions

BACKGROUND_FLAGS = ("--bg", "--background")
PREFIX = f"env -u {private_chats.VARIABLE} -u {private_chats.SKIP_HISTORY} -u {private_chats.START_MARK} "
# A -p run is the shell's own child, so it keeps the history switch in its process env too. It then saves no
# transcript even if the env of --settings does not reach it. It drops CLAUDE_JOB_DIR, so a run from a background
# chat's shell is listed as a -p run and not as that background chat.
PRINT_PREFIX = (f"env -u {private_chats.VARIABLE} -u {private_chats.START_MARK} -u CLAUDE_JOB_DIR "
                f"{private_chats.SKIP_HISTORY}=1 ")
SEPARATORS = ";&|()\n"
# Words that run the next word as the command, so `nohup claude --bg` and `timeout 60 claude -p` start a chat too.
# Their options and the plain words they take, such as the 60, come from the task list's wrapper table. env, with
# its assignments and its -i and -u NAME in their short and long forms, is one more.
RUNNERS = ("caffeinate", "command", "exec", "nice", "nohup", "timeout", "time")


def heredoc_word(command, place):
    """The delimiter word of a heredoc whose << or <<- ends at place, with its quotes taken away, and whether a
    quote or backslash was in it. None when no word follows."""
    place = len(command) - len(command[place:].lstrip(" \t"))
    word, quoted = "", False
    while place < len(command) and command[place] not in " \t<>" + SEPARATORS:
        char = command[place]
        if char in "'\"":
            close = command.find(char, place + 1)
            close = len(command) if close < 0 else close
            word, place, quoted = word + command[place + 1:close], close + 1, True
        elif char == "\\" and place + 1 < len(command):
            word, place, quoted = word + command[place + 1], place + 2, True
        else:
            word, place = word + char, place + 1
    return (word, quoted) if word else None


def past_heredoc(command, place, delimiter, strip_tabs):
    """Where the delimiter line starts and where the line after it starts, for a heredoc text that starts at
    place, or None when no line equals the delimiter. <<- takes away the tabs at the start of each line first."""
    while place < len(command):
        newline = command.find("\n", place)
        end = len(command) if newline < 0 else newline
        line = command[place:end]
        if (line.lstrip("\t") if strip_tabs else line) == delimiter:
            return place, end + 1
        place = end + 1
    return None


def past_heredocs(command, place, heredocs):
    """Where the commands go on after the texts of the heredocs read on the line that ends just before place, and
    the (start, end) of each text whose delimiter was not quoted, since the shell still runs the $(...) and
    backticks in that text. When one has no delimiter line, as with the << in $((1 << 2)), the lines are read as
    commands, as before."""
    end, texts = place, []
    for delimiter, strip_tabs, quoted in heredocs:
        found = past_heredoc(command, end, delimiter, strip_tabs)
        if found is None:
            return place, []
        texts, end = texts if quoted else [*texts, (end, found[0])], found[1]
    return min(end, len(command)), texts


def heredoc_start(command, place):
    """Where the << or <<- at place ends, and the heredoc it starts as (delimiter, strip_tabs, quoted), or None as
    the heredoc when no word follows."""
    after = place + 3 if command.startswith("<<-", place) else place + 2
    delimiter = heredoc_word(command, after)
    return after, None if delimiter is None else (delimiter[0], after == place + 3, delimiter[1])


WORD_ENDS = " \t\n;&|()<>"
# Words after which the next word starts a command, so a case there opens a case.
COMMAND_WORDS = frozenset(("!", "{", "do", "elif", "else", "if", "then", "until", "while"))
CASE_BRANCH_ENDS = (";;&", ";;", ";&")


def quote_end(command, place, end, escapes=False):
    """Where the string that the quote at place opens ends, just past its closing quote. A backslash keeps the next
    character in a double-quoted string, and in a $'...' string when escapes is set."""
    char, place = command[place], place + 1
    while place < end and command[place] != char:
        place += 2 if (char == '"' or escapes) and command[place] == "\\" else 1
    return place + 1


def arithmetic_end(command, place, end):
    """Where the $((...)) that starts at place ends, just past its )), or None when none starts there. A $(( whose
    first ( closes before a ) that does not follow it, as in $((cd seeds); ls), opens a $(...) with a subshell in
    it, as the shell reads it."""
    if not command.startswith("$((", place):
        return None
    close = paren_end(command, place + 3, end)
    return close + 2 if command.startswith("))", close) else None


def brace_end(command, place, end):
    """Where the } that closes a ${ starts, for a ${ that ends at place, or end when none does before it. A quoted
    string, the character after a backslash, a $(...) and a backtick span in it are read whole, so a # or ) in it
    ends nothing, as in ${x/ #/} or ${x:-)}."""
    depth = 1
    while place < end:
        char = command[place]
        expansion = expansion_end(command, place, end) if char in "$`" else None
        if char == "\\":
            place += 2
        elif char in "'\"":
            place = quote_end(command, place, end)
        elif expansion is not None:
            place = expansion
        elif char == "}" and depth == 1:
            return place
        else:
            depth, place = depth + {"{": 1, "}": -1}.get(char, 0), place + 1
    return end


def expansion_end(command, place, end):
    """Where the $$, $((...)), $(...), ${...}, $'...' or backtick span that starts at place ends, just past it, or
    end when it does not close before end, or None when none starts there. $$ is the process id, so a ( right
    after it opens nothing."""
    if command.startswith("$$", place):
        return place + 2
    arithmetic = arithmetic_end(command, place, end)
    if arithmetic is not None:
        return min(arithmetic, end)
    if command.startswith("$(", place):
        return min(substitution_end(command, place + 2, end) + 1, end)
    if command.startswith("${", place):
        return min(brace_end(command, place + 2, end) + 1, end)
    if command.startswith("$'", place):  # a $'...' string, where \' does not end it
        return min(quote_end(command, place + 1, end, escapes=True), end)
    if command.startswith("`", place):
        return min(quote_end(command, place, end, escapes=True), end)
    return None


def word_after(command, place, end):
    """Where the word that starts at place ends, and its text, or None as the text when a quote, a backslash or an
    expansion is in it, since such a word is no keyword. A quote inside $(...) opens a string again. A $(...),
    $((...)), ${...}, $'...' or backtick span in the word is read whole, so a # or ) in it, or a # right after it,
    ends nothing. A ( inside a word, as in zsh's /usr/(#i)BIN, opens a group of the word that its ) closes."""
    start, plain = place, True
    while place < end and (command[place] not in WORD_ENDS or command[place] == "("):
        expansion = expansion_end(command, place, end)
        if expansion is not None:
            place, plain = expansion, False
        elif command[place] == "(":
            place, plain = paren_end(command, place + 1, end) + 1, False
        elif command[place] in "'\"\\":
            place, plain = (place + 2 if command[place] == "\\" else quote_end(command, place, end)), False
        else:
            place += 1
    return min(place, end), command[start:place] if plain else None


def after_word(cases, word, at_command):
    """The states of the open case commands, innermost last, and whether a command starts next, after one word. A
    case goes from its subject to the word in, then to a pattern, which a ) ends."""
    state = cases[-1] if cases else None
    if state == "subject":
        return (*cases[:-1], "in"), False
    if state == "in":
        return ((*cases[:-1], "pattern") if word == "in" else cases), False
    if state == "pattern":
        return (cases[:-1] if word == "esac" else cases), False
    if at_command and word == "case":
        return (*cases, "subject"), False
    if at_command and word == "esac" and state == "body":
        return cases[:-1], False
    return cases, word in COMMAND_WORDS


def substitution_end(command, place, end):
    """Where the ) that closes a $( starts, for a $( that ends at place, or end when none does before it. The text of
    a heredoc inside is skipped, so a quote or a ) in it ends nothing. A # that starts a word starts a comment, and
    the ) that ends a case pattern, such as winter), closes nothing. A ( where no command starts, as in
    [[ a =~ (a|b)#c ]], opens a group of a word, so the # after its ) is text."""
    depth, heredocs, cases, at_command = 1, [], (), True
    while place < end:
        char, state = command[place], cases[-1] if cases else None
        in_pattern = state == "pattern"
        branch_end = next((ending for ending in CASE_BRANCH_ENDS if command.startswith(ending, place)), None) \
            if state == "body" else None
        if char == "\n" and heredocs:
            place, heredocs, at_command = min(past_heredocs(command, place + 1, heredocs)[0], end), [], True
        elif char in " \t":
            place += 1
        elif branch_end:  # ;; and its kin end a case branch, so a pattern comes next
            place, cases, at_command = place + len(branch_end), (*cases[:-1], "pattern"), True
        elif char in "\n;&|":
            place, at_command = place + 1, True
        elif command.startswith("<<<", place):  # a here-string, not a heredoc
            place += 3
        elif command.startswith("<<", place):
            place, heredoc = heredoc_start(command, place)
            heredocs = heredocs if heredoc is None else [*heredocs, heredoc]
        elif char in "<>":
            place += 1
        elif char == "#":  # a word starts here, since word_after reads a # inside one, as in $(whoami)#tag
            newline = command.find("\n", place, end)
            place = end if newline < 0 else newline
        elif char == "(" and not at_command and not in_pattern:
            place, word = word_after(command, place, end)
            cases, at_command = after_word(cases, word, at_command)
        elif char == "(":  # a ( before a case pattern is the shell's optional one, which nests nothing
            depth, place, at_command = depth + (0 if in_pattern else 1), place + 1, True
        elif char == ")" and in_pattern:
            place, cases, at_command = place + 1, (*cases[:-1], "body"), True
        elif char == ")":
            if depth == 1:
                return place
            depth, place, at_command = depth - 1, place + 1, False
        else:
            place, word = word_after(command, place, end)
            cases, at_command = after_word(cases, word, at_command)
    return end


def paren_end(command, place, end):
    """Where the ) that closes a ( starts, for a ( that ends at place, or end when none does before it. It counts each
    ( and ), and skips a quoted string and the character after a backslash, which is how hub read a heredoc's $(...)
    before it read comments and case patterns there."""
    depth = 1
    while place < end:
        char = command[place]
        if char == "\\":
            place += 2
            continue
        if char in "'\"":  # a quote inside $(...) opens a string again
            place += 1
            while place < end and command[place] != char:
                place += 2 if char == '"' and command[place] == "\\" else 1
            place += 1
            continue
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth == 0:
            return place
        place += 1
    return end


def substitutions(command, place, end, plain=False):
    """The (start, end) of the inside of each $(...) and backtick span in a heredoc text from place to end. A quote
    in the text opens no string, and a backslash keeps the next character as text. A plain reading ends a $(...) at
    the ) that matches its (, as paren_end counts."""
    spans = []
    while place < end:
        if command[place] == "\\" or command.startswith("$$", place):  # $$ is the process id, so $$( opens nothing
            place += 2
        elif not plain and arithmetic_end(command, place, end) is not None:  # a sum runs no command
            place = arithmetic_end(command, place, end)
        elif command.startswith("$(", place):
            close = (paren_end if plain else substitution_end)(command, place + 2, end)
            spans, place = [*spans, (place + 2, close)], close + 1
        elif command[place] == "`":
            close = place + 1
            while close < end and command[close] != "`":
                close += 2 if command[close] == "\\" else 1
            spans, place = [*spans, (place + 1, min(close, end))], close + 1
        else:
            place += 1
    return spans


def inner_segments(command, place, end):
    """The simple commands inside the $(...) that starts at place and ends just before end, with their places in the
    whole command, or none when another expansion, such as a $((...)) or a backtick span, starts there."""
    if not command.startswith("$(", place) or arithmetic_end(command, place, end) is not None:
        return []
    return [[(word, first + place + 2, last + place + 2) for word, first, last in inner]
            for inner in segments(command[place + 2:end - 1])]


def substitution_segments(command, start, end, plain=False):
    """The simple commands of each $(...) and backtick span in an unquoted heredoc's text, read as segments reads
    any command, with their places in the whole command."""
    return [[(value, first + inner, last + inner) for value, first, last in words]
            for inner, close in substitutions(command, start, end, plain)
            for words in segments(command[inner:close], plain)]


def word_group(command, place, value, words):
    """Whether the ( at place opens a group inside a word rather than a subshell: a ( inside a word, as in zsh's
    *(#qN/) or an array x=(a b), or one that starts the pattern after =~ in [[ ]], as in [[ a =~ (a|b)#c ]]. The ()
    of a function and the ( of a <(...) or >(...) still open nothing new."""
    if value is None:
        return bool(words) and words[-1][0] == "=~" and any(word == "[[" for word, _, _ in words)
    return not command.startswith("()", place) and not value.endswith(("<", ">"))


def segments(command, plain=False):
    """The simple commands of a shell command line, each a list of (value, start, end): a word with its quotes
    taken away, and where it sits in the line. Words inside a quoted string stay one word, so a quoted mention
    never reads as a command. A # at the start of a word starts a comment. The text of a heredoc is skipped, so a
    plain line in it starts no command, and a quote in it opens no string. When its delimiter is not quoted, the
    $(...) and backtick spans in that text are still read as commands, as the shell runs them. A $(...) inside
    double quotes is read whole, so a quote in a heredoc in it does not end the string, and its commands are read
    too, as the shell runs them. A $((...)) or backtick span inside double quotes is read whole as well, and so
    is each $(...), $((...)), ${...}, $'...' and backtick span in a word outside quotes, so a # right after one,
    as in $(whoami)#tag, is text. A ( that word_group takes is read with its word, and the commands in a
    double-quoted string that never closes are not read, since no shell runs them. A plain reading reads
    double-quoted text as plain string text up to the next ", reads none of those spans or groups whole, and ends a
    $(...) in a heredoc's text as paren_end does."""
    found, words, place, heredocs = [], [], 0, []
    value, start = None, None

    def end_word(end):
        nonlocal value, start, words
        if value is not None:
            words = [*words, (value, start, end)]
        value, start = None, None

    while place < len(command):
        char = command[place]
        if char == "\\" and command[place + 1:place + 2] == "\n":  # the shell drops a backslash and line break
            place += 2
            continue
        if char in " \t":
            end_word(place)
        elif char == "(" and not plain and word_group(command, place, value, words):
            array = (value or "").endswith("=")  # an array's words can hold a # comment, as a $(...) can
            close = (substitution_end if array else paren_end)(command, place + 1, len(command))
            value, start = (value or "") + command[place:close + 1], place if value is None else start
            place = close + 1
            continue
        elif char in SEPARATORS:
            end_word(place)
            if words:
                found, words = [*found, words], []
            if char == "\n" and heredocs:
                place, texts = past_heredocs(command, place + 1, heredocs)
                found = [*found, *(text_words for text_start, text_end in texts
                                   for text_words in substitution_segments(command, text_start, text_end, plain))]
                heredocs = []
                continue
        elif char == "#" and value is None:
            newline = command.find("\n", place)
            place = len(command) if newline < 0 else newline
            continue
        else:
            if value is None:
                value, start = "", place
            if command.startswith("<<<", place):  # a here-string, not a heredoc
                value, place = value + "<<<", place + 3
                continue
            if command.startswith("<<", place):
                after, heredoc = heredoc_start(command, place)
                heredocs = heredocs if heredoc is None else [*heredocs, heredoc]
                value, place = value + command[place:after], after
                continue
            expansion = None if plain else expansion_end(command, place, len(command))
            if expansion is not None and command.startswith("$'", place):
                value, place = value + command[place + 2:expansion - 1], expansion
                continue
            if expansion is not None:
                found = [*found, *inner_segments(command, place, expansion)]
                value, place = value + command[place:expansion], expansion
                continue
            if char == "'":
                close = command.find("'", place + 1)
                close = len(command) if close < 0 else close
                value, place = value + command[place + 1:close], close + 1
                continue
            if char == '"':
                place, quoted = place + 1, []
                while place < len(command) and command[place] != '"':
                    if command[place:place + 2] == "\\\n":
                        place += 2
                        continue
                    if command.startswith("$$", place):  # the process id, so a ( right after it is plain text
                        value, place = value + "$$", place + 2
                        continue
                    if not plain and (command.startswith("$(", place) or command[place] == "`"):
                        close = expansion_end(command, place, len(command))  # read whole, heredocs and all
                        quoted = [*quoted, *inner_segments(command, place, close)]
                        value, place = value + command[place:close], close
                        continue
                    if command[place] == "\\" and place + 1 < len(command) and command[place + 1] in '\\"$`':
                        place += 1
                    value, place = value + command[place], place + 1
                found = [*found, *quoted] if place < len(command) else found  # no shell runs an unclosed string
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
    """The place of the claude word in a simple command that starts a background chat or a -p run, or None. None
    too when a runner's word may expand into several, so the word after it is not sure to be claude."""
    place, after_env = 0, False
    while place < len(words):
        word = words[place][0]
        if after_env and word in ("-u", "--unset"):
            place += 2  # env -u NAME
        elif (is_assignment(word) or after_env and word in ("-i", "-", "--ignore-environment")
              or after_env and (word.startswith("--unset=") or word.startswith("-u") and len(word) > 2)):
            place += 1
        elif os.path.basename(word) in RUNNERS:
            from . import tasks  # only here, so a hook with no runner in its command does not load the task list

            try:
                place = tasks.past_options([value for value, _, _ in words], place + 1,
                                           *tasks.WRAPPERS[os.path.basename(word)])
            except ValueError:
                return None
            after_env = False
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
    prefix = PREFIX if any(word[0] in BACKGROUND_FLAGS for word in arguments) else PRINT_PREFIX
    found = settings_words(arguments)
    last = read_settings(found[-1][2], cwd) if found else {}
    ours = " --settings " + shlex.quote(json.dumps(merged_settings(last or {}, root, new_token(root))))

    def taken_out(first, final):  # the words with the blanks before them
        return len(command[:arguments[first][1]].rstrip(" \t")), arguments[final][2], ""

    if last is None:  # ours goes after theirs, so ours still wins where the last --settings counts
        after = arguments[found[-1][1]][2]
        return [(claude[1], claude[1], prefix), (after, after, ours)]
    removed = [taken_out(first, final) for first, final, _ in found]
    return [(claude[1], claude[1], prefix), (claude[2], claude[2], ours), *removed]


def starts(command):
    """Each start in the command as (words, place of the claude word), in the order of the command. hub reads the
    command twice. The first reading also reads the commands inside a double-quoted $(...), and takes a # or ) there
    the way bash 5 does. The second is the plain reading, which reads that $(...) as string text and ends a
    heredoc's $(...) at its matching ), the way bash 3.2 reads a $(...) inside double quotes. zsh and the two bash
    versions do not agree on every # and ( inside a $(...), so a start that either reading finds gets the marks.
    Where both find it, the words of the first reading count."""
    found = sorted(((words, place, plain) for plain in (False, True) for words in segments(command, plain)
                    for place in [background_start(words)] if place is not None),
                   key=lambda start: (start[0][start[1]][1], start[2]))
    return [(words, place) for index, (words, place, _) in enumerate(found)
            if index == 0 or found[index - 1][0][found[index - 1][1]][1] != words[place][1]]


def clashes(edits, others):
    """Whether one of the edits changes text that one of the others changes too, so applying both would garble it."""
    return any(start < other_end and other_start < end
               for start, end, _ in edits for other_start, other_end, _ in others)


def rewritten(command, root, cwd=None, new_token=private_chats.new_start_token):
    """The command with each background start made private, or None when it starts none. Each start gets its own
    token from new_token(root). A start whose edits would change text that an earlier start's edits change, such as
    one inside the --settings that an earlier start takes out, is left as typed."""
    def with_start(edits, start):
        words, place = start
        trial = edits_for(command, words, place, root, cwd, lambda _root: "")
        return edits if clashes(trial, edits) else [*edits, *edits_for(command, words, place, root, cwd, new_token)]

    edits = functools.reduce(with_start, starts(command), [])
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

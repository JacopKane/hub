"""The `allow-file` command: puts one path on the state files guard's allowed list.

    allow-file <path> --words "<the user's words that name the path>"

The path is a full .md path, or one that starts with ~. The words must name
it, in full or in its ~ form. The list change goes to hub's history with the
words as its reason, so the history shows who asked for which file. From a
private chat the reason stays empty, since hub keeps nothing of that chat.

From a chat, the guard's hook lets this command run only in the coordinator
chat, or in an interactive main chat while no coordinator chat runs, and only when the
words are the user's own, as typed in that chat or picked in its question
dialog. Typed outside a chat, it runs as the user's own change.
"""
import os
import re
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files, private_chats  # noqa: E402

PART = "state_files"
ALLOWED = f"{PART}.allowed"
USAGE = 'usage: allow-file <path> --words "<the user\'s words that name the path>"'
# A named path ends here: notes.md does not match inside notes.md.bak, but a full stop after it is fine.
PATH_END = r"(?![\w~/-]|\.\w)"


def expanded(path):
    """The path with a leading ~ made full. Other paths are kept as given."""
    if path == "~" or path.startswith("~/"):
        return files.home() + path[1:]
    return path


def short_form(path):
    """The path with the home folder written as ~, or None when it is not under home."""
    home = files.home().rstrip("/")
    return "~" + path[len(home):] if path.startswith(home + "/") else None


def usable(path):
    """The full, normalized path when it is a full .md path, else None."""
    if not isinstance(path, str) or not path.strip():
        return None
    path = expanded(path.strip())
    if not os.path.isabs(path) or not path.lower().endswith(".md"):
        return None
    return os.path.normpath(path)


def names(words, path):
    """Whether the words name the full path, as written or with ~ for the home folder."""
    if not isinstance(words, str):
        return False
    forms = [form for form in (path, short_form(path)) if form]
    return any(re.search(re.escape(form) + PATH_END, words) for form in forms)


def arguments(words):
    """(path, the user's words) from the command's words, or None when they do not fit the usage."""
    path, quoted, index = None, None, 0
    while index < len(words):
        word = words[index]
        if word == "--words" and index + 1 < len(words):
            quoted, index = words[index + 1], index + 2
            continue
        if word.startswith("--words="):
            quoted = word[len("--words="):]
        elif path is None and not word.startswith("--"):
            path = word
        else:
            return None
        index += 1
    if path is None or not isinstance(quoted, str) or not quoted.strip():
        return None
    return path, quoted


def main(words):
    found = arguments(words)
    if found is None:
        print(USAGE, file=sys.stderr)
        return 2
    path, quoted = found
    full = usable(path)
    if full is None:
        print(f"allow-file takes a full path to a .md file, such as ~/.claude/projects/<project>/notes.md, "
              f"not {path}", file=sys.stderr)
        return 2
    if not names(quoted, full):
        print(f"the words do not name {full} in full, so the list stays as it is", file=sys.stderr)
        return 2
    # hub keeps nothing of a private chat, so its words stay out of hub's history. The path still goes in.
    reason = "" if private_chats.in_calling_chat() else " ".join(quoted.split())
    with files.locked("allow-file.lock"):  # so a second allow-file reads the list only after this one wrote it
        return allow(full, reason)


def allow(full, reason):
    """Add the path to the list, with the user's words as the reason."""
    from hub import changes, resolve  # noqa: E402

    flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
    old = [item for item in flags.get(ALLOWED, {}).get("set") or [] if isinstance(item, str)]
    if full in old:
        print(f"{full} is on the allowed list already")
        return 0
    try:
        changes.set_flag(ALLOWED, old + [full], by="model" if files.in_tool_call() else "user",
                         reason=reason)
    except changes.ChangeError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(f"{full} may now be made in the project's Claude folder")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

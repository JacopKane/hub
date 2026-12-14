"""The key store's commands in hub's step: the names of the stored keys, and the removal of one.

    key list
    key remove WEATHER_API_KEY --words "<the user's words>"

From a chat, key remove works only with the pass that handler.py leaves for the
chat that speaks for the user. One whole sentence of the user's newest message
there must be the request and nothing else, such as "Remove WEATHER_API_KEY" or
"please delete the weather key". It names the key as it is stored, or with words
of its name that fit no other stored key. A message that also says "no", "wait"
or the like is no request. The words after --words must be in that message. In
the user's own Terminal it needs no words.

hub's switch skill pre-approves every command of the step. So the step has no
command that runs a program or stores a key. with-key and store-key are files
of their own, and Claude Code asks about them like any other command.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import key_items  # noqa: E402
from key_items import KeyStoreError  # noqa: E402

USAGE = 'use key list, or key remove WEATHER_API_KEY --words "<the user\'s words>"'
# The whole sentence, with a few small words around the key. A question is no request.
REQUEST = re.compile(r"(?:(?:please|now) )*(?:remove|delete) (?:(?:the|my) )*([\w -]+?)(?: key)?"
                     r"(?: from (?:(?:the|my) )?(?:key store|keychain|keyring))?(?: (?:please|now))*[.!]*", re.IGNORECASE)
# Two letters stand before the stop, so "1." and "e.g." end no sentence. A line break alone ends none either.
SENTENCE_END = re.compile(r"(?<=[^\W\d_]{2}[.!?])\s+")
# The first sign of quoted or pasted text: code, quotes, > or an indented line. Nothing after it counts.
QUOTED = re.compile(r"[`\"\u201c-\u201f\u00ab\u00bb<>]|~~~|(?<!\w)['\u2018\u2019]|['\u2019](?!\w)|^(?: {4}|\t)",
                    re.MULTILINE)
# A message with one of these may take the request back, as in "Remove the weather key. No, keep it."
TAKES_BACK = re.compile(r"\b(?:no|nope|nah|not|never|leave|don.?t|wait|stop|keep|cancel|undo|instead)\b", re.IGNORECASE)
KIND_WORDS = frozenset(["api", "key", "token", "secret", "password"])  # they do not say which key is meant


def list_keys():
    names = key_items.stored_names()
    if not names:
        print("No key is stored. Store one in your own Terminal with "
              f"{key_items.shown_command('store-key')} WEATHER_API_KEY")
        return
    missing, problem = [], None
    try:
        missing = key_items.missing_names(names)
    except KeyStoreError as error:
        problem = f"hub could not check that the {key_items.STORE.called} still holds them. {error}"
    width = max(map(len, names))
    for name, stored in names.items():
        gone = f", but not in the {key_items.STORE.called} any more" if name in missing else ""
        print(f"{name.ljust(width)}  stored {stored[:10]}{gone}")
    held = [name for name in names if name not in missing]
    if held:
        print(f"To run a command with a key: {key_items.shown_command('with-key')} {held[0]} -- <command>")
    if problem:
        print(problem)


def asked_keys(message, names, only_whole_names=False):
    """The names that the user's message asks to remove, each in a whole sentence that asks nothing else.

    With only_whole_names, words that fit one name do not count, because another key they fit may be on no list."""
    from hub import prompts
    message = prompts.typed_part(message)
    if TAKES_BACK.search(message):
        return set()
    message = message.split(prompts.MESSAGE_LEAD, 1)[0]  # here also in the middle of a line, since a removal is final
    quoted = QUOTED.search(message)
    asked = set()
    for sentence in SENTENCE_END.split(message[:quoted.end()] if quoted else message):
        request = REQUEST.fullmatch(" ".join(sentence.replace(",", " ").split()))
        if not request:
            continue
        key = request[1]
        words = set(re.split(r"[ _-]+", key.lower()))
        fitting = [name for name in names if not only_whole_names
                   and words - KIND_WORDS and words <= set(name.lower().split("_"))]
        asked.update([key] if key in names else fitting if len(fitting) == 1 else [])
    return asked


def check_words(name, quoted):
    """Refuse a chat's removal unless the user's newest message there asks for exactly this."""
    import remove_pass
    from hub import user_words
    ask = f"Ask the user in the question dialog, with \"Remove {name}\" as an answer to pick."
    transcript = remove_pass.take(os.environ.get("CLAUDE_CODE_SESSION_ID"))
    if transcript is None:
        raise KeyStoreError("Nothing was removed. Only the chat that speaks for the user removes a key, and one command "
                            "removes one key. That chat is the coordinator, or a chat the user types in while no "
                            "coordinator runs, and never an agent.")
    try:
        newest = " ".join(user_words.user_texts(transcript)[-1:])
    except OSError:
        newest = ""
    if not quoted.strip() or " ".join(quoted.split()) not in " ".join(newest.split()):
        raise KeyStoreError(f"The words after --words are not in the user's newest message here, so nothing was removed. {ask}")
    listed = key_items.stored_names()
    if name not in asked_keys(newest, {*listed, name}, name not in listed or key_items.may_lack_names()):
        raise KeyStoreError(f"The user's newest message does not plainly ask to remove {name} and nothing else, so nothing "
                            f"was removed. {ask}")


def remove_key(name, quoted):
    if not key_items.is_key_name(name):
        raise KeyStoreError("That is not the name of a key, so nothing was removed. key list shows the names.")
    if key_items.load_files().in_tool_call() or not sys.stdin.isatty():
        check_words(name, quoted)
    held, damaged_list = key_items.remove(name)
    if held:
        print(f"Removed {name} from the {key_items.STORE.called} and from hub's list. hub has no copy of it. The key still works "
              "at the service it is for until someone deletes it there.")
    else:
        print(f"{name} was already gone from the {key_items.STORE.called}, so hub took its name off the list.")
    if damaged_list:
        print(damaged_list)


def main(words):
    try:
        if words == ["list"]:
            list_keys()
        elif words[:1] == ["remove"] and len(words) == 2:
            remove_key(words[1], "")
        elif words[:1] == ["remove"] and len(words) == 4 and words[2] == "--words":
            remove_key(words[1], words[3])
        else:
            print(f"hub: {USAGE}. To store a key, the user runs store-key in their own Terminal.", file=sys.stderr)
            return 1
    except KeyStoreError as error:
        print(f"hub: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

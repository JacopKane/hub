"""key_store: says which chat may remove a key, and what the doctor says about the stored keys.

A chat removes a key only with the user's own words. Two places check that,
because each knows what the other can not. This hook knows whether the call
comes from an agent, and whether the chat speaks for the user. It leaves a pass
for that chat, which key_cli.py takes when it runs. key_cli.py gets the real
words of the command, and checks them against the user's newest message. With no
pass it removes nothing, so a call this hook did not see can not remove a key.
"""
import os
import re
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
for folder in (LIB, os.path.dirname(os.path.realpath(__file__))):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import key_items  # noqa: E402
import remove_pass  # noqa: E402

REMOVES = re.compile(r"\bkey\W+remove\b")


def handle(event, hook_input, flags, answer):
    command = (hook_input.get("tool_input") or {}).get("command")
    if event != "PreToolUse" or not isinstance(command, str) or not REMOVES.search(command):
        return
    session, transcript = hook_input.get("session_id"), hook_input.get("transcript_path")
    remove_pass.take(session)  # an earlier pass never serves a later call, such as one from an agent
    from hub import user_words  # only a call that could remove a key needs it
    if isinstance(transcript, str) and user_words.speaks_for_user(hook_input, flags):
        remove_pass.leave(session, transcript)


def doctor(flags):
    """One line when the store lost keys of the list. With no stored key it asks the store nothing."""
    try:
        missing = key_items.missing_names(key_items.stored_names())
    except key_items.KeyStoreError as error:
        return [("warning", str(error))]
    if not missing:
        return []
    return [("warning", f"hub's list still has {', '.join(missing)}, but the {key_items.STORE.called} does not. A command "
             f"that needs such a key does not start. Store it again with {key_items.shown_command('store-key')} {missing[0]}, or "
             f"say \"remove {missing[0]}\" to take the name off the list.")]

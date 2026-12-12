"""The key store's command in hub's step: the names of the stored keys.

    key list

hub's switch skill pre-approves every command of the step. So the step has no
command that runs a program or stores a key. with-key and store-key are files
of their own, and Claude Code asks about them like any other command.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import key_items  # noqa: E402


def list_keys():
    names = key_items.stored_names()
    if not names:
        print("No key is stored. Store one in your own Terminal with "
              f"{key_items.shown_command('store-key')} WEATHER_API_KEY")
        return
    width = max(map(len, names))
    for name, stored in names.items():
        print(f"{name.ljust(width)}  stored {stored[:10]}")
    print(f"To run a command with a key: {key_items.shown_command('with-key')} {next(iter(names))} -- <command>")


def main(words):
    if words != ["list"]:
        print("hub: use key list. To store a key, the user runs store-key in their own Terminal.", file=sys.stderr)
        return 1
    try:
        list_keys()
    except key_items.KeyStoreError as error:
        print(f"hub: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

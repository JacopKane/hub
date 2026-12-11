"""The main chat file part, in Claude Code.

The start text reads the file through the slots (see hub.slots), so this
module only holds the doctor's check. doctor(flags) warns when the part runs
and the file at main_chat_file.path is missing or cannot be read.
"""
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import slots  # noqa: E402

PART = "main_chat_file"
PATH = f"{PART}.path"
MISSING_TEXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "text", "doctor_missing.md")


def doctor(flags):
    """What the step's doctor says: a warning when the file cannot be read. The path shows as the user set it."""
    shown = (flags.value(PATH) or "").strip()
    if slots.read_user_file(os.path.expanduser(shown)) is not None:
        return []
    with open(MISSING_TEXT, encoding="utf-8") as handle:
        return [("warning", handle.read().strip().format(path=shown))]

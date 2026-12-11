"""The main chat file part, in Claude Code.

The start text reads the file through the slots (see hub.slots), so this
module only holds the doctor's check. doctor(flags) warns when the part runs
and the file at main_chat_file.path is missing or cannot be read. The part is
on by default, so nothing at the default path is normal and gets no warning.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import slots  # noqa: E402

PART = "main_chat_file"
PATH = f"{PART}.path"
MISSING_TEXT = os.path.join(HERE, "text", "doctor_missing.md")


def default_path():
    """The path option's default, as part.json ships it."""
    with open(os.path.join(HERE, "part.json"), encoding="utf-8") as handle:
        manifest = json.load(handle)
    return next(child["default"] for child in manifest["children"] if child["id"] == "path")


def doctor(flags):
    """What the step's doctor says: a warning when the file cannot be read. The path shows as the user set it.

    Nothing at all at the default path is quiet. Something there that cannot be read, such as a folder, is not.
    """
    shown = (flags.value(PATH) or "").strip()
    path = os.path.expanduser(shown)
    if slots.read_user_file(path) is not None:
        return []
    if not os.path.lexists(path) and path == os.path.expanduser(default_path()):
        return []
    with open(MISSING_TEXT, encoding="utf-8") as handle:
        return [("warning", handle.read().strip().format(path=shown))]

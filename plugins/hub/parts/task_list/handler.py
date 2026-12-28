"""The task list, in Claude Code.

Each hook event that opens or closes a task changes the files under
<state>/task_list. The logic lives in lib/hub/tasks.py, which needs only the
standard library. The owner's name is the chat's title from the hook input or
from hub's record of the chat. The window is the chat's own process, from
hub's record of the chat's windows, so a chat open in two windows closes only
the tasks of the window that stopped or closed. The chat listing is never read
here.

The first reply end of each day starts the prune of old done tasks as its own
process, so no hook waits for it.
"""
import os
import subprocess
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files, sessions, tasks  # noqa: E402

PART = "task_list"
TASKS_SCRIPT = os.path.join(LIB, "hub", "tasks.py")


def owner_name(hook_input):
    title = hook_input.get("session_title")
    if isinstance(title, str) and title.strip():
        return title
    try:
        record = sessions.record(hook_input.get("session_id"))
    except (OSError, ValueError):
        record = None
    title = record.get("title") if isinstance(record, dict) else None
    return title if isinstance(title, str) else ""


def windows(hook_input):
    """This hook's window of the chat and the chat's other windows that still run, as tasks.on_event takes them."""
    session = hook_input.get("session_id")
    return sessions.own_window_id(session), sessions.other_live_windows(session)


def handle(event, hook_input, flags, answer):
    folder = files.state_path(PART)
    if event == "PreToolUse":  # a dialog another part refuses never opens, so it is no question
        answer.after_all(lambda final: final.refusal is None
                         and tasks.on_event(folder, event, hook_input, owner_name(hook_input),
                                            lambda: windows(hook_input)))
        return
    tasks.on_event(folder, event, hook_input, owner_name(hook_input), lambda: windows(hook_input))
    if event == "Stop" and tasks.claim_prune_day(folder):
        start_prune(folder)


def start_prune(folder):
    """Run the day's prune in a process of its own that outlives the hook."""
    subprocess.Popen([sys.executable, "-I", TASKS_SCRIPT, "--store", folder, "prune"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)

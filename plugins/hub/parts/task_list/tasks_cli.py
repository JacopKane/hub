"""The task list as text, plain text or JSON.

    tasks [--width N] [--plain] [--json] [--brief]
    tasks done
    tasks show <name>
"""
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files, sessions, tasks  # noqa: E402


def chat_ended(session):
    """Whether hub's record names the chat's process and that process is gone. Without such a record hub can not
    tell, so the chat counts as running."""
    record = sessions.record(session) or {}
    return isinstance(record.get("pid"), int) and bool(record.get("start")) and not sessions.is_alive(record)


if __name__ == "__main__":
    sys.exit(tasks.main(sys.argv[1:], files.state_path("task_list"), hook_verb=False, ended=chat_ended))

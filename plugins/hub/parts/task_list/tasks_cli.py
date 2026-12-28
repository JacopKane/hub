"""The task list as text, plain text or JSON.

    tasks [--width N] [--plain] [--json] [--brief]
    tasks done
    tasks show <name>
    tasks prune [--json]
"""
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files, sessions, tasks  # noqa: E402


def chat_ended(session):
    """Whether hub's record names the chat's processes, one per window, and every one is gone. Without such a
    record hub can not tell, so the chat counts as running."""
    listed = [window for window in sessions.windows_of(sessions.record(session))
              if isinstance(window.get("pid"), int) and window.get("start")]
    return bool(listed) and not any(sessions.is_alive(window) for window in listed)


if __name__ == "__main__":
    sys.exit(tasks.main(sys.argv[1:], files.state_path("task_list"), hook_verb=False, ended=chat_ended))

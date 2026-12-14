"""The restart part, in Claude Code.

It keeps hub's session records (sessions.note), which hold each chat's
terminal, arguments and folder. restart.py reads them to find a chat's tmux
pane or iTerm tab and to bring the chat back with its own flags. The time
of a chat's last prompt goes there too, since a "ready --jobs-may-stop"
covers no job that a later prompt started. The
restart itself runs from the hub-restart skill, never from a hook.

With restart.gap_steps on, a prompt in a chat that an armed gap step waits
for gets one line saying so: once per arm, then at most every 30 minutes
(gap_steps.reminders). A step that would be refused, as after a hub update,
gets one line with the reason instead.

doctor(flags) says what a restart would do now and how the newest run went.
A chat that a cut-off run left stopped gets a warning.
"""
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import prompts, sessions  # noqa: E402


def handle(event, hook_input, flags, answer):
    if event in ("SessionStart", "UserPromptSubmit", "SessionEnd"):
        sessions.note(event, hook_input)
    if event == "UserPromptSubmit" and hook_input.get("session_id") and not hook_input.get("agent_id"):
        now = time.time()
        sessions.update(hook_input["session_id"], prompted=now,
                        **({"user_prompted": now} if prompts.from_user(hook_input) else {}))
    if event == "UserPromptSubmit" and flags.runs("restart.gap_steps") and hook_input.get("session_id"):
        for line in gap_reminders(hook_input["session_id"]):
            answer.add_context(line)
    if event in ("SessionStart", "UserPromptSubmit") and flags.runs("restart.release_watch") \
            and not hook_input.get("agent_id"):
        for line in release_lines(flags, hook_input):
            answer.add_context(line)


def release_lines(flags, hook_input):
    """The calling chat's release notice when this hook announced a newer Claude Code. A prompt never fails on it."""
    try:
        return load("release_watch.py", "hub_part_restart_release_watch").check(flags, hook_input)
    except Exception:  # noqa: BLE001  a broken watch must not take every part's prompt output with it
        return []


def gap_reminders(session):
    """The reminder lines for the armed gap steps that wait for this chat and are due one. A prompt never fails on them."""
    try:
        return [gap_line(step_id, why)
                for step_id, why in load("gap_steps.py", "hub_part_restart_gap_steps").reminders(session)]
    except Exception:  # noqa: BLE001  one broken step file must not take every part's prompt output with it
        return []


def gap_line(step_id, why):
    """The line for a step that waits for this chat, or for one that would be refused, with why."""
    with open(os.path.join(HERE, "text", "gap_refused.md" if why else "gap_reminder.md"), encoding="utf-8") as handle:
        return " ".join(handle.read().split()).format(id=step_id, why=why)


def load(file_name, module_name):
    """A file beside this one, loaded by its path."""
    spec = importlib.util.spec_from_file_location(module_name, os.path.join(HERE, file_name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_restart():
    """restart.py, beside this file, by its path."""
    return load("restart.py", "hub_part_restart_tool")


def doctor(flags):
    restart = load_restart()
    values = {flag_id: flags.value(flag_id) for flag_id in
              (restart.PART, *(f"{restart.PART}.{child}" for child in restart.CHILDREN))}
    found = restart.doctor_lines(values)
    if values.get(f"{restart.PART}.release_watch") is not None:
        found += load("release_watch.py", "hub_part_restart_release_watch").doctor_lines()
    return found

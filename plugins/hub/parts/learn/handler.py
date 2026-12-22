"""The learn part: one line at a chat start when a learned rule needs a look.

hub-learn records each rule it writes in the project ledger (`ledger learned`). At a main chat's start this
counts the lessons of that project's ledger that need a look, the way `ledger lessons` prints them, and adds one
line that says to run it. The ledger is found from the transcript path Claude Code gives, since the transcript
file may not exist yet. When the coordinator runs in the same folder, only the coordinator gets the line.
"""
import importlib.util
import os
import shlex

from hub import files, mail, sessions

PART = "learn"
LESSONS = f"{PART}.lessons"
LEDGER_NAME_FLAG = "context_budget.store_size.ledger"
LEDGER_CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "coordinator", "ledger_cli.py")


def ledger_step():
    spec = importlib.util.spec_from_file_location("hub_ledger_cli", LEDGER_CLI)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ledger_path(hook_input, flags):
    transcript = hook_input.get("transcript_path")
    if not isinstance(transcript, str) or not os.path.isabs(transcript):
        return None
    name = os.path.basename(str(flags.value(LEDGER_NAME_FLAG) or "ledger.md"))
    return os.path.join(os.path.realpath(os.path.dirname(transcript)), name)


def same_folder(one, other):
    return isinstance(one, str) and isinstance(other, str) and os.path.realpath(one) == os.path.realpath(other)


def coordinator_elsewhere(hook_input, flags):
    """Whether another live chat in this chat's folder is the coordinator, so the line is its to see."""
    name = mail.coordinator_name(flags)
    if not flags.runs("coordinator") or sessions.same_name(sessions.name_of(hook_input), name):
        return False
    cwd = hook_input.get("cwd") or os.getcwd()
    rows = [row for row in sessions.listing() or [] if isinstance(row, dict) and same_folder(row.get("cwd"), cwd)]
    return bool(sessions.live_chats(name, rows, exclude=hook_input.get("session_id")))


def handle(event, hook_input, flags, answer):
    if event != "SessionStart" or hook_input.get("agent_id") or not flags.runs(LESSONS):
        return
    path = ledger_path(hook_input, flags)
    if not path or not os.path.isfile(path):
        return
    count = len(ledger_step().lesson_blocks(path) or [])
    if not count or coordinator_elsewhere(hook_input, flags):
        return
    line = flags.text(LESSONS)
    if line:
        answer.add_context(line.replace("{count}", f"{count} lesson" + ("" if count == 1 else "s"))
                           .replace("{path}", shlex.quote(path)))

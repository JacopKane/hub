"""The learn part: what a chat start shows from the project ledger.

hub-learn records each rule it writes in the project ledger (`ledger learned`). At a main chat's start this
counts the lessons of that project's ledger that need a look, the way `ledger lessons` prints them, and adds one
line that says to run it. With learn.picture it also shows the "What the user wants" list, each line inside
quotes under one line that says how to use them. Both come again after a compaction, which starts the chat
again. The ledger is found from the transcript path Claude Code gives, since the transcript file may not exist
yet. When the coordinator runs in the same folder, only the coordinator gets them. Agents get neither. A ledger
that can not be read fails this part alone, so the start shows nothing of it and hub's log names the part.
"""
import importlib.util
import os
import shlex

from hub import files, lessons, mail, sessions

PART = "learn"
LESSONS = f"{PART}.lessons"
PICTURE = f"{PART}.picture"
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


def lessons_line(path, flags):
    """The line that says how many lessons need a look, or "" when none does."""
    if not flags.runs(LESSONS):
        return ""
    count = len(ledger_step().lesson_blocks(path) or [])
    line = flags.text(LESSONS)
    return line.replace("{count}", f"{count} lesson" + ("" if count == 1 else "s")).replace(
        "{path}", shlex.quote(path)) if count and line else ""


def picture_block(path, flags):
    """The start line with the "What the user wants" list under it, or "" when the list is empty."""
    if not flags.runs(PICTURE):
        return ""
    shown, line = lessons.picture_lines(files.read_text(path) or ""), flags.text(PICTURE)
    return "\n".join([line, *shown]) if shown and line else ""


def handle(event, hook_input, flags, answer):
    if event != "SessionStart" or hook_input.get("agent_id") or not (flags.runs(LESSONS) or flags.runs(PICTURE)):
        return
    path = ledger_path(hook_input, flags)
    if not path or not os.path.isfile(path):
        return
    blocks = [block for block in (lessons_line(path, flags), picture_block(path, flags)) if block]
    if blocks and not coordinator_elsewhere(hook_input, flags):
        for block in blocks:
            answer.add_context(block)

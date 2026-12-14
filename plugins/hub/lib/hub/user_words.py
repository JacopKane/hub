"""Whether a chat speaks for the user, and what the user wrote there.

The state files guard and the key store act on the user's own words. Those are
a prompt typed in the chat, or an answer picked in its question dialog, read
from the last part of its transcript. Words that only an assistant wrote, or
that came in a message from another chat, do not count. Like every hub check,
this is a hint, not a boundary.
"""
import importlib.util
import os

from . import closed_chats, files, prompts, scheduled_prompts

TRANSCRIPT_TAIL = 8 * 1024 * 1024  # the user's words are looked for this far back in the transcript
DIALOG = "AskUserQuestion"
QUEUED = "queued_command"  # Claude Code's record of a message that came while the chat worked
LOADED = {}


def loaded(name, path):
    """A module loaded by path once per call, so the logic of another part or command keeps one copy."""
    if name not in LOADED:
        spec = importlib.util.spec_from_file_location(f"hub_part_loaded_{name}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        LOADED[name] = module
    return LOADED[name]


def part_module(name):
    return loaded(name, os.path.join(files.PARTS_DIR, name, "handler.py"))


def coordinator():
    return part_module("coordinator")


def speaks_for_user(hook_input, flags):
    """Whether this is the coordinator chat, or an interactive main chat while no coordinator chat runs.

    An agent never is. Nobody types in a background chat or a claude -p run, so neither counts. The chat
    listing must show the chat as interactive. A chat it leaves out, or a listing that fails, does not count."""
    if hook_input.get("agent_id"):
        return False
    has_coordinator = flags.runs("coordinator")
    if has_coordinator and coordinator().is_coordinator(hook_input, flags):
        return True
    from hub import sessions  # only a change to the guard needs it, not every call this hook checks
    rows = [row for row in sessions.listing(max_age=0) or [] if isinstance(row, dict)]
    if has_coordinator and any(sessions.same_name(row.get("name"), coordinator().coordinator_name(flags))
                               and sessions.live_chat(row) for row in rows):
        return False  # a coordinator in the background counts too, which mail's own check leaves out
    session = hook_input.get("session_id")
    if sessions.is_print_run((sessions.record(session) or {}).get("args")):
        return False
    return any(row.get("sessionId") == session and row.get("kind") == "interactive" for row in rows)


def user_texts(transcript):
    """The user's own text in the transcript's last part: typed prompts and the answers picked in a dialog.

    A prompt typed while the chat works counts too. It has a record of its own kind, which names its origin.
    A record Claude Code marks as meta or as a compaction summary, a prompt with a chat's or hub's mark,
    and a dialog's questions, which the assistant wrote, are left out. A dialog the user closed, or that closed while
    the user was away, is an empty text, so an older message does not become the newest again. So are a command, its
    output, an interrupt and a prompt from the chat's own schedule."""
    asked, texts = set(), []
    scheduled = scheduled_prompts.noted_for(os.path.splitext(os.path.basename(transcript))[0])

    def add(text):
        words = prompts.words_in_record(text)
        if words is not None:
            was_sent = any(scheduled_prompts.is_any(scheduled, sent) for sent in (text, prompts.command_line(text)))
            texts.append("" if was_sent else words)

    for record in closed_chats.tail_records(transcript, [b'"user"', DIALOG.encode(), QUEUED.encode()], TRANSCRIPT_TAIL):
        content = (record.get("message") or {}).get("content")
        if record.get("type") == "assistant" and isinstance(content, list):
            asked.update(item.get("id") for item in content
                         if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") == DIALOG)
            continue
        queued = record.get("attachment")
        if isinstance(queued, dict) and queued.get("type") == QUEUED and not record.get("isSidechain") \
                and (queued.get("origin") or {}).get("kind") == "human":
            content = queued.get("prompt")
        elif record.get("type") != "user" or record.get("isMeta") or record.get("isCompactSummary") \
                or record.get("isSidechain"):
            continue
        if isinstance(content, str):
            add(content)
            continue
        if not isinstance(content, list):
            continue
        results = [item for item in content if isinstance(item, dict) and item.get("type") == "tool_result"]
        if results:
            if any(item.get("tool_use_id") in asked for item in results):
                picked = record.get("toolUseResult")
                answers = picked.get("answers") if isinstance(picked, dict) and not picked.get("afkTimeoutMs") else None
                given = answers.values() if isinstance(answers, dict) else []
                texts.extend([answer for answer in given if isinstance(answer, str)] or [""])
            continue
        typed = "".join(item.get("text", "") for item in content if isinstance(item, dict)
                        and item.get("type") == "text" and isinstance(item.get("text"), str))
        if typed:
            add(typed)
    return texts

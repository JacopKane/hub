"""Whether a chat speaks for the user, and what the user wrote there.

The state files guard, the key store and the computer part act on the user's own words. Those are
a prompt typed in the chat, or an answer picked in its question dialog, read
from the last part of its transcript. Words that only an assistant wrote, or
that came in a message from another chat, do not count. Like every hub check,
this is a hint, not a boundary.
"""
import importlib.util
import os
import re
import time

from . import closed_chats, files, prompts, scheduled_prompts

# Two letters stand before the stop, so "1." and "e.g." end no sentence. A line break alone ends none either.
SENTENCE_END = re.compile(r"(?<=[^\W\d_]{2}[.!?])\s+")
# The first sign of quoted or pasted text: code, quotes, > or an indented line. Nothing after it counts.
QUOTED = re.compile(r"[`\"\u201c-\u201f\u00ab\u00bb<>]|~~~|(?<!\w)['\u2018\u2019]|['\u2019](?!\w)|^(?: {4}|\t)",
                    re.MULTILINE)
# A message with one of these may take the request back, as in "Remove the weather key. No, keep it."
TAKES_BACK = re.compile(r"\b(?:no|nope|nah|not|never|leave|don.?t|wait|stop|keep|cancel|undo|instead)\b", re.IGNORECASE)
PASS_SECONDS = 600  # a command can wait this long for the user's yes in a permission prompt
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
    listing must show the chat as interactive, or the chat must be private while the listing works. Any other chat
    the listing leaves out, and every chat while the listing fails, does not count."""
    if hook_input.get("agent_id"):
        return False
    has_coordinator = flags.runs("coordinator")
    if has_coordinator and coordinator().is_coordinator(hook_input, flags):
        return True
    from hub import private_chats, sessions  # only a change to the guard needs them, not every call this hook checks
    listed = sessions.listing(max_age=0)
    rows = [row for row in listed or [] if isinstance(row, dict)]
    if has_coordinator and any(sessions.same_name(row.get("name"), coordinator().coordinator_name(flags))
                               and sessions.live_chat(row) for row in rows):
        return False  # a coordinator in the background counts too, which mail's own check leaves out
    session = hook_input.get("session_id")
    if sessions.is_print_run((sessions.record(session) or {}).get("args")):
        return False
    # The listing leaves a private chat out. The launcher never starts a claude -p run, so it counts as interactive.
    if listed is not None and private_chats.is_private(session):
        return True
    return any(row.get("sessionId") == session and row.get("kind") == "interactive" for row in rows)


def user_messages(transcript):
    """The user's own messages in the transcript's last part, oldest first, each a list of its texts.

    A typed prompt is one text. A dialog may ask several questions at once, and Claude Code writes the answers the
    user picked to all of them in one tool result, so a dialog is one message with a text for each answer.

    A prompt typed while the chat works counts too. It has a record of its own kind, which names its origin.
    A record Claude Code marks as meta or as a compaction summary, a prompt with a chat's or hub's mark,
    and a dialog's questions, which the assistant wrote, are left out. A dialog the user closed, or that closed while
    the user was away, is an empty text, so an older message does not become the newest again. So are a command, its
    output, an interrupt and a prompt from the chat's own schedule."""
    asked, messages = {}, []
    scheduled = scheduled_prompts.noted_for(os.path.splitext(os.path.basename(transcript))[0])
    for record in closed_chats.tail_records(transcript, [b'"user"', DIALOG.encode(), QUEUED.encode()], TRANSCRIPT_TAIL):
        asked.update(dialogs_in(record))
        message = own_message(record, asked, scheduled)
        if message is not None:
            messages.append(message["texts"])
    return messages


def dialogs_in(record):
    """{tool id: its questions} for each question dialog an assistant's record opens, or {} for any other record."""
    content = (record.get("message") or {}).get("content")
    if record.get("type") != "assistant" or not isinstance(content, list):
        return {}
    return {item.get("id"): ((item.get("input") or {}).get("questions") or []) for item in content
            if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") == DIALOG}


def answered(picked, questions):
    """The question, what the picked option meant and the note, each joined over the dialog's questions."""
    answers = picked.get("answers") if isinstance(picked.get("answers"), dict) else {}
    notes = picked.get("annotations") if isinstance(picked.get("annotations"), dict) else {}
    shown = [question for question in questions if isinstance(question, dict) and question.get("question") in answers]

    def meaning(question):
        options = [option for option in question.get("options") or [] if isinstance(option, dict)]
        return next((option.get("description") or "" for option in options
                     if option.get("label") == answers[question["question"]]), "")
    return {"question": "\n".join(question["question"] for question in shown),
            "option": "\n".join(filter(None, map(meaning, shown))),
            "note": "\n".join(note.get("notes") for note in notes.values()
                               if isinstance(note, dict) and isinstance(note.get("notes"), str))}


def own_message(record, asked, scheduled=()):
    """The user's own message in one transcript record, or None. It is {texts, id, time, question, option, note}.

    asked holds {tool id: questions} for the dialogs opened so far (dialogs_in), and scheduled the chat's scheduled
    prompts, whose text is empty. The rules are those of user_messages."""
    content = (record.get("message") or {}).get("content")
    if record.get("type") == "assistant":
        return None
    queued = record.get("attachment")
    if isinstance(queued, dict) and queued.get("type") == QUEUED and not record.get("isSidechain") \
            and (queued.get("origin") or {}).get("kind") == "human":
        content = queued.get("prompt")
    elif record.get("type") != "user" or record.get("isMeta") or record.get("isCompactSummary") \
            or record.get("isSidechain"):
        return None
    found = {"id": record.get("uuid"), "time": record.get("timestamp"), "question": "", "option": "", "note": ""}
    if isinstance(content, list) and any(isinstance(item, dict) and item.get("type") == "tool_result"
                                         for item in content):
        results = [item for item in content if isinstance(item, dict) and item.get("type") == "tool_result"]
        if not any(item.get("tool_use_id") in asked for item in results):
            return None
        picked = record.get("toolUseResult")
        answers = picked.get("answers") if isinstance(picked, dict) and not picked.get("afkTimeoutMs") else None
        given = [answer for answer in (answers.values() if isinstance(answers, dict) else []) if isinstance(answer, str)]
        questions = [question for item in results for question in asked.get(item.get("tool_use_id")) or []]
        return dict(found, texts=given or [""], **(answered(picked, questions) if given else {}))
    if isinstance(content, list):
        content = "".join(item.get("text", "") for item in content if isinstance(item, dict)
                          and item.get("type") == "text" and isinstance(item.get("text"), str)) or None
    if not isinstance(content, str):
        return None
    words = prompts.words_in_record(content)
    if words is None:
        return None
    was_sent = any(scheduled_prompts.is_any(scheduled, sent) for sent in (content, prompts.command_line(content)))
    return dict(found, texts=["" if was_sent else words])


def user_texts(transcript):
    """The user's own texts in the transcript's last part: typed prompts and each answer picked in a dialog."""
    return [text for message in user_messages(transcript) for text in message]


def newest_texts(transcript):
    """The texts of the user's newest message: the one typed prompt, or every answer picked in the newest dialog."""
    messages = user_messages(transcript)
    return messages[-1] if messages else []


def newest_with(transcript, words):
    """The text of the user's newest message that holds the words, or an empty text when none does, or when another
    answer of the same dialog may take the request back.

    Each answer of a dialog is a text of its own, so words split over two answers are in none."""
    wanted = " ".join(words.split())
    texts = newest_texts(transcript)
    holding = next((place for place, text in enumerate(texts) if wanted and wanted in " ".join(text.split())), None)
    others = [text for place, text in enumerate(texts) if place != holding]
    return "" if holding is None or any_takes_back(others) else texts[holding]


def may_take_back(message):
    """Whether the user's message may take its request back, as in "Remove the weather key. No, keep it."."""
    return bool(TAKES_BACK.search(prompts.typed_part(message)))


def any_takes_back(texts):
    """Whether any text of one message may take a request back. The answers of a dialog are one message, so "No,
    wait until the deploy", picked for one question, takes back a request picked for another."""
    return any(may_take_back(text) for text in texts)


def requests(message, request):
    """The matches of request, each a whole sentence of the user's message that asks nothing else.

    A message that may take its request back gives none. Nothing after quoted or pasted text, or after the start
    of another chat's message, counts."""
    message = prompts.typed_part(message)
    if may_take_back(message):
        return []
    message = message.split(prompts.MESSAGE_LEAD, 1)[0]  # here also in the middle of a line, since the change is made at once
    quoted = QUOTED.search(message)
    sentences = SENTENCE_END.split(message[:quoted.end()] if quoted else message)
    found = (request.fullmatch(" ".join(sentence.replace(",", " ").split())) for sentence in sentences)
    return [match for match in found if match]


def pass_path(folder, session):
    from hub import sessions  # only a command that acts on the user's words needs it
    session = sessions.SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(folder, session + ".json")) if session else None


def leave_pass(folder, session, transcript):
    """The pass with which the chat that speaks for the user may run one command that needs the user's words.

    The hook leaves it just before the command starts, and the command takes it. It holds the path of the chat's
    transcript and the time, and no words of the user."""
    path = pass_path(folder, session)
    if path:
        files.write_json(path, {"transcript": transcript, "time": time.time()})


def take_pass(folder, session):
    """The transcript's path from the chat's pass, which is then gone, or None."""
    path = pass_path(folder, session)
    if not path:
        return None
    try:
        found = files.read_json(path)
        os.unlink(path)  # of two commands at once, only the one that deletes it has the pass
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or not isinstance(found.get("transcript"), str):
        return None
    fresh = 0 <= time.time() - found.get("time", 0) <= PASS_SECONDS
    return found["transcript"] if fresh else None

"""Whether a prompt came from the user's keyboard, or from a chat, a notice or hub itself.

Claude Code hands a chat's message, an idle or delivery notice, a task notice and a
system reminder to a chat as a prompt, and restart types its own resume line.
Each of those starts with its own mark. The mark counts only at the start of
the prompt, after leading spaces, so a typed line stays typed when a chat's
message follows it. A prompt that starts with a mark counts as not typed,
whatever comes later. A prompt with no text counts as typed, as before.

Any other prompt Claude Code sends on a schedule has no mark. The dispatcher
finds it (scheduled_prompts.py) and sets SCHEDULED in the hook input, so a part
asks from_user, which looks at both.
"""

import re

# A block the user pasted, which Claude Code wraps in these tags. A block cut off before its end tag runs to the end.
PASTE = re.compile(r"<pasted_content\b[^>]*>.*?(?:</pasted_content\b[^>]*>|\Z)", re.S)

SCHEDULED = "hub_scheduled"  # true in the hook input of a prompt that came from the chat's own schedule

NOT_TYPED = (
    "<task-notification",  # with no ">", so a tag with attributes counts too
    "<agent-message",
    "<teammate-message",
    "<cross-session-message",
    "[Cross-session idle notice]",
    "[Cross-session delivery notice]",
    "<system-reminder>",
    "Another Claude session",  # at the start of a prompt. See CUTS for the rest of it
    "From hub-restart, not typed by the user",  # the start of restart's text/resume.md
)

# Where a typed message ends. Claude Code puts a whole sentence on a line of its own before a chat's message. So the
# words "Another Claude session" cut at the start of a line. In the middle of one, where the user may type them too,
# only the sentence cuts. It ends with a colon or at the end of its line, so "sent this" with more words and no colon
# after it is the user's.
MESSAGE_LEAD = "Another Claude session"
CUTS = re.compile("|".join([re.escape(mark) for mark in NOT_TYPED if mark != MESSAGE_LEAD]
                           + [r"^[^\S\n]*" + MESSAGE_LEAD,
                              MESSAGE_LEAD + r"\s+sent\s+(?:a\s+message\b|this\b(?:[^\n]*:|(?:\s+message)?[^\w\n]*$))"]),
                  re.MULTILINE)

# The start of a round of a /loop with no prompt, which Claude Code lists by a short name such as <<autonomous-loop>>.
# Not in NOT_TYPED, because key removal cuts a typed message at those marks wherever they stand.
LOOP_ROUNDS = ("# Autonomous loop check", "# Autonomous loop tick", "# /loop tick ")

# The start of a scheduled job, or of the periodic check's prompt, that hub's mod submits in the coordinator's own
# chat, and of a round of stalled rows it submits in the chat that owns them, alone and behind the words Claude Code
# puts before a plugin's prompt, and of a drive wait's message. Not in NOT_TYPED either, for the same reason as
# LOOP_ROUNDS.
OWN_JOBS = ("This is scheduled job ", "The hub plugin sent a message",
            "From hub's periodic check, not typed by the user",
            "From hub's check of stalled work, not typed by the user",  # the start of due_stalled.md
            "From hub's drive wait, not typed by the user",  # the start of drive_wait's drive_back.md
            "From hub's check of new versions, not typed by the user")  # the start of restart_due.md

# The start of what Claude Code writes in a transcript for a ! command, for a command of its own such as /model, for
# the output of both, and for a turn the user stopped. Each has the same record as a typed prompt. A skill the user
# starts with words behind it begins with <command-message> and is not here, since those words are the user's.
# Not in NOT_TYPED either, for the same reason as LOOP_ROUNDS.
COMMANDS_AND_INTERRUPTS = ("<bash-input>", "<bash-stdout>", "<bash-stderr>", "<local-command-", "<command-name>",
                           "[Request interrupted")
SKILL_START = "<command-message>"
COMMAND_NAME = re.compile(r"<command-name>/?([^<]*)</command-name>")
COMMAND_WORDS = re.compile(r"<command-args>(.*)</command-args>", re.DOTALL)


def typed(prompt):
    return not (isinstance(prompt, str) and prompt.lstrip().startswith(
        NOT_TYPED + LOOP_ROUNDS + OWN_JOBS + COMMANDS_AND_INTERRUPTS))


def typed_part(prompt):
    """The text before the first mark of CUTS, so a message of another chat that stands behind the user's words
    is never read as theirs."""
    return CUTS.split(prompt, maxsplit=1)[0]


def words_in_record(text):
    """The user's words in the text of a user's record in a transcript, or None when it came from a chat or a notice.

    A command, its output and an interrupt are an empty text. The user did something there, so an older message is not
    their newest one any more, but none of it is an order to hub."""
    if text.lstrip().startswith(COMMANDS_AND_INTERRUPTS):
        return ""
    return typed_part(text) if typed(text) else None


def command_line(text):
    """The line that started a skill, such as "/review the docs", from its record in a transcript, or "" for any other
    text. A schedule lists the line, and the record holds it in tags."""
    name = COMMAND_NAME.search(text) if text.lstrip().startswith(SKILL_START) else None
    words = COMMAND_WORDS.search(text)
    return f"/{name[1].strip()} {words[1] if words else ''}".strip() if name else ""


def from_user(hook_input):
    """Whether the user typed the prompt of this UserPromptSubmit input."""
    return not hook_input.get(SCHEDULED) and typed(hook_input.get("prompt"))

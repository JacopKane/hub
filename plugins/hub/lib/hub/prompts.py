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

SCHEDULED = "hub_scheduled"  # true in the hook input of a prompt that came from the chat's own schedule

NOT_TYPED = (
    "<task-notification",  # with no ">", so a tag with attributes counts too
    "<agent-message",
    "<cross-session-message",
    "[Cross-session idle notice]",
    "[Cross-session delivery notice]",
    "<system-reminder>",
    "Another Claude session",  # at the start of a prompt. See CUTS for the rest of it
    "From hub-restart, not typed by the user",  # the start of restart's text/resume.md
)

# Where a typed message ends. Claude Code puts a whole sentence on a line of its own before a chat's message. So the
# words "Another Claude session" cut at the start of a line. In the middle of one, where the user may type them too,
# only the sentence cuts.
MESSAGE_LEAD = "Another Claude session"
CUTS = re.compile("|".join([re.escape(mark) for mark in NOT_TYPED if mark != MESSAGE_LEAD]
                           + [r"^[^\S\n]*" + MESSAGE_LEAD, MESSAGE_LEAD + r"\s+sent\s+(?:a\s+message|this)\b"]),
                  re.MULTILINE)

# The start of a round of a /loop with no prompt, which Claude Code lists by a short name such as <<autonomous-loop>>.
# Not in NOT_TYPED, because key removal cuts a typed message at those marks wherever they stand.
LOOP_ROUNDS = ("# Autonomous loop check", "# Autonomous loop tick", "# /loop tick ")


def typed(prompt):
    return not (isinstance(prompt, str) and prompt.lstrip().startswith(NOT_TYPED + LOOP_ROUNDS))


def typed_part(prompt):
    """The text before the first mark of CUTS, so a message of another chat that stands behind the user's words
    is never read as theirs."""
    return CUTS.split(prompt, maxsplit=1)[0]


def from_user(hook_input):
    """Whether the user typed the prompt of this UserPromptSubmit input."""
    return not hook_input.get(SCHEDULED) and typed(hook_input.get("prompt"))

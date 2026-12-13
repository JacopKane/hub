"""Whether a prompt came from the user's keyboard, or from a chat, a notice or hub itself.

Claude Code hands a chat's message, an idle or delivery notice, a task notice and a
system reminder to a chat as a prompt, and restart types its own resume line.
Each of those starts with its own mark. The mark counts only at the start of
the prompt, after leading spaces, so a typed line stays typed when a chat's
message follows it. A prompt that starts with a mark counts as not typed,
whatever comes later. A prompt with no text counts as typed, as before.
"""

NOT_TYPED = (
    "<task-notification",  # with no ">", so a tag with attributes counts too
    "<agent-message",
    "<cross-session-message",
    "[Cross-session idle notice]",
    "[Cross-session delivery notice]",
    "<system-reminder>",
    "Another Claude session",
    "From hub-restart, not typed by the user",  # the start of restart's text/resume.md
)


def typed(prompt):
    return not (isinstance(prompt, str) and prompt.lstrip().startswith(NOT_TYPED))

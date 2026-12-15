"""What auto mode's refusals of a tool call mean, shared by the parts that read them.

A PermissionDenied hook carries the reason auto mode gave. Some reasons say it
had no verdict at all, and Claude Code tells the chat to send the call again.
Such a refusal is no answer about the call.
"""

# The reasons of a denial without a verdict, as Claude Code's hook documentation gives them.
NO_VERDICT = ("Classifier unavailable", "Auto mode could not evaluate this action")


def no_verdict(reason):
    """Whether auto mode refused the call only because it had no answer about it."""
    return str(reason).strip().startswith(NO_VERDICT)

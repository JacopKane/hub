"""The pass with which a chat that speaks for the user may run key remove once.

The hook leaves it just before the command starts, and the command takes it.
user_words keeps the pass for every command that needs the user's words.
"""
FOLDER = "key-remove"


def leave(session, transcript):
    from hub import user_words  # only a call that could remove a key needs it
    user_words.leave_pass(FOLDER, session, transcript)


def take(session):
    """The transcript's path from the chat's pass, which is then gone, or None."""
    from hub import user_words
    return user_words.take_pass(FOLDER, session)

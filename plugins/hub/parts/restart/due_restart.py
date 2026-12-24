"""The restart kind of due work: a hub update that a topic chat has not loaded yet.

A chat that hub can not reload gets restart_by_hand.md in its next turn, filled with one reason and one fix below.
"""

RESTART_BY_HAND = "restart this chat by hand"
RELOAD_BY_HAND = "type /reload-plugins in this chat"

# (why, fix) for each case. DID_NOT_TAKE names the version a hook still ran, as {old}, and is filled here, since
# due_work.text_at formats the line's text only once.
BACKGROUND = ("it runs in the background, where hub can not type", RESTART_BY_HAND)
DID_NOT_TAKE = ("a hook after the reload still ran {old}", RESTART_BY_HAND)
PLAIN_TERMINAL = ("its terminal is not an iTerm tab or tmux pane", RELOAD_BY_HAND)
SHARED_NAME = ("another chat has the same name", RELOAD_BY_HAND)
COMMA = ("its name holds a comma", RELOAD_BY_HAND)
NO_RECORD = ("hub has no record of its terminal", RELOAD_BY_HAND)
FAILED = ("no Reloaded line came after /reload-plugins", RELOAD_BY_HAND)
REFUSED = ("auto mode refused its restart", RELOAD_BY_HAND)
CASES = (BACKGROUND, DID_NOT_TAKE, PLAIN_TERMINAL, SHARED_NAME, COMMA, NO_RECORD, FAILED, REFUSED)

"""Tier rule, in Claude Code.

The rest of the part is start text. mute_media is a note instead, added to a
call that opens or loads a page in the user's browser, so it costs no start
text. It reaches agents too, since an agent's call comes through the same hook.
"""

PART = "tier_rule"
BATCH = "mcp__claude-in-chrome__browser_batch"
OPENS_A_PAGE = {"mcp__claude-in-chrome__navigate", "mcp__claude-in-chrome__tabs_create_mcp", BATCH}


def opens_a_page(hook_input):
    """A batch opens a page only when one of its steps is navigate."""
    tool = hook_input.get("tool_name")
    if tool != BATCH:
        return tool in OPENS_A_PAGE
    actions = (hook_input.get("tool_input") or {}).get("actions") or []
    return any(isinstance(action, dict) and action.get("name") == "navigate" for action in actions)


def handle(event, hook_input, flags, answer):
    if event == "PreToolUse" and opens_a_page(hook_input) and flags.runs(f"{PART}.mute_media"):
        answer.add_context(flags.text(f"{PART}.mute_media"))

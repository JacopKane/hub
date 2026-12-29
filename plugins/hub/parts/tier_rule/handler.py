"""Tier rule, in Claude Code.

The rest of the part is start text. mute_media is a note instead, added to a
call that opens or loads a page in the user's browser or starts an app through
hub's computer tools, so it costs no start text. It reaches agents too, since an
agent's call comes through the same hook.
"""

PART = "tier_rule"
BATCH = "mcp__claude-in-chrome__browser_batch"
MAY_PLAY_SOUND = {"mcp__claude-in-chrome__navigate", "mcp__claude-in-chrome__tabs_create_mcp", BATCH,
                  "mcp__plugin_hub_computer__launch_app"}


def may_play_sound(hook_input):
    """A page call or an app start may play sound. A batch counts only when one of its steps is navigate."""
    tool = hook_input.get("tool_name")
    if tool != BATCH:
        return tool in MAY_PLAY_SOUND
    actions = (hook_input.get("tool_input") or {}).get("actions") or []
    return any(isinstance(action, dict) and action.get("name") == "navigate" for action in actions)


def handle(event, hook_input, flags, answer):
    if event == "PreToolUse" and may_play_sound(hook_input) and flags.runs(f"{PART}.mute_media"):
        answer.add_context(flags.text(f"{PART}.mute_media"))

"""Which flags setup and the tuner leave alone.

A flag is protected when it is a privacy flag, the mode of a gates part, a
guard node, or any node under a guard node (adding to a guard's allowed list
loosens the guard). Setup and the tuner never weaken one. The user and a
command the model runs change it like any other flag.
"""
from . import resolve

GUARD_NAME = "guard"
GUARD_SUFFIX = "_guard"


def under_guard(node):
    """Whether the node or one of its ancestors is a guard."""
    while node is not None:
        if node.name == GUARD_NAME or node.name.endswith(GUARD_SUFFIX):
            return True
        node = node.parent
    return False


def is_protected(node):
    return (node.privacy != "none" or (node.parent is None and node.family == resolve.GATES_FAMILY)
            or under_guard(node))


def lowers(node, new, old):
    """Whether new is weaker than old for a protected flag.

    A guarded list is weaker when it loses an item. Any other list, such as a
    guard's allowed list, is weaker with any change, and so is a text, a
    number or a choice. A switch or a mode compares by strictness, and a value
    that does not compare counts as weaker.
    """
    if new == old:
        return False
    if node.privacy == "loosens" and node.type != "list":
        return resolve.lowers(node, new, old)
    if node.type == "list":
        if node.privacy == "guard":
            kept = new if isinstance(new, list) else []
            return any(item not in kept for item in (old if isinstance(old, list) else []))
        return True
    if node.type in ("switch", "mode"):
        new_strength, old_strength = resolve.strength(node, new), resolve.strength(node, old)
        return new_strength is None or old_strength is None or new_strength < old_strength
    return True

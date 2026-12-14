"""The situation profile, ~/.config/claude-hub/profile.json.

    {"version": 1, "this_machine": "laptop",
     "machines": {"laptop": {"host", "os", "use", "sign_in", "tools", "terminal", "synced_folders"}},
     "repos": {"~/code/app": {"remote", "ci", "compose"}},
     "user_background": "nurse, 12 years",
     "mcp_servers": [...], "own_rules": [...], "own_agents": [...], "pins": ["machines.laptop.use"]}

A fact the user typed is pinned, and a scan or the tuner never changes it.
Conditions in part.json read the profile through view(), which also puts
this machine's facts at the top, such as profile.tools.claude_code, and counts
the machines.

user_background is the one fact about the person, their field and experience,
so questions fit them. Setup takes it from the user's own rules, or asks. It
reaches each chat's start text (see slots.py), and no log holds it.

A file that does not parse, or holds JSON that is no object, reads as an empty
profile, so it stops no hook. The doctor names it, and hub never writes over
it, so the user can fix it.
"""
import copy

from . import files

VERSION = 1
MACHINE_FACTS = ("host", "os", "tools", "terminal", "sign_in", "synced_folders")
LIST_FACTS = ("mcp_servers", "own_rules", "own_agents")
USER_BACKGROUND = "user_background"
MAX_BACKGROUND = 120


class ProfileError(ValueError):
    pass


def read():
    try:
        return files.read_object(files.profile_path())
    except (OSError, ValueError):
        return {}


def problem():
    """One line that says why hub can not use the profile file and what to do, or "" when it can."""
    path = files.profile_path()
    try:
        files.read_object(path)
    except (OSError, ValueError) as error:
        return (f"hub could not read {path} ({error}), so it uses no facts from it and does not change it. "
                "Fix the file, or delete it and say \"set hub up again\".")
    return ""


def write(data):
    unread = problem()
    if unread:
        raise ProfileError(unread)
    files.write_json(files.profile_path(), dict(data, version=VERSION))


def get(data, path):
    node = data
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def put(data, path, value):
    keys = path.split(".")
    node = data
    for key in keys[:-1]:
        node = node.setdefault(key, {})
        if not isinstance(node, dict):
            raise ProfileError(f"{path} goes through a value that is not a group")
    if value is None:
        node.pop(keys[-1], None)
    else:
        node[keys[-1]] = value


def pinned(data, path):
    return any(path == pin or path.startswith(pin + ".") for pin in data.get("pins", []))


def merge(data, path, value):
    """Set a fact unless the user pinned it or a fact above it. Returns True when it changed."""
    if pinned(data, path) or get(data, path) == value:
        return False
    put(data, path, value)
    return True


def from_scan(found, data=None, name=None):
    """The profile with the scan's facts merged in. Pinned facts stay."""
    data = copy.deepcopy(data if data is not None else read())
    machine = name or data.get("this_machine") or found["host"]
    if not pinned(data, "this_machine"):
        data["this_machine"] = machine
    for fact in MACHINE_FACTS:
        merge(data, f"machines.{machine}.{fact}", found.get(fact))
    for fact in LIST_FACTS:
        merge(data, fact, found.get(fact, []))
    repo = found.get("repo")
    if repo:
        facts = {key: value for key, value in repo.items() if key != "path"}
        for key, value in facts.items():
            data.setdefault("repos", {}).setdefault(repo["path"], {})
            if not pinned(data, f"repos.{repo['path']}"):
                data["repos"][repo["path"]][key] = value
    return data


def set_fact(path, value, by="user"):
    """Write one fact. A fact the user sets is pinned. Returns (old, new)."""
    data = read()
    if by != "user" and pinned(data, path):
        raise ProfileError(f"the user set {path}, so only the user changes it")
    old = get(data, path)
    put(data, path, value)
    if by == "user":
        pin(data, path)
    write(data)
    return old, value


def pin(data, path):
    if path not in data.setdefault("pins", []):
        data["pins"].append(path)


def one_line_background(value):
    """The background as one short printable line with no double quote, or "" when there is none to show.

    The start text quotes it, so it must not be able to end the quote or start a line of its own.
    """
    if not isinstance(value, str):
        return ""
    line = " ".join(value.replace('"', "'").split())
    return "".join(character for character in line if character.isprintable())[:MAX_BACKGROUND].strip()


def machine(data):
    return (data.get("machines") or {}).get(data.get("this_machine") or "", {})


def view(data):
    """The profile as conditions read it: this machine's facts on top, and the machine count."""
    shown = dict(data)
    for key, value in machine(data).items():
        shown.setdefault(key, value)
    shown.setdefault("machine_count", len(data.get("machines") or {}))
    return shown

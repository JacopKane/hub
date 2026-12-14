"""Claude Code settings keys that hub writes, and the record to put them back.

    want(key, value, part, lines)   write one key by its dot path, such as env.HUB_NAME
    release(key, lines)             put back the user's earlier value
    pin_changed(lines, retake)      at apply: a key the user changed since turns its part off
    stand_down(key, value, part, lines, env_names)   at apply: a default-on part whose key the user
                             already set to another value, or whose opt-out variable is set, goes off
    restore_all(lines)       at uninstall: put back every earlier value

The key goes into the user's ~/.claude/settings.json. A write keeps the
file's key order and indent, and goes to a link's target, so the link stays.
Each key hub wrote is in ~/.local/state/claude-hub/keys.json with the value hub
wrote and the value the file held before. A damaged keys.json counts as a missing
one, so the values in the file then count as the user's. An entry that lacks one of
ENTRY_PARTS is left out, and its file counts as damaged too. The next write keeps
the damaged file under another name, and the doctor names it. A value hub did not
write is the user's own choice: apply turns the part that wanted the key off, pinned, with
one line, and leaves the user's value. A key recorded with no part only
follows another key, so a value the user set there stays, and hub writes it no
more until it releases the key. hub puts an earlier value back only
where the file still holds hub's value, and removes an object it made to hold
the key once it is empty. When a key's parent is already a value that is not
an object, such as attribution set to false, hub leaves it as it is. When the file does not parse, hub
leaves it and the key as they are, with one line, and the doctor names the
file until a later apply can read it (see unreadable). When hub can not write
the file, it says so in one line, and the key and its record stay as they were.

Before setup writes hub's own settings file, pin_changed and stand_down
write nothing. They return the keys apply must leave alone. hub.json is how
the tuner knows setup ran, so creating it early would skip setup. Setup's
own apply records the pin later.
"""
import contextlib
import json
import os
import re

from . import files, history, settings

RECORD = "keys.json"
UNREADABLE = "keys_unreadable.json"  # {key: file} hub could not read at the last apply
ENTRY_PARTS = {"file", "key", "hub_value"}  # what hub needs of an entry to put the earlier value back
MISSING = object()
NOT_WRITTEN_LINE = "hub could not write {path}, so {key} stays as it is."
INDENT = re.compile(r"^\{\s*\n([ \t]+)\S")


def settings_file():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(files.home(), ".claude")
    return os.path.join(base, "settings.json")


def global_config_file():
    """~/.claude.json, or .claude.json in CLAUDE_CONFIG_DIR. Older Claude Code versions kept some keys there."""
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or files.home(), ".claude.json")


def setup_done():
    return os.path.exists(files.user_settings_path())


def read_state(name):
    """The object in one of hub's own state files. A missing or damaged one is empty."""
    try:
        data = files.read_json(files.state_path(name), {})
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def is_entry(entry):
    return isinstance(entry, dict) and ENTRY_PARTS <= entry.keys()


def is_record(data):
    return not data or (isinstance(data, dict) and isinstance(data.get("keys"), list)
                        and all(map(is_entry, data["keys"])))


def damaged_records():
    """A damaged keys.json, and each damaged one a write set aside."""
    path = files.state_path(RECORD)
    return ([path] if files.is_damaged(path, is_record) else []) + files.set_aside_copies(path)


def record_problems():
    return [f"hub could not read {path}, its list of the values your Claude Code settings held before hub changed "
            "them. hub can not put those values back by itself. Look in the file for them, then delete it."
            for path in damaged_records()]


def read_record():
    entries = read_state(RECORD).get("keys")
    return [entry for entry in (entries if isinstance(entries, list) else []) if is_entry(entry)]


def write_record(entries):
    files.set_aside_damaged(files.state_path(RECORD), is_record)
    files.write_json(files.state_path(RECORD), {"keys": entries})


def load(path):
    """(data, indent) of a settings file. A missing file is empty, with two spaces.

    Raises ValueError when hub can not read the file or it holds no JSON object.
    """
    try:
        text = files.read_text(path)
    except OSError as error:
        raise ValueError(f"{path} can not be read ({error.strerror})") from None
    if text is None or not text.strip():
        return {}, "  "
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object")
    match = INDENT.match(text)
    return data, match.group(1) if match else "  "


def save(path, data, indent):
    files.write_text(path, json.dumps(data, indent=indent, ensure_ascii=False) + "\n")


def get(data, key):
    node = data
    for name in key.split("."):
        if not isinstance(node, dict) or name not in node:
            return MISSING
        node = node[name]
    return node


def put(data, key, value):
    *parents, last = key.split(".")
    node = data
    for name in parents:
        if not isinstance(node.get(name), dict):
            node[name] = {}
        node = node[name]
    node[last] = value


def delete(data, key):
    *parents, last = key.split(".")
    node = data
    for name in parents:
        node = node.get(name)
        if not isinstance(node, dict):
            return
    node.pop(last, None)


def find(entries, key):
    return next((entry for entry in entries if entry["key"] == key), None)


def unreadable():
    return read_state(UNREADABLE)


def note_unreadable(key, path):
    """Remember that the file of key did not parse, or with path None, that it did."""
    found = unreadable()
    if path is None and key not in found:
        return
    if path is None:
        del found[key]
    else:
        found[key] = path
    if found:
        files.write_json(files.state_path(UNREADABLE), found)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(files.state_path(UNREADABLE))


def unreadable_line(key, path):
    return f"hub could not read {path}, so it left {key} as it is. Fix the file, then say \"apply hub's settings\"."


def first_missing_parent(data, key):
    """The dot path of the first object on the way to key that the file lacks, MISSING when there is
    something else in the way, or None when every parent is there."""
    node, names = data, key.split(".")[:-1]
    for depth, name in enumerate(names):
        if name not in node:
            return ".".join(names[:depth + 1])
        node = node[name]
        if not isinstance(node, dict):
            return MISSING
    return None


def want(key, value, part, lines):
    """Make the file hold value at key, and record what it held before."""
    entries = read_record()
    before = [dict(item) for item in entries]
    entry = find(entries, key)
    if entry is not None and entry.get("left_to_user"):
        return
    path = entry["file"] if entry else settings_file()
    try:
        data, indent = load(path)
    except ValueError:
        note_unreadable(key, path)
        lines.append(unreadable_line(key, path))
        return
    note_unreadable(key, None)
    current = get(data, key)
    if entry is None:
        made = first_missing_parent(data, key)
        if made is MISSING:
            return
        entry = {"file": path, "key": key, "part": part, "hub_value": value,
                 "had_earlier": current is not MISSING, "earlier": None if current is MISSING else current}
        if made:
            entry["made_parent"] = made
        entries.append(entry)
    entry["hub_value"] = value
    write_record(entries)
    if current != value:
        put(data, key, value)
        try:
            save(path, data, indent)
        except OSError:
            write_record(before)  # else the next apply takes the value for a choice of the user's
            lines.append(NOT_WRITTEN_LINE.format(path=path, key=key))


def put_back(entry):
    """Put the earlier value back where the file still holds hub's value. Returns False when unreadable."""
    if entry.get("left_to_user"):
        return True
    try:
        data, indent = load(entry["file"])
    except ValueError:
        return False
    if get(data, entry["key"]) != entry["hub_value"]:
        return True
    if entry.get("had_earlier"):
        put(data, entry["key"], entry["earlier"])
    else:
        delete(data, entry["key"])
        if entry.get("made_parent") and get(data, entry["made_parent"]) == {}:
            delete(data, entry["made_parent"])
    save(entry["file"], data, indent)
    return True


def release(key, lines):
    """Put back the earlier value of key. A file hub can not read or write keeps the record, to try again next apply."""
    entries = read_record()
    entry = find(entries, key)
    if entry is None:
        note_unreadable(key, None)
        return
    try:
        done = put_back(entry)
    except OSError:
        lines.append(NOT_WRITTEN_LINE.format(path=entry["file"], key=key))
        return
    if not done:
        note_unreadable(key, entry["file"])
        lines.append(unreadable_line(key, entry["file"]))
        return
    note_unreadable(key, None)
    write_record([item for item in entries if item is not entry])


def pin_changed(lines, retake=()):
    """Turn off, pinned, each part whose key the user set to another value since hub wrote it.

    Returns the keys apply must leave alone this run. Before setup, a changed
    key keeps its record, and its part waits for setup's own apply. A changed
    key with no part stays the user's (see want). A changed key in retake
    loses its record instead, so the next want keeps the user's value to put
    back. Setup's own apply retakes the keys of the parts it turns on.
    """
    entries, kept, changed, marked = read_record(), [], [], False
    for entry in entries:
        try:
            data, _indent = load(entry["file"])
        except ValueError:
            kept.append(entry)
            continue
        current = get(data, entry["key"])
        if current == entry["hub_value"] or entry.get("left_to_user"):
            kept.append(entry)
        elif not entry.get("part"):
            kept.append(dict(entry, left_to_user=True))
            marked = True
        elif entry["key"] in retake and setup_done():
            marked = True
        else:
            changed.append((entry, current))
    if marked:
        write_record(kept + [entry for entry, _current in changed])
    if not changed:
        return set()
    if not setup_done():
        return {entry["key"] for entry, _current in changed}
    path = files.user_settings_path()
    data = settings.read(path) or settings.empty()
    for entry, current in changed:
        part = entry["part"]
        stored = settings.entry(data, part)
        settings.put(data, part, "off", "user")
        shown = "nothing" if current is MISSING else json.dumps(current, ensure_ascii=False)
        history.add(part, "user", stored["value"] if stored else "on", "off", "user", "apply",
                    f"{entry['key']} was set to {shown} by hand")
        lines.append(f"You set {entry['key']} to {shown}, so {part} is now off and your value stays. "
                     f"Say \"turn on {part}\" to bring it back.")
    settings.write(path, data)
    write_record(kept)
    return set()


def is_set(value):
    """Read an opt-out variable as a standard boolean. Unset, empty, 0, false, no and off all count as not set."""
    return value is not None and str(value).strip().lower() not in ("", "0", "false", "no", "off")


def users_value(key):
    """The user's own value at key. The settings file comes first, then ~/.claude.json, which Claude Code still reads.

    For an env. key, a variable exported in the shell comes between the two. It is the user's choice too, and a
    value in the settings env block would override it at launch, so stand_down holds the part back instead.

    Raises ValueError when the settings file does not parse.
    """
    current = get(load(settings_file())[0], key)
    if current is not MISSING:
        return current
    name = key[len("env."):] if key.startswith("env.") else None
    if name and name in os.environ:
        return os.environ[name]
    try:
        data = files.read_json(global_config_file(), {})
    except (ValueError, OSError):
        return MISSING
    return get(data, key) if isinstance(data, dict) else MISSING


def opt_out_variable(env_names):
    """The first of env_names set in the environment or in the settings file's env block, else None."""
    try:
        block = get(load(settings_file())[0], "env")
    except ValueError:
        block = MISSING
    for name in env_names:
        if is_set(os.environ.get(name)) or (isinstance(block, dict) and is_set(block.get(name))):
            return name
    return None


def stand_down(key, value, part, lines, env_names=(), users_value_counts=True):
    """Turn a part off, pinned, at apply when the user's own choice comes first. Runs before resolving.

    This is for a part that is on by default and that no hub setting names.
    The user's choice is one of env_names being set, such as DO_NOT_TRACK. Or,
    while hub has not written key yet, it is a value other than the part's in
    the settings file or in ~/.claude.json. The part then goes off with one
    line, and the user's value stays. If the user later turns the part on by
    hand, hub writes its value and keeps theirs to put back. Setup's own apply
    counts only the opt-out variable (users_value_counts False), since setup
    turns the part on over an earlier value and keeps that value to put back.

    Returns True when apply must leave key alone this run. That is when the
    choice is there but setup has not run yet, so hub writes nothing until
    setup's own apply.
    """
    path = files.user_settings_path()
    data = settings.read(path) or settings.empty()
    if settings.entry(data, part) is not None:
        return False
    variable = opt_out_variable(env_names)
    if variable:
        reason = f"{variable} is set"
        line = f"{variable} is set, so {part} is now off."
    else:
        if not users_value_counts or find(read_record(), key) is not None:
            return False
        try:
            current = users_value(key)
        except ValueError:
            return False  # want names the file that does not parse
        if current is MISSING or current == value:
            return False
        shown = json.dumps(current, ensure_ascii=False)
        reason = f"{key} was already {shown} in your settings"
        line = f"Your settings already set {key} to {shown}, so {part} is now off and your value stays."
    if not setup_done():
        return True
    settings.put(data, part, "off", "user")
    history.add(part, "user", "on", "off", "user", "apply", reason)
    lines.append(f"{line} Say \"turn on {part}\" to bring it back.")
    settings.write(path, data)
    return False


def restore_all(lines):
    """Put back every earlier value. Returns the entries hub could not put back, and the record then holds only those."""
    left = []
    for entry in read_record():
        try:
            if put_back(entry):
                continue
            line = f"hub could not read {entry['file']}, so {entry['key']} stays as it is."
        except OSError:
            line = NOT_WRITTEN_LINE.format(path=entry["file"], key=entry["key"])
        left.append(entry)
        by_hand = (f"set {entry['key']} back to {json.dumps(entry.get('earlier'), ensure_ascii=False)}"
                   if entry.get("had_earlier") else f"take {entry['key']} out")
        lines.append(f"{line} To undo hub's change by hand, fix the file and {by_hand}.")
    # Uninstall keeps a damaged record for the user. Under its own name a later install would take it for its own
    # record, and the values hub just put back for changes the user made.
    files.set_aside_damaged(files.state_path(RECORD), is_record)
    if left:
        write_record(left)
        lines.append(f"hub kept {files.state_path(RECORD)}, its list of the values it could not put back.")
    return left

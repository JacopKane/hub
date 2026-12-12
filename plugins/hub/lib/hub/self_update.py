"""self_update: Claude Code's background auto-update, turned on for hub's own marketplace.

    stand_down(lines)               at apply, before resolving: the user's own choice turns the part off
    follow(data, lines, stood)      at apply, after resolving: write the value that fits the part
    take_line()                     at a chat start: the line for the user, once
    restore(lines)                  at uninstall: turn off what hub turned on

Claude Code updates a marketplace's plugins by itself while the marketplace's
autoUpdate is true. It reads the extraKnownMarketplaces entry in the settings
first, and then its own known_marketplaces.json. At an interactive start it
copies the value from the settings into that second file, which hub only
reads.

This is not a key for keys.py. A marketplace name may hold a dot. And when hub
takes its true back, removing the value is not enough, because the copied true
would keep the updates on. So hub writes false instead. self_update.json in
hub's state remembers each value hub wrote, per settings file and marketplace,
so hub knows its own false from the user's. A missing value is no choice,
because a second `claude plugin marketplace add` drops it.

hub finds its marketplace by the folder this copy runs from. A hub from a
local folder, or one loaded with --plugin-dir, has nothing to update, so hub
leaves everything as it is. An entry never ends up without its source, because
Claude Code ignores such an entry.
"""
import os
import sys

from . import files, history, keys, resolve, settings

PART = "self_update"
RECORD = "self_update.json"
DECLARED = "extraKnownMarketplaces"
UPDATING_SOURCES = ("github", "git", "url")  # the kinds Claude Code downloads
# Each of these keeps Claude Code from updating plugins by itself.
OPT_OUT = ("DISABLE_AUTOUPDATER", "DISABLE_UPDATES", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
FORCE = "FORCE_AUTOUPDATE_PLUGINS"  # with this one set, Claude Code updates plugins in spite of the others
MANAGED_FOLDER = "/Library/Application Support/ClaudeCode" if sys.platform == "darwin" else "/etc/claude-code"
MISSING = keys.MISSING
ON_LINE = f'hub now updates itself through Claude Code. Say "turn off {PART}" to stop it.'
VARIABLE_LINE = f'{{variable}} is set, so {PART} is now off. Unset it and say "turn on {PART}" to bring it back.'
OFF_LINE = f"Auto-update is off for hub's marketplace in {{path}}, so {PART} is now off and your value stays. "
BACK = f'Say "turn on {PART}" to bring it back.'
BACK_ELSEWHERE = f'Change it there first, and then say "turn on {PART}".'
USERS_TRUE_LINE = ("Claude Code still updates hub by itself, because you turned that on yourself. To stop it, turn off "
                   "auto-update for {name} in /plugin under Marketplaces.")
LEFT_OFF_LINE = (f"hub left auto-update off for its marketplace in {{path}}. If you install hub again, say "
                 f'"turn on {PART}" to let it update itself.')


def read_object(path):
    """The JSON object in a file that hub only reads. A missing or broken one is empty."""
    try:
        data = files.read_json(path, {})
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def plugins_folder():
    folder = os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR")
    return os.path.expanduser(folder) if folder else os.path.join(os.path.dirname(keys.settings_file()), "plugins")


def known_entry(path, name):
    """What Claude Code recorded about the marketplace, or an empty object."""
    entry = read_object(path).get(name)
    return entry if isinstance(entry, dict) else {}


def updates_from(source):
    return isinstance(source, dict) and source.get("source") in UPDATING_SOURCES


def own_marketplace():
    """The marketplace this copy of hub was installed from, or None when Claude Code does not update it.

    {"name", "file": the user's settings file, "known_file": Claude Code's record of the marketplaces}
    """
    folder, own = plugins_folder(), os.path.realpath(files.PLUGIN_ROOT)
    known_file = os.path.join(folder, "known_marketplaces.json")
    installed = read_object(os.path.join(folder, "installed_plugins.json")).get("plugins")
    for plugin, copies in (installed.items() if isinstance(installed, dict) else ()):
        copies = copies if isinstance(copies, list) else []
        paths = [copy.get("installPath") for copy in copies if isinstance(copy, dict)]
        if any(isinstance(path, str) and os.path.realpath(path) == own for path in paths):
            name = plugin.rpartition("@")[2]
            if updates_from(known_entry(known_file, name).get("source")):
                return {"name": name, "file": keys.settings_file(), "known_file": known_file}
    return None


def declared_entry(data, name):
    """The marketplace's entry in a settings file's data, or None."""
    marketplaces = data.get(DECLARED)
    return marketplaces.get(name) if isinstance(marketplaces, dict) else None


def auto_update(entry):
    return entry.get("autoUpdate", MISSING) if isinstance(entry, dict) else MISSING


def is_no(value):
    """Whether an autoUpdate value keeps updates off by choice. Anything but true counts, and a missing one does not."""
    return value is not MISSING and value is not True


def opt_out_variable():
    """The variable that keeps Claude Code from updating plugins, or None."""
    return None if keys.opt_out_variable((FORCE,)) else keys.opt_out_variable(OPT_OUT)


def label(name):
    return f"{DECLARED}.{name}.autoUpdate"


def read_records():
    return files.read_json(files.state_path(RECORD), {"marketplaces": []})["marketplaces"]


def write_records(records):
    files.write_json(files.state_path(RECORD), {"marketplaces": records})


def record_of(records, marketplace):
    """hub's record for the marketplace: its value is what hub wrote last.

    line_waits is true until the user has been told that hub wrote true.
    """
    return next((record for record in records
                 if (record["file"], record["name"]) == (marketplace["file"], marketplace["name"])), None)


def put(data, marketplace, value):
    """Set autoUpdate in a settings file's data. False when the entry is in a shape hub leaves alone.

    An entry with no source gets the one Claude Code recorded.
    """
    marketplaces = data.setdefault(DECLARED, {})
    entry = marketplaces.setdefault(marketplace["name"], {}) if isinstance(marketplaces, dict) else None
    if not isinstance(entry, dict):
        return False
    source = entry.get("source", known_entry(marketplace["known_file"], marketplace["name"]).get("source"))
    if not updates_from(source):
        return False
    entry["source"] = source
    entry["autoUpdate"] = value
    return True


# the user's own choice

def other_settings_files():
    """The project, local and managed settings files, which rank above the user's own."""
    folders = [os.environ.get("CLAUDE_PROJECT_DIR")]
    try:
        folders += [os.getcwd(), settings.find_repo(None)]
    except OSError:
        pass  # the folder this process started in is gone
    paths = [os.path.join(folder, ".claude", name) for folder in dict.fromkeys(folders) if folder
             for name in ("settings.local.json", "settings.json")]
    paths.append(os.path.join(MANAGED_FOLDER, "managed-settings.json"))
    drop_ins = os.path.join(MANAGED_FOLDER, "managed-settings.d")
    try:
        paths += [os.path.join(drop_ins, name) for name in sorted(os.listdir(drop_ins)) if name.endswith(".json")]
    except OSError:
        pass  # no drop-in folder
    own = os.path.realpath(keys.settings_file())
    return [path for path in paths if os.path.realpath(path) != own]


def users_no(marketplace, by_hand):
    """(line, reason) when the user keeps updates off, else None.

    by_hand is whether the user turned the part on in hub. Then only a false that came after hub wrote
    its true counts, because the others were there when the user gave that order.
    """
    name = marketplace["name"]
    try:
        current = auto_update(declared_entry(keys.load(marketplace["file"])[0], name))
    except ValueError:
        return None  # follow names the file that does not parse
    record = record_of(read_records(), marketplace) or {}
    variable = None if by_hand else opt_out_variable()
    if variable:
        return VARIABLE_LINE.format(variable=variable), f"{variable} is set"
    wrote = record.get("value", MISSING)
    known = auto_update(known_entry(marketplace["known_file"], name))
    path = None
    # After hub wrote false, a false in either file is hub's own or Claude Code's copy of it.
    if wrote is True or (wrote is MISSING and not by_hand):
        if is_no(current):
            path = marketplace["file"]
        elif is_no(known) and not record.get("known_was_off"):
            path = marketplace["known_file"]
    if path:
        return OFF_LINE.format(path=path) + BACK, f"autoUpdate is off in {path}"
    for path in () if by_hand else other_settings_files():
        if is_no(auto_update(declared_entry(read_object(path), name))):
            return OFF_LINE.format(path=path) + BACK_ELSEWHERE, f"autoUpdate is off in {path}"
    return None


def stand_down(lines):
    """Turn the part off, pinned, when the user keeps updates off. See keys.stand_down for the same step on a key.

    Returns "waits" when setup has not run yet, so hub writes nothing until setup's own apply. Returns
    "off" when it turned the part off, else None.
    """
    marketplace = own_marketplace()
    if marketplace is None:
        return None
    path = files.user_settings_path()
    data = settings.read(path) or settings.empty()
    stored = settings.entry(data, PART)
    if stored is not None and stored["value"] == "off":
        return None
    found = users_no(marketplace, by_hand=stored is not None)
    if found is None:
        return None
    if not keys.setup_done():
        return "waits"
    line, reason = found
    settings.put(data, PART, "off", "user")
    history.add(PART, "user", stored["value"] if stored else "on", "off", "user", "apply", reason)
    lines.append(line)
    settings.write(path, data)
    drop_summary_entry()
    return "off"


# hub's own value

def follow(data, lines, stood=None, ran_before=False, in_setup=False):
    """While the part runs, autoUpdate is true. Off, hub's own true becomes false.

    ran_before is whether the part ran at the last apply. Setup's summary always says the line.
    """
    if stood == "waits":
        return
    if data["tools"]["claude_code"]["flags"].get(PART, {}).get("runs"):
        turn_on(lines, in_setup)
        return
    turn_off(lines, keys.unreadable_line)
    if ran_before and stood is None:
        name_users_true(lines)


def turn_on(lines, in_setup):
    marketplace = own_marketplace()
    if marketplace is None:
        return
    name, path = marketplace["name"], marketplace["file"]
    try:
        data, indent = keys.load(path)
    except ValueError:
        keys.note_unreadable(label(name), path)
        lines.append(keys.unreadable_line(label(name), path))
        return
    keys.note_unreadable(label(name), None)
    records = read_records()
    record = record_of(records, marketplace)
    wrote = record["value"] if record else MISSING
    current, known = auto_update(declared_entry(data, name)), auto_update(known_entry(marketplace["known_file"], name))
    if record and record.get("known_was_off") and not is_no(known):
        del record["known_was_off"]  # Claude Code has copied hub's true, so a false there is a new choice
        write_records(records)
    if current is True or (current is MISSING and wrote is MISSING and known is True):
        if wrote is False:
            write_records([item for item in records if item is not record])  # the user turned it on since
        elif wrote is True and in_setup:
            lines.append(ON_LINE)
            if record.pop("line_waits", False):
                write_records(records)
        return
    if not put(data, marketplace, True):
        return
    first = wrote is not True
    # A user who turned the part on by hand reads the line in that answer.
    unasked = settings.entry(settings.read(files.user_settings_path()) or settings.empty(), PART) is None
    if first:
        records = [item for item in records if item is not record]
        records.append({**marketplace, "value": True, **({"known_was_off": True} if is_no(known) else {}),
                        **({"line_waits": True} if unasked and not in_setup else {})})
        write_records(records)
    keys.save(path, data, indent)
    if first:
        lines.append(ON_LINE)
        if unasked:
            add_summary_entry()


def turn_off(lines, unreadable_line):
    """Write false wherever hub's own true still keeps updates on. Every other value there is the user's."""
    records = read_records()
    kept = []
    for record in records:
        name, path = record["name"], record["file"]
        try:
            data, indent = keys.load(path)
        except ValueError:
            keys.note_unreadable(label(name), path)
            lines.append(unreadable_line(label(name), path))
            kept.append(record)
            continue
        keys.note_unreadable(label(name), None)
        current = auto_update(declared_entry(data, name))
        copied = auto_update(known_entry(record["known_file"], name)) is True
        if (current is True and record["value"] is True) or (current is MISSING and copied):
            if put(data, record, False):
                kept.append({"name": name, "file": path, "known_file": record["known_file"], "value": False})
                write_records(kept + [item for item in records if item not in kept and item is not record])
                keys.save(path, data, indent)
        elif is_no(current) and record["value"] is False:
            kept.append(record)
    if kept != records:
        write_records(kept)


def name_users_true(lines):
    """Say that the user's own true still updates hub after they turned the part off."""
    marketplace = own_marketplace()
    if marketplace is None or opt_out_variable():
        return
    name = marketplace["name"]
    current = auto_update(declared_entry(read_object(marketplace["file"]), name))
    known = auto_update(known_entry(marketplace["known_file"], name))
    if record_of(read_records(), marketplace) is None and (current is True or (current is MISSING and known is True)):
        lines.append(USERS_TRUE_LINE.format(name=name))


def restore(lines):
    turn_off(lines, lambda key, path: f"hub could not read {path}, so {key} stays as it is.")
    lines += [LEFT_OFF_LINE.format(path=record["file"]) for record in read_records() if record["value"] is False]


# the line for the user, since the apply of a hook drops its lines

def take_line():
    """ON_LINE for the first chat that starts after hub wrote true, else "".

    It needs no plugin mod. It stays away when the band showed the line, and the band then leaves it out. While
    the user keeps updates off, it waits. A claude -p run leaves it for the next chat, because nobody reads it there.
    """
    if not any(record.get("line_waits") for record in read_records()):
        return ""
    from . import sessions  # only a waiting line needs it, so other chat starts do not look the process up
    _, process = sessions.chat_process()
    if sessions.is_print_run((process or {}).get("args")):
        return ""
    with files.locked():  # so only one of the chats that start together takes it
        marketplace, records = own_marketplace(), read_records()
        record = record_of(records, marketplace) if marketplace else None
        if record is None or not record.get("line_waits"):
            return ""
        current = auto_update(declared_entry(read_object(marketplace["file"]), marketplace["name"]))
        if current is not True or users_no(marketplace, by_hand=False):
            return ""
        del record["line_waits"]
        write_records(records)
    from . import tuner  # only this step needs it
    return ON_LINE if tuner.not_on_the_band([{"id": f"update:{PART}"}]) else ""


def add_summary_entry():
    """Give the part's entry in the update summary, which the band shows, the whole line."""
    path = files.state_path("update-summary.json")
    summary = files.read_json(path, {"changes": []})
    entry = {"id": PART, "value": "on", "since": resolve.now(), "text": ON_LINE}
    summary["changes"] = [change for change in summary.get("changes", []) if change.get("id") != PART] + [entry]
    files.write_json(path, summary)


def drop_summary_entry():
    from . import changes  # it imports apply, which imports this module
    changes.acted_on(PART)

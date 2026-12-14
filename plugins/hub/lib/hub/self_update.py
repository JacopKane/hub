"""self_update: Claude Code's background auto-update, turned on for hub's own marketplace.

    stand_down(lines, ordered)      at apply, before resolving: the user's own choice turns the part off
    follow(data, lines, stood, ...) at apply, after resolving: write the value that fits the part
    obey_off(lines)                 at an apply that builds nothing: an off still turns updates off
    take_line()                     at a chat start: the line for the user, once, and a dropped false written again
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
because a second `claude plugin marketplace add` drops it. A false of the user's
gives way only to a "turn on self_update" said now. An `on` in hub.json is not
enough, because it outlives an uninstall and the record does not.

hub finds its marketplace by the folder this copy runs from. A hub from a
local folder, or one loaded with --plugin-dir, has nothing to update, so hub
leaves everything as it is. A copy that an update replaced finds it by the new
copy, which Claude Code puts in a folder beside the old one. An entry never
ends up without its source, because Claude Code ignores such an entry. And hub turns updates on only where the entry
names the same place as Claude Code's record.

autoUpdate counts for the whole marketplace. So where the marketplace offers
other plugins too, or hub cannot read what it offers, hub waits for the user's
order.
"""
import os
import re
import sys

from . import files, history, keys, resolve, settings

PART = "self_update"
RECORD = "self_update.json"
DECLARED = "extraKnownMarketplaces"
UPDATING_SOURCES = ("github", "git", "url")  # the kinds Claude Code downloads
GITHUB_ADDRESS = re.compile(r"(?:https://|ssh://git@|git@)github\.com[/:]", re.IGNORECASE)
MANIFEST = os.path.join(".claude-plugin", "marketplace.json")  # where a source without a path has it
# Each of these keeps Claude Code from updating plugins by itself.
OPT_OUT = ("DISABLE_AUTOUPDATER", "DISABLE_UPDATES", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
FORCE = "FORCE_AUTOUPDATE_PLUGINS"  # with this one set, Claude Code updates plugins in spite of the others
MANAGED_FOLDER = "/Library/Application Support/ClaudeCode" if sys.platform == "darwin" else "/etc/claude-code"
MISSING = keys.MISSING
ON_LINE = f'hub now updates itself through Claude Code. Say "turn off {PART}" to stop it.'
OTHERS_LINE = " Any other plugins you have from the marketplace {name} now update by themselves too."
OUTRANKED_LINE = ("hub turned on auto-update for its marketplace, but {path} sets it to false, so hub does not update "
                  "itself where that file applies.")
WAITS_LINE = ("hub turned on auto-update for its marketplace, but {variable} is set, so Claude Code updates no plugin "
              "until you unset it.")
VARIABLE_LINE = f'{{variable}} is set, so {PART} is now off. Unset it and say "turn on {PART}" to bring it back.'
OFF_LINE = f"Auto-update is off for hub's marketplace in {{path}}, so {PART} is now off and your value stays. "
BACK = f'Say "turn on {PART}" to bring it back.'
BACK_ELSEWHERE = f'Change it there first, and then say "turn on {PART}".'
USERS_TRUE_LINE = ("Claude Code still updates hub by itself. Auto-update is on for {name}, and hub has no record that "
                   "it turned that on. To stop it, turn off auto-update for {name} in /plugin under Marketplaces.")
STAYS_OFF_LINE = (f'Auto-update was already false for hub\'s marketplace when you said "turn on {PART}", so this undo '
                  f"leaves {PART} off. ") + BACK
OVER_FALSE = "autoUpdate was false before"  # the reason in the history line of an order that replaced a false
LEFT_OFF_LINE = (f"hub left auto-update off for its marketplace in {{path}}. If you install hub again, say "
                 f'"turn on {PART}" to let it update itself.')
ALL_PROJECTS_LINE = f"{PART} has one value for all your projects, so it is now off in all of them."
ONE_PROJECT_LINE = (f"{PART} has one value for all your projects, so it can not be turned on for one of them. "
                    f'Say "turn on {PART}" to turn it on for all.')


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


def place(source):
    """What tells where a source points, or None when hub cannot tell. Spellings of one GitHub repo give the same."""
    kind = source["source"]
    address = source.get("repo" if kind == "github" else "url")
    if not isinstance(address, str):
        return None
    if kind == "github":
        address = "https://github.com/" + address
    if kind != "url":
        address = address.rstrip("/").removesuffix(".git")
        if GITHUB_ADDRESS.match(address):
            address = GITHUB_ADDRESS.sub("github.com/", address, count=1).lower()
    return kind == "url", address, source.get("ref") or None, source.get("path") or None


def own_marketplace():
    """The marketplace this copy of hub was installed from, or None when Claude Code does not update it.

    {"name", "file": the user's settings file, "known_file": Claude Code's record of the marketplaces}
    """
    folder, versions = plugins_folder(), os.path.dirname(os.path.realpath(files.PLUGIN_ROOT))
    known_file = os.path.join(folder, "known_marketplaces.json")
    installed = read_object(os.path.join(folder, "installed_plugins.json")).get("plugins")
    for plugin, copies in (installed.items() if isinstance(installed, dict) else ()):
        copies = copies if isinstance(copies, list) else []
        paths = [copy.get("installPath") for copy in copies if isinstance(copy, dict)]
        if any(isinstance(path, str) and os.path.dirname(os.path.realpath(path)) == versions for path in paths):
            name = plugin.rpartition("@")[2]
            if updates_from(known_entry(known_file, name).get("source")):
                return {"name": name, "file": keys.settings_file(), "known_file": known_file}
    return None


def offers_only_hub(marketplace):
    """Whether the marketplace's manifest lists one plugin, which is hub. False when hub cannot read it."""
    entry = known_entry(marketplace["known_file"], marketplace["name"])
    path = entry.get("installLocation")
    if not isinstance(path, str):
        return False
    if os.path.isdir(path):  # else the manifest itself, as for a url source
        path = os.path.join(path, str(entry["source"].get("path") or MANIFEST))
    plugins = read_object(path).get("plugins")
    return (isinstance(plugins, list) and len(plugins) == 1 and isinstance(plugins[0], dict)
            and plugins[0].get("name") == "hub")


def declared_entry(data, name):
    """The marketplace's entry in a settings file's data, or None."""
    marketplaces = data.get(DECLARED)
    return marketplaces.get(name) if isinstance(marketplaces, dict) else None


def auto_update(entry):
    return entry.get("autoUpdate", MISSING) if isinstance(entry, dict) else MISSING


def updates_now(marketplace):
    """Whether Claude Code updates the marketplace by the user's settings, or by its own copy when they say nothing."""
    current = auto_update(declared_entry(read_object(marketplace["file"]), marketplace["name"]))
    known = auto_update(known_entry(marketplace["known_file"], marketplace["name"]))
    return current is True or (current is MISSING and known is True)


def is_no(value):
    """Whether an autoUpdate value keeps updates off by choice. Anything but true counts, and a missing one does not."""
    return value is not MISSING and value is not True


def opt_out_variable():
    """The variable that keeps Claude Code from updating plugins, or None."""
    return None if keys.opt_out_variable((FORCE,)) else keys.opt_out_variable(OPT_OUT)


def label(name):
    return f"{DECLARED}.{name}.autoUpdate"


def read_records():
    """The records hub can use. A damaged one counts as a missing one."""
    records = read_object(files.state_path(RECORD)).get("marketplaces")
    return [record for record in (records if isinstance(records, list) else [])
            if isinstance(record, dict) and {"name", "file", "known_file", "value"} <= record.keys()]


def write_records(records):
    files.write_json(files.state_path(RECORD), {"marketplaces": records})


def record_of(records, marketplace):
    """hub's record for the marketplace: its value is what hub wrote last.

    line_waits is true until the user has been told that hub wrote true.
    """
    return next((record for record in records
                 if (record["file"], record["name"]) == (marketplace["file"], marketplace["name"])), None)


def put(data, marketplace, value):
    """Set autoUpdate in a settings file's data. False when the entry is one hub leaves alone.

    An entry with no source gets the one Claude Code recorded. One whose source names another place than that
    record never gets true.
    """
    marketplaces = data.setdefault(DECLARED, {})
    entry = marketplaces.setdefault(marketplace["name"], {}) if isinstance(marketplaces, dict) else None
    if not isinstance(entry, dict):
        return False
    recorded = known_entry(marketplace["known_file"], marketplace["name"]).get("source")
    source = entry.get("source", recorded)
    if not updates_from(source):
        return False
    if value is True and (place(source) is None or place(source) != place(recorded)):
        return False
    entry["source"] = source
    entry["autoUpdate"] = value
    return True


def on_line(marketplace):
    """What the user reads after hub wrote true."""
    variable = opt_out_variable()
    if variable:
        return WAITS_LINE.format(variable=variable)
    path = outranking_false(marketplace["name"])
    if path:
        return OUTRANKED_LINE.format(path=path)
    return ON_LINE + ("" if offers_only_hub(marketplace) else OTHERS_LINE.format(name=marketplace["name"]))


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


def outranking_false(name):
    """The first file that ranks above the user's settings and keeps updates off, or None."""
    return next((path for path in other_settings_files()
                 if is_no(auto_update(declared_entry(read_object(path), name)))), None)


def users_no(marketplace, by_hand):
    """(line, reason) when the user keeps updates off, else None.

    by_hand is whether hub.json holds an on for the part. The variables then do not count. A false still does,
    unless hub replaced it at the user's order, or it ranks above the user's settings and was there at that order.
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
    users_true = wrote is MISSING and (current is True or (current is MISSING and known is True))
    path = None
    # After hub wrote false, a false in either file is hub's own or Claude Code's copy of it.
    if wrote is not False and is_no(current):
        path = marketplace["file"]
    # Without a value in the settings, Claude Code goes by its own copy, so a false there counts, however old it is.
    elif wrote is not False and is_no(known) and not users_true and not (
            current is True and record.get("known_was_off")):
        path = marketplace["known_file"]
    if path:
        return OFF_LINE.format(path=path) + BACK, f"autoUpdate is off in {path}"
    path = None if by_hand and (users_true or wrote is True) else outranking_false(name)
    return (OFF_LINE.format(path=path) + BACK_ELSEWHERE, f"autoUpdate is off in {path}") if path else None


def off_before_order(stored):
    """The reason for the history line when updates were off until the order the user gives now, else None.

    An undo of the order then turns them off again. stored is whether hub.json holds a value for the part.
    """
    marketplace = own_marketplace()
    if marketplace is None:
        return None
    if users_no(marketplace, by_hand=True):
        return OVER_FALSE
    return "" if not updates_now(marketplace) or users_no(marketplace, by_hand=stored) else None


def false_replaced_since(line):
    """Whether an order replaced a false after this off, so an undo of the off must not turn updates on."""
    if (line["flag"], line["new"]) != (PART, "off"):
        return False
    every = history.lines()
    return any(later.get("reason") == OVER_FALSE for later in every[every.index(line) + 1:])


def stand_down(lines, ordered=False):
    """Turn the part off, pinned, when the user keeps updates off. See keys.stand_down for the same step on a key.

    ordered is whether the user has just said to turn the part on. Nothing they set before stands against that.
    Returns "waits" when setup has not run yet, so hub writes nothing until setup's own apply. Returns
    "off" when it turned the part off, else None.
    """
    marketplace = own_marketplace()
    if marketplace is None or ordered:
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

def follow(data, lines, stood=None, ran_before=False, in_setup=False, ordered=False, answered=False):
    """While the part runs, autoUpdate is true. Off, hub's own true becomes false.

    ran_before is whether the part ran at the last apply, or the user has just said to turn it off.
    Setup's summary always says the line. ordered is as in
    stand_down, and answered is whether the user reads lines in an answer.
    """
    if stood == "waits":
        return
    if data["tools"]["claude_code"]["flags"].get(PART, {}).get("runs"):
        turn_on(lines, in_setup, ordered, answered)
        return
    turn_off(lines, keys.unreadable_line)
    if ran_before and stood is None:
        name_users_true(lines)


def obey_off(lines):
    """Turn updates off when the stored value is off, for a copy of hub that builds nothing."""
    stored = settings.entry(settings.read(files.user_settings_path()), PART)
    if stored is not None and stored["value"] == "off":
        turn_off(lines, keys.unreadable_line)


def turn_on(lines, in_setup, ordered, answered):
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
    elif record and ordered and is_no(known):
        record["known_was_off"] = True
        write_records(records)
    if current is True or (current is MISSING and wrote is MISSING and known is True):
        if wrote is False:
            write_records([item for item in records if item is not record])  # the user turned it on since
        elif wrote is True and in_setup:
            lines.append(on_line(marketplace))
            if record.pop("line_waits", False):
                write_records(records)
        return
    stored = settings.entry(settings.read(files.user_settings_path()) or settings.empty(), PART)
    # The record shows that a stored on is an order hub has acted on, and not one from before an uninstall.
    if not (ordered or (stored and record) or offers_only_hub(marketplace)):
        return
    if not put(data, marketplace, True):
        return
    first, before = wrote is not True or ordered, records
    if first:
        records = [item for item in records if item is not record]
        records.append({**marketplace, "value": True, **({"known_was_off": True} if is_no(known) else {}),
                        **({} if answered or in_setup else {"line_waits": True})})
    write_records(records)  # first, so a true of hub's is never taken for the user's
    try:
        keys.save(path, data, indent)
    except OSError:
        write_records(before)
        lines.append(keys.NOT_WRITTEN_LINE.format(path=path, key=label(name)))
        return
    if first:
        line = on_line(marketplace)
        lines.append(line)
        if not answered:
            add_summary_entry(line)


def turn_off(lines, unreadable_line):
    """Write false wherever hub's own true still keeps updates on. Every other value there is the user's.

    The records come last. When hub stops in between, the false counts as the user's, and updates stay off.
    """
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
                try:
                    keys.save(path, data, indent)
                except OSError:
                    lines.append(keys.NOT_WRITTEN_LINE.format(path=path, key=label(name)))
                    kept.append(record)
                    continue
                kept.append({"name": name, "file": path, "known_file": record["known_file"], "value": False})
        elif is_no(current) and record["value"] is False:
            kept.append(record)
    if kept != records:
        write_records(kept)


def name_users_true(lines):
    """Say that the user's own true still updates hub after they turned the part off."""
    marketplace = own_marketplace()
    if marketplace is None or opt_out_variable():
        return
    if record_of(read_records(), marketplace) is None and updates_now(marketplace):
        lines.append(USERS_TRUE_LINE.format(name=marketplace["name"]))


def restore(lines):
    """Returns whether a true of hub's is still there. Its record then stays, so a later hub knows the true is hub's."""
    turn_off(lines, lambda key, path: f"hub could not read {path}, so {key} stays as it is.")
    lines += [LEFT_OFF_LINE.format(path=record["file"]) for record in read_records() if record["value"] is False]
    left = [record for record in read_records() if record["value"] is True]
    if left:
        write_records(left)  # a record of hub's false would make it hub's to change again after an install
    return bool(left)


# the line for the user, since the apply of a hook drops its lines

def take_line():
    """ON_LINE for the first chat that starts after hub wrote true, else "".

    It needs no plugin mod. It stays away when the band showed the line, and the band then leaves it out. While
    the user keeps updates off, it waits. A claude -p run leaves it for the next chat, because nobody reads it there.
    A second marketplace add may have dropped hub's false since the last apply, so this first writes it again.
    """
    if any(record["value"] is False and updates_now(record) for record in read_records()):
        with files.locked():
            obey_off([])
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
    return on_line(marketplace) if tuner.not_on_the_band([{"id": f"update:{PART}"}]) else ""


def add_summary_entry(line):
    """Give the part's entry in the update summary, which the band shows, the whole line."""
    path = files.state_path("update-summary.json")
    summary = files.read_state("update-summary.json", {"changes": []})
    entry = {"id": PART, "value": "on", "since": resolve.now(), "text": line}
    summary["changes"] = [change for change in summary.get("changes", []) if change.get("id") != PART] + [entry]
    files.write_json(path, summary)


def drop_summary_entry():
    from . import changes  # it imports apply, which imports this module
    changes.acted_on(PART)

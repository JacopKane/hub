"""Links and copies in the tools' folders, and the record of each one.

    ~/.claude/agents/hub-<id>.md        link to parts/<id>/agent.md or its built copy
    ~/.claude/skills/hub-<id>/          link to parts/<id>/skill/ or its built copy
    ~/.claude/output-styles/hub-style.md  link to parts/<id>/style.md or its built copy
    ~/.local/state/claude-hub/store-key and with-key  links to the key store's two programs

Every entry goes into ~/.local/state/claude-hub/links.json with the part, the
kind and the type (link, file or folder). hub now makes only links. The file
and folder entries are Cursor copies an earlier hub made, and apply removes
them like any entry that is no longer wanted. Hub changes or removes only an
entry it recorded and that is still as hub left it. A path that is in the way
and is not hub's own stays as it is, and apply names it in one line.

When the user has an agent of the same plain name, such as builder.md, hub
makes no link, says why in one line, and offers to switch. Every clash goes
into clashes.json, and hub's doctor names it. Taking the offer
moves the user's file to ~/.local/state/claude-hub/held/agents/, and undo moves
it back. A hub link the user deleted turns its part off, pinned, as if the
user had turned it off. An old terminal link from an earlier hub is removed
with the rest of the record.

A second Claude Code settings folder, named by CLAUDE_CONFIG_DIR, shares the
one record. An apply makes and removes agent, skill and style links only in
the folder of the chat that runs it, and it compares folders by real path.
The other folder's links keep their record, and the built copies they point
at stay, until an apply runs in that folder. A link the user deleted there
also waits for that apply, which then turns its part off. When the whole
other folder is gone, its entries drop out of the record and no part turns
off.

The key store's two links give its programs a path that stays the same after
an update. They sit in hub's own state folder, so apply makes a deleted one
again and turns nothing off.

hub saves the record before and after each step, so an apply that stops
partway leaves a trace of what it was doing. Before it makes or changes an
entry, it saves the entry with state "planned", plus the entry before it if
there was one. Before it removes an entry, it saves it with state "removing".
The next apply or uninstall settles each marked entry first, by the same rule
as is_own. A planned link is hub's only while it points at the target hub
planned or had before, inside that target's root. Any other path drops out of
the record and stays as it is.

A link hub can not make or remove, such as in a folder it may not write to,
stops nothing else. The record keeps what is there, marked not_written_by with
this copy of hub, so is_fresh does not ask for an apply at every hook. The
doctor names each one until a later apply works. A damaged links.json keeps a
copy, and hub makes the record again from the links on disk that have its own
name and target.
"""
import contextlib
import hashlib
import os
import shutil

from . import build, files, history, settings

RECORD = "links.json"
OFFERS = "switch-offers.json"
CLASHES = "clashes.json"
NOT_WRITTEN = "links_not_written.json"  # {"lines": [...]}, one for each link hub could not change at the last apply
RELOAD_SKILLS = "reload-skills"
AGENTS_FOLDER_MADE = "agents-folder-made.json"
PREFIX = "hub-"
PINNED_KINDS = ("agent", "skill", "style", "bin")
STYLE_FILE = "hub-style.md"
# The programs a user or a script starts by a path that stays the same, {part: {name in the state folder: script}}.
PROGRAMS = {"key_store": {"store-key": "store_key.py", "with-key": "with_key.py"},
            "private_chat": {"private-chat": "private_chat.py"}}


class LinkError(ValueError):
    pass


def claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(files.home(), ".claude")


def agent_path(part_id):
    return os.path.join(claude_dir(), "agents", f"{PREFIX}{part_id}.md")


def skill_path(part_id):
    return os.path.join(claude_dir(), "skills", f"{PREFIX}{part_id}")


def style_path():
    return os.path.join(claude_dir(), "output-styles", STYLE_FILE)


def settings_folder(entry):
    """The Claude Code settings folder an agent, skill or style link sits in, two levels above it. Else None."""
    if entry["type"] != "link" or entry["kind"] not in ("agent", "skill", "style"):
        return None
    return os.path.dirname(os.path.dirname(entry["path"]))


def other_folder(entry):
    """The settings folder of an entry when it is not this chat's, compared by real path. Else None."""
    folder = settings_folder(entry)
    return folder if folder and os.path.realpath(folder) != os.path.realpath(claude_dir()) else None


def built_path(kind, part_id):
    if kind == "agent":
        return files.state_path(os.path.join("built", "agents", f"{part_id}.md"))
    if kind == "style":
        return files.state_path(os.path.join("built", "output-styles", STYLE_FILE))
    return files.state_path(os.path.join("built", "skills", f"{PREFIX}{part_id}"))


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_record(data):
    return isinstance(data, dict) and isinstance(data.get("links"), list) and all(
        isinstance(entry, dict) and {"path", "part", "kind", "type"} <= entry.keys() for entry in data["links"])


def load_record():
    """(the entries, whether links.json is damaged). A damaged record is made again from the links on disk."""
    try:
        data = files.read_json(files.state_path(RECORD), {"links": []})
        if is_record(data):
            return data["links"], False
    except ValueError:
        pass
    return links_on_disk(), True


def read_record():
    return load_record()[0]


def copy_root(target, part, name):
    """The plugin copy a link's target is in, when it is <copy>/parts/<part>/<name> and the copy is this one or in a
    folder beside it, where Claude Code keeps the copy from before an update. Else None."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(target)))
    shipped = os.path.join(root, "parts", part, name)
    beside = os.path.dirname(root) == os.path.dirname(files.PLUGIN_ROOT)
    return root if beside and target == shipped == os.path.normpath(target) else None


def links_on_disk():
    """A record entry for each link that has the name and the target hub gives its links, and so is hub's own."""
    parts = set()
    for folder in (files.PARTS_DIR, os.path.join(claude_dir(), "agents"), os.path.join(claude_dir(), "skills")):
        with contextlib.suppress(OSError):  # the last two also name a part that an update took out of hub
            parts.update(name.removeprefix(PREFIX).removesuffix(".md") for name in os.listdir(folder)
                         if folder == files.PARTS_DIR or name.startswith(PREFIX))
    found = {}
    for part in sorted(parts):
        has_style = os.path.isfile(os.path.join(files.PARTS_DIR, part, "style.md"))
        for kind, path, name in (("agent", agent_path(part), "agent.md"), ("skill", skill_path(part), "skill"),
                                 ("style", style_path(), "style.md")):
            if not os.path.islink(path):
                continue
            target = os.readlink(path)
            is_built = target == built_path(kind, part) and (kind != "style" or has_style)
            root = files.state_dir() if is_built else copy_root(target, part, name)
            if root:
                found[path] = {"path": path, "part": part, "kind": kind, "type": "link", "target": target, "root": root}
        for name, script in PROGRAMS.get(part, {}).items():
            path = files.state_path(name)
            target = os.readlink(path) if os.path.islink(path) else None
            # As for the agent links, a target in the copy from before an update counts, so apply points it here.
            root = target and copy_root(target, part, script)
            if root:
                found[path] = {"path": path, "part": part, "kind": "program", "type": "link", "target": target,
                               "root": root}
    return list(found.values())


def damaged_records():
    """A damaged links.json, and each damaged one a write set aside."""
    path = files.state_path(RECORD)
    return ([path] if files.is_damaged(path, is_record) else []) + files.set_aside_copies(path)


def record_problems():
    return [f"hub could not read {path}, its list of the links it made. It made the list again from the links that "
            "are still as hub makes them. Any other hub- link in your Claude Code folders stays, so check them, then "
            "delete the file." for path in damaged_records()]


def not_written():
    """A line for each link hub could not make or remove at the last apply."""
    try:
        data = files.read_json(files.state_path(NOT_WRITTEN), {})
    except ValueError:
        return []
    lines = data.get("lines") if isinstance(data, dict) else None
    return lines if isinstance(lines, list) else []


def keep_not_written(lines):
    """Keep the lines for the doctor, since the apply of a hook drops its lines."""
    if lines:
        files.write_json(files.state_path(NOT_WRITTEN), {"lines": lines})
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(files.state_path(NOT_WRITTEN))


def not_written_line(step, path, error):
    return (f"hub could not {step} {path} ({error.strerror or error}), so it went on without that. Make the folder "
            "writable, then say \"apply hub's settings\".")


def write_record(entries):
    files.set_aside_damaged(files.state_path(RECORD), is_record)
    files.write_json(files.state_path(RECORD), {"links": sorted(entries, key=lambda entry: entry["path"])})


def inside(path, folder):
    return bool(folder) and path.startswith(folder.rstrip(os.sep) + os.sep)


def file_sha(path):
    """The sha of a plain file's text, or None for a link, a folder, a missing or unreadable file."""
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    try:
        text = files.read_text(path)
    except (OSError, UnicodeDecodeError):
        return None
    return None if text is None else sha(text)


def link_on_the_way(folder, name):
    """Whether the file name inside folder, or a folder between them, is a link."""
    path = folder
    for part in name.split("/"):
        path = os.path.join(path, part)
        if os.path.islink(path):
            return True
    return False


def folder_file_sha(folder, name):
    """The sha of a plain file inside a folder of hub's, or None when it is not one or a link is on the way."""
    return None if link_on_the_way(folder, name) else file_sha(os.path.join(folder, name))


def is_own(entry):
    """Whether a recorded entry is still as hub left it.

    A link is hub's only when it still points at the recorded target, inside
    the recorded root, which is hub's install folder or its state folder. A
    file is hub's only when its text has the recorded sha. A folder is hub's
    when it is a real folder; inside it, only the files the record names with
    their sha are hub's.
    """
    path = entry["path"]
    if entry["type"] == "link":
        target = entry.get("target")
        if not os.path.islink(path) or not inside(target or "", entry.get("root")):
            return False
        return os.readlink(path) == target
    if os.path.islink(path):
        return False
    if entry["type"] == "file":
        return file_sha(path) is not None and file_sha(path) == entry.get("sha")
    return os.path.isdir(path) and isinstance(entry.get("files"), dict)


def bare(entry):
    return {key: value for key, value in entry.items() if key not in ("state", "before")}


def settle(entry):
    """The plain record entry a marked one stands for now, or None when nothing of hub's is there."""
    state, before = entry.get("state"), entry.get("before")
    if not state:
        return entry
    entry = bare(entry)
    if state == "removing":
        return entry if is_own(entry) else None
    if not os.path.lexists(entry["path"]):
        return before
    if entry["type"] == "folder":
        if os.path.islink(entry["path"]) or not os.path.isdir(entry["path"]):
            return None
        planned, known = entry.get("files") or {}, (before or {}).get("files") or {}
        found = {}
        for name in sorted(set(planned) | set(known)):
            actual = folder_file_sha(entry["path"], name)
            if actual is not None and actual in (planned.get(name), known.get(name)):
                found[name] = actual
        return dict(entry, files=found)
    return next((candidate for candidate in (entry, before) if candidate and is_own(candidate)), None)


def repair():
    """Settle every entry a stopped apply left marked, save the record, and return it."""
    entries = read_record()
    if not any("state" in entry for entry in entries):
        return entries
    settled = [entry for entry in map(settle, entries) if entry is not None]
    write_record(settled)
    return settled


def plan(entry, before):
    """The record line saved before a step makes or changes an entry."""
    record = {key: entry[key] for key in ("path", "part", "kind", "type")}
    record.update(target=entry["target"], root=link_root(entry))
    record["state"] = "planned"
    if before is not None:
        record["before"] = before
    return record


def remove_empty_folders(root, names):
    """Remove the folders under root that the named files sat in, deepest first, while they are empty."""
    folders = {root}
    for name in names:
        parent = os.path.dirname(os.path.join(root, name))
        while inside(parent, root):
            folders.add(parent)
            parent = os.path.dirname(parent)
    for folder in sorted(folders, key=len, reverse=True):
        try:
            os.rmdir(folder)
        except OSError:
            pass


def remove(entry, lines):
    """Remove an entry that is hub's. In a folder, only the recorded files that are unchanged go."""
    path = entry["path"]
    if entry["type"] != "folder":
        os.unlink(path)
        return
    recorded = entry.get("files") or {}
    for name, known in sorted(recorded.items()):
        if folder_file_sha(path, name) == known:
            os.unlink(os.path.join(path, name))
    remove_empty_folders(path, recorded)
    if os.path.lexists(path):
        lines.append(f"hub left {path} with the files hub did not make in it.")


def replace_link(path, target):
    """Point a link at target through a new link renamed over the old one, so the link itself is new."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = os.path.join(os.path.dirname(path), f".{PREFIX}{os.urandom(4).hex()}.tmp")
    os.symlink(target, temp)
    try:
        os.replace(temp, path)
    except OSError:
        os.unlink(temp)
        raise


def pin_deleted(lines):
    """Turn off, pinned, each part whose recorded agent or skill link the user deleted.

    It settles a stopped apply's marks first. So a link that hub was
    removing, or had not made yet, never counts as one the user deleted.
    Neither does a link of another settings folder, which waits for that
    folder's own apply (see reconcile).
    Returns the paths reconcile must leave alone this run. Before setup
    writes hub.json, a deleted link keeps its record and is not made again,
    and its part waits for setup's own apply. hub.json is how the tuner knows
    setup ran, so creating it here would skip setup.
    """
    entries, kept, gone = repair(), [], []
    for entry in entries:
        if entry["kind"] in PINNED_KINDS and not other_folder(entry) and not os.path.lexists(entry["path"]):
            gone.append(entry)
        else:
            kept.append(entry)
    if not gone:
        return set()
    path = files.user_settings_path()
    if not os.path.exists(path):
        return {entry["path"] for entry in gone}
    data = settings.read(path) or settings.empty()
    for entry in gone:
        stored = settings.entry(data, entry["part"])
        settings.put(data, entry["part"], "off", "user")
        history.add(entry["part"], "user", stored["value"] if stored else "on", "off", "user", "apply",
                    f"{entry['path']} was deleted")
        lines.append(f"{entry['path']} was deleted, so {entry['part']} is now off. "
                     f"Say \"turn on {entry['part']}\" to bring it back.")
    settings.write(path, data)
    write_record(kept)
    return set()


def user_agents(folder=None):
    """{plain name: path} of the user's own agents in a folder, by file stem and by name.

    The folder is ~/.claude/agents unless one is given.
    """
    folder = folder or os.path.join(claude_dir(), "agents")
    found = {}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return found
    for name in names:
        path = os.path.join(folder, name)
        if not name.endswith(".md") or name.startswith((PREFIX, ".")) or not os.path.isfile(path):
            continue
        found.setdefault(name[:-3], path)
        try:
            text = files.read_text(path) or ""
        except (OSError, UnicodeDecodeError):
            continue
        plain = build.front_matter(text).get("name")
        if plain:
            found.setdefault(plain, path)
    return found


def wanted(tree, resolved, lines):
    """The entries this apply should leave in place, and the offers. Builds the copies first."""
    claude = resolved["tools"]["claude_code"]["flags"]
    entries, offers, listing, found = [], [], {}, []
    clashes = user_agents()
    for part in tree.parts:
        folder = os.path.join(files.PARTS_DIR, part.id)
        if part.kind == "agent" and os.path.isfile(os.path.join(folder, "agent.md")):
            shipped = os.path.join(folder, "agent.md")
            text = files.read_text(shipped)
            if claude[part.id]["runs"]:
                link = agent_path(part.id)
                if part.id in clashes:
                    offers.append({"part": part.id, "path": clashes[part.id], "link": link})
                    found.append({"part": part.id, "tool": "claude_code", "path": clashes[part.id], "skipped": link})
                    lines.append(f"hub did not make {link}, because your agent {clashes[part.id]} has the "
                                 f"name {part.id} too. Say \"show hub's offers\" to switch.")
                else:
                    built, changed = build.build(text, part, claude, shipped)
                    entries.append(copy_entry("agent", part, link, shipped, built, changed))
                    listing[part.id] = listing_cost(built)
        if part.kind == "skill" and claude[part.id]["runs"] and os.path.isdir(os.path.join(folder, "skill")):
            shipped = os.path.join(folder, "skill")
            text = files.read_text(os.path.join(shipped, "SKILL.md")) or ""
            built, changed = build.build(text, part, claude, os.path.join(shipped, "SKILL.md"))
            others, others_changed = skill_files(shipped, claude)
            entry = copy_entry("skill", part, skill_path(part.id), shipped, built, changed or others_changed)
            if "built" in entry:
                entry["built_files"] = others
            entries.append(entry)
            listing[part.id] = listing_cost(built)
        if part.kind == "style" and claude[part.id]["runs"] and os.path.isfile(os.path.join(folder, "style.md")):
            shipped = os.path.join(folder, "style.md")
            built, changed = build.build(files.read_text(shipped) or "", part, claude, shipped)
            entries.append(copy_entry("style", part, style_path(), shipped, built, changed))
        if claude[part.id]["runs"]:
            for name, script in PROGRAMS.get(part.id, {}).items():
                entries.append(copy_entry("program", part, files.state_path(name), os.path.join(folder, script),
                                          None, False))
    files.write_json(files.state_path(CLASHES), {"clashes": found})
    return entries, offers, listing


def skill_files(shipped, flags):
    """({path in the skill: built text}, whether one dropped a section) for every .md file but SKILL.md."""
    built, dropped = {}, False
    for root, _folders, names in os.walk(shipped):
        for name in sorted(names):
            path = os.path.join(root, name)
            relative = os.path.relpath(path, shipped)
            if not name.endswith(".md") or relative == "SKILL.md":
                continue
            built[relative], changed = build.body_only(files.read_text(path) or "", flags, path)
            dropped = dropped or changed
    return built, dropped


def clashes():
    return files.read_state(CLASHES, {"clashes": []})["clashes"]


def listing_cost(text):
    """The characters a tool lists for an agent or skill: its name and description."""
    head = build.front_matter(text)
    return len(f"{head.get('name', '')}: {head.get('description', '')}")


def copy_entry(kind, part, path, shipped, built, changed):
    entry = {"path": path, "part": part.id, "kind": kind, "type": "link", "target": shipped}
    if changed:
        entry.update(target=built_path(kind, part.id), built=built, shipped=shipped)
    return entry


def filled_in_skill_files(entry):
    """{path in a built skill folder: its filled-in text}, for SKILL.md and each changed reference file."""
    return dict(entry.get("built_files") or {}, **{"SKILL.md": entry["built"]})


def write_built(entry):
    """Write a built copy, replacing whatever is in its place."""
    target = entry["target"]
    if entry["kind"] in ("agent", "style"):
        files.write_text(target, entry["built"])
        return
    if os.path.isdir(target):
        shutil.rmtree(target)
    shutil.copytree(entry["shipped"], target, symlinks=True)
    for relative, text in filled_in_skill_files(entry).items():
        path = os.path.join(target, relative)
        os.unlink(path)
        files.write_text(path, text)


def built_copy_matches(entry):
    """Whether a built copy already holds what write_built would write."""
    if entry["kind"] in ("agent", "style"):
        return files.read_text(entry["target"]) == entry["built"]
    return built_folder_matches(entry)


def folder_listing(root):
    """{path in the folder: ("link", its target) or ("file", its bytes)} for every file and link under root."""
    found = {}
    for folder, names, file_names in os.walk(root):
        for name in names + file_names:
            path = os.path.join(folder, name)
            relative = os.path.relpath(path, root)
            if os.path.islink(path):
                found[relative] = ("link", os.readlink(path))
            elif os.path.isfile(path):
                with open(path, "rb") as handle:
                    found[relative] = ("file", handle.read())
    return found


def built_folder_matches(entry):
    """Whether a built skill folder already holds what write_built would write."""
    target = entry["target"]
    if os.path.islink(target) or not os.path.isdir(target):
        return False
    wanted = folder_listing(entry["shipped"])
    for relative, text in filled_in_skill_files(entry).items():
        wanted[relative] = ("file", text.encode("utf-8"))
    return folder_listing(target) == wanted


def ask_for_skill_reload():
    """Leave the mark that makes the next Claude Code session start reload its skills."""
    files.write_text(files.state_path(RELOAD_SKILLS), "1\n")


def link_root(entry):
    """The folder a link's target must stay inside: hub's state folder for a built copy, else the install."""
    return files.state_dir() if "built" in entry else files.PLUGIN_ROOT


def put(entry):
    """Make one wanted link over nothing or over hub's own entry. Returns the record line, whether it changed,
    and the error when the link itself could not be written. A built copy that can not be written stops the apply,
    because the link may then point at half a copy."""
    path, record = entry["path"], {key: entry[key] for key in ("path", "part", "kind", "type")}
    rebuild = "built" in entry and not built_copy_matches(entry)
    relink = rebuild or not os.path.islink(path) or os.readlink(path) != entry["target"]
    # Written before the change, so an apply that stops halfway still asks for a reload.
    if relink and entry["kind"] == "skill":
        ask_for_skill_reload()
    if rebuild:
        write_built(entry)
    record.update(target=entry["target"], root=link_root(entry))
    if relink:
        try:
            replace_link(path, entry["target"])
        except OSError as error:
            return record, False, error
    return record, relink, None


def clear_stale_built(keep):
    """Remove each built copy that is not in keep, the targets of hub's links."""
    for kind in ("agents", "skills", "output-styles"):
        folder = files.state_path(os.path.join("built", kind))
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            if path not in keep:
                shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.unlink(path)


def reconcile(tree, resolved, lines, held=()):
    """Make every wanted link and copy, remove hub's own that are no longer wanted.

    The recorded paths in held stay as they are, with their record (see pin_deleted). So do the links of
    another settings folder while that folder is there.
    Returns the listing cost of each linked agent and skill.
    """
    entries, offers, listing = wanted(tree, resolved, lines)
    old = {entry["path"]: entry for entry in repair()}
    record, skills_changed, failed = [], False, []

    def save(*marked):
        write_record(record + list(old.values()) + list(marked))

    if any(entry["kind"] == "agent" for entry in entries):
        folder = os.path.join(claude_dir(), "agents")
        if not os.path.isdir(folder):
            with contextlib.suppress(OSError):  # each link below then names the folder hub can not write to
                os.makedirs(folder)
                files.write_json(files.state_path(AGENTS_FOLDER_MADE), {"made": folder})
    for entry in entries:
        path, before = entry["path"], old.pop(entry["path"], None)
        if before is not None and path in held:
            record.append(before)
            listing.pop(entry["part"], None)
            continue
        if before is None and os.path.lexists(path):
            lines.append(f"hub left {path} as it is, because it is not a file hub made.")
            listing.pop(entry["part"], None)
            continue
        if before is not None and os.path.lexists(path) and not is_own(before):
            lines.append(f"hub left {path} as it is, because it changed since hub made it.")
            listing.pop(entry["part"], None)
            continue
        save(plan(entry, before))
        made, changed, error = put(entry)
        if error is not None:
            # One folder hub can not write to must not stop the rest, and the guards least of all.
            failed.append(not_written_line("write", path, error))
            made = settle(plan(entry, before))
            if made is None or not os.path.lexists(path):
                listing.pop(entry["part"], None)
                save()
                continue
            made = dict(made, not_written_by=files.PLUGIN_ROOT)
        record.append(made)
        save()
        skills_changed = skills_changed or (changed and entry["kind"] == "skill")
    for path, entry in list(old.items()):
        elsewhere = other_folder(entry)
        if path in held or elsewhere:
            # Another folder's link stays for that folder's own apply, and drops out quietly once the folder is gone.
            # It goes into the record before clear_stale_built, which keeps the built copy it points at.
            if path in held or os.path.isdir(elsewhere):
                record.append(entry)
            del old[path]
            continue
        if is_own(entry):
            old[path] = dict(entry, state="removing")
            save()
            if entry["kind"] == "skill":
                ask_for_skill_reload()
                skills_changed = True
            try:
                remove(entry, lines)
            except OSError as error:
                failed.append(not_written_line("remove", path, error))
                record.append(dict(entry, not_written_by=files.PLUGIN_ROOT))
        elif os.path.lexists(path):
            lines.append(f"hub left {path} as it is, because it changed since hub made it.")
        del old[path]
        save()
    clear_stale_built({entry["target"] for entry in entries + record if entry.get("target")})
    write_record(record)
    keep_not_written(failed)
    lines += failed
    files.write_json(files.state_path(OFFERS), {"offers": offers})
    # Written again at the end, in case a session that started during this apply already took the first mark.
    if skills_changed:
        ask_for_skill_reload()
    return listing


def offers():
    return files.read_state(OFFERS, {"offers": []})["offers"]


def held_path(source):
    folder = files.state_path(os.path.join("held", "agents"))
    base, extension = os.path.splitext(os.path.basename(source))
    path, number = os.path.join(folder, base + extension), 1
    while os.path.lexists(path):
        path, number = os.path.join(folder, f"{base}-{number}{extension}"), number + 1
    return path


def take(part_id, door=history.STEP_DOOR):
    """Move the user's agent of the same name to the held folder, so hub's link can be made."""
    offer = next((offer for offer in offers() if offer["part"] == part_id), None)
    if offer is None:
        raise LinkError(f"there is no offer for {part_id}. Say \"show hub's offers\" to list them.")
    source = offer["path"]
    if not os.path.lexists(source):
        raise LinkError(f"{source} is gone, so there is nothing to hold. Say \"apply hub's settings\".")
    target = held_path(source)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(source, target)
    return history.add_action("take_offer", door, part=part_id, source=source, held=target)


def undo_take(line):
    """Move a held file back where it was."""
    # An earlier hub held the file in its old state folder, which has moved since.
    source, target = line["source"], files.moved_state_path(line["held"])
    if os.path.lexists(source):
        raise LinkError(f"{source} exists again, so hub can not move {target} back. Move it by hand.")
    if not os.path.lexists(target):
        raise LinkError(f"{target} is gone, so there is nothing to move back.")
    os.makedirs(os.path.dirname(source), exist_ok=True)
    shutil.move(target, source)

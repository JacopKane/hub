"""Apply the run rule and write resolved.json, one section per tool.

A flag runs only when it, every parent and every need are on, in a tool that
runs it. A list or text flag counts as on when it is not empty. A behavior
under a mode part takes off, on or a mode, and the part's mode caps it, so
on follows the part. Relevance only hides a flag, it never turns it off.

A project file comes with every clone, and so does a local file that git
tracks, so neither may lower a privacy flag: its value is skipped when it is
weaker than the scopes below it. A guarded
list, such as the private words, adds up over every scope. A list whose items
loosen a guard adds up too, but only over the user's own files.
The flags in USER_ONLY are read from the user's file alone. Even an untracked
local file sits inside the repo, where a chat or a download can write it.

Apply also keeps seen.json. A part that starts on runs in every hub that
updates, unless the user turned it off, and apply drops an open offer for
it. A new part that starts off goes to offers.json and stays off. A new
behavior of a part that is on takes its default. It goes to
update-summary.json, as a new part that starts on does. So does a part or a
switch that runs or stops because the update moved its default.

Each apply reads the resolved.json of the one before it and the history. That
tells which "off" an earlier hub left out of the settings file, so apply
stores it (see keep_earlier_offs).
"""
import calendar
import os
import time

from . import conditions, files, history, settings, slots, tree as tree_module

PATH_FLAGS = {"core.private_words_files"}
# Read only from the user's own file. A local file sits inside the repo, where a chat can write it, so it does not count.
USER_ONLY = {"own_repos", "own_repos.repos",
             # where copies of the user's memory notes and ledgers go, and which files go with them
             "notes_folder", "notes_folder.folder", "notes_folder.files", "notes_folder.leave_out",
             "notes_folder.rules", "notes_folder.skills", "notes_folder.ledgers", "notes_folder.memory"}
RESOLVED = "resolved.json"
LAST_CHANGE = "last_change"  # in resolved.json, the id of the last change that apply saw
GATES_FAMILY = "gates"  # parts that check a call; they run after every other part


TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def epoch():
    """Seconds since 1970 in UTC. Tests fix the clock with HUB_TEST_NOW, an ISO UTC time."""
    fixed = os.environ.get("HUB_TEST_NOW")
    if fixed:
        return calendar.timegm(time.strptime(fixed, TIME_FORMAT))
    return time.time()


def now():
    return time.strftime(TIME_FORMAT, time.gmtime(epoch()))


def seconds(stamp):
    """An ISO UTC time from now() as seconds since 1970."""
    return calendar.timegm(time.strptime(stamp, TIME_FORMAT))


def load_profile():
    """The profile as conditions read it, with this machine's facts on top (profile.view)."""
    from . import profile
    return profile.view(profile.read())


def facts_for(tool, profile):
    repos = profile.get("repos")
    with_remote = None
    if isinstance(repos, dict):
        with_remote = sum(1 for repo in repos.values() if isinstance(repo, dict) and repo.get("remote"))
    return {"tool": tool, "mods_run": tool == "claude_code", "claude_code_version": None,
            "repos_with_remote": with_remote}


def default_value(node, profile, facts):
    if node.default_expr is not None:
        return conditions.evaluate(node.default_expr, profile, facts)
    if "default" in node.data:
        return node.data["default"]
    return {"list": [], "text": "", "number": 0}.get(node.type, "on" if node.parent else "off")


def is_on(node, value):
    if node.type in ("list", "text"):
        return bool(value)
    if node.type == "number":
        return value is not None
    return value not in ("off", None, False)


def strength(node, value):
    """How strict a value of a guarded flag is, or None when values do not compare."""
    if value in ("off", None, False):
        return 0
    if node.type == "mode":
        return node.values.index(value) if value in node.values else None
    if node.type == "switch":
        owner = node.mode_owner
        if owner is None or value == "on":
            return len(owner.values) if owner else 1  # on follows the part, so it is the strictest
        return owner.values.index(value) if value in owner.values else None
    return None


def lowers(node, new, old):
    """Whether new is a weaker setting than old for a privacy flag."""
    if node.privacy == "loosens":
        if node.type == "list":
            return any(item not in old for item in new)
        return new != "off" and old == "off"
    if node.privacy != "guard" or new == old:
        return False
    new_strength, old_strength = strength(node, new), strength(node, old)
    if new_strength is None or old_strength is None:
        return True  # a change that can not be compared counts as weaker
    return new_strength < old_strength


def merged(old, new):
    old = old if isinstance(old, list) else []
    return old + [item for item in (new if isinstance(new, list) else []) if item not in old]


def effective(node, value, values):
    """The value after the part's mode caps it."""
    owner = node.mode_owner
    if owner is None or node.type != "switch":
        return value
    cap = values.get(owner.id)
    if value == "off" or cap in ("off", None):
        return "off"
    if value == "on":
        return cap
    ladder = owner.values
    if value in ladder and cap in ladder:
        return ladder[min(ladder.index(value), ladder.index(cap))]
    return value


def signature(extra_paths=()):
    paths = tree_module.manifest_paths(files.PARTS_DIR)
    paths += [files.user_settings_path(), files.profile_path(), *extra_paths]
    return {"plugin": files.PLUGIN_ROOT, "files": {path: files.stamp(path) for path in paths}}


def resolve(tree, layer_list, profile, offers=()):
    """Resolve every flag for every tool. Returns {tool: {flag id: record}}."""
    result = {}
    shared = {name for name, path, _data in layer_list if settings.shared(name, path)}
    for tool in tree_module.TOOLS:
        facts = facts_for(tool, profile)
        values, records = {}, {}
        for node in tree.nodes.values():
            if node.parent is None and node.id in offers and not starts_on(tree, node.id):
                value, by, scope = "off", "offer", "shipped"
            else:
                value, by, scope = default_value(node, profile, facts), "default", "shipped"
            for name, _path, data in layer_list:
                stored = settings.entry(data, node.id)
                if stored is None or (node.id in USER_ONLY and name != "user"):
                    continue
                if node.type == "list" and node.privacy == "loosens" and name in shared:
                    continue
                if node.type == "list" and node.privacy != "none":
                    value = merged(value, stored["value"])
                elif name in shared and lowers(node, stored["value"], value):
                    continue
                else:
                    value = stored["value"]
                by, scope = stored.get("by", "user"), name
            if node.id in PATH_FLAGS and isinstance(value, list):
                value = [os.path.expanduser(path) for path in value]
            relevant, hidden_because = True, None
            if node.relevant_expr is not None and not conditions.evaluate(node.relevant_expr, profile, facts):
                relevant, hidden_because = False, f"{node.id}: {node.data['relevant_if']} is false"
            parent = records.get(node.parent.id) if node.parent else None
            if parent and not parent["relevant"]:
                relevant, hidden_because = False, parent["hidden_because"]
            values[node.id] = effective(node, value, values)
            records[node.id] = {"value": values[node.id], "set": value, "by": by, "scope": scope,
                                "relevant": relevant, "hidden_because": hidden_because}
        runs_cache = {}

        def runs(flag_id, visiting=()):
            if flag_id in runs_cache:
                return runs_cache[flag_id]
            if flag_id in visiting:
                return False
            node = tree.nodes[flag_id]
            path = visiting + (flag_id,)
            answer = (tool in node.runs_in and is_on(node, values[flag_id])
                      and (node.parent is None or runs(node.parent.id, path))
                      and all(runs(need, path) for need in node.needs)
                      and (not node.needs_any or any(runs(need, path) for need in node.needs_any)))
            runs_cache[flag_id] = answer
            return answer

        for flag_id, record in records.items():
            record["runs"] = runs(flag_id)
        handlers = {}
        # The gates run last, so they check a call after every part that may rewrite it.
        for part in sorted(tree.parts, key=lambda part: part.family == GATES_FAMILY):
            if not records[part.id]["runs"]:
                continue
            for event, spec in part.handlers.items():
                if not tree_module.handler_runs_in(spec, tool):
                    continue
                # A handler can need flags its part does not, such as a child option that must be filled in.
                if not all(runs(need) for need in spec.get("needs", [])):
                    continue
                entry = {"part": part.id, "tools": spec.get("tools", [])}
                if spec.get("coordinator_chat") is True:  # apply reads it for the markers
                    entry["coordinator_chat"] = True
                if part.data.get("in_private_chat") == tree_module.IN_PRIVATE_CHAT:  # dispatch runs only these there
                    entry["in_private_chat"] = tree_module.IN_PRIVATE_CHAT
                handlers.setdefault(event, []).append(entry)
        result[tool] = {"flags": records, "handlers": handlers}
    return result


def starts_on(tree, part_id):
    """Whether a part starts on for everyone who did not turn it off, so hub never offers it as new."""
    return part_id in tree.nodes and tree.nodes[part_id].data.get("default") == "on"


def new_offers(tree, seen, offered):
    """Ids of the parts an apply offers now: new since seen.json, not offered yet, not beta and off by default."""
    if seen is None:
        return []
    return [part.id for part in tree.parts
            if part.id not in seen["parts"] and part.id not in offered and tree.nodes[part.id].stage != tree_module.BETA
            and not starts_on(tree, part.id)]


def in_memory(cwd=None):
    """{tool: {"flags", "handlers"}} for a working folder, as current() gives them, without applying hub.

    It reads the settings of every scope, the profile and the offers, and
    writes no state file and no link. Reading the user's settings still moves
    their folder from its old name (files.config_dir), as every hub step does.
    """
    tree = tree_module.load(files.PARTS_DIR)
    recorded = {offer["id"] for offer in files.read_state("offers.json", {"offers": []})["offers"]}
    offered = recorded | set(new_offers(tree, files.read_state("seen.json"), recorded))
    return resolve(tree, settings.layers(cwd), load_profile(), offered)


def flags_before(previous):
    """The Claude Code flags in the resolved.json of the apply before this one, or {} when there is none."""
    tools = (previous or {}).get("tools") or {}
    return (tools.get("claude_code") or {}).get("flags") or {}


def had_default(record):
    """Whether no settings file set the flag. A part that waited in an offer counts too."""
    return record["by"] in ("default", "offer")


def unseen_changes(changes, previous):
    """The ids of the changes that came after the apply before this one.

    resolved.json names the last change that apply saw, since two changes in one second have the same time.
    The time decides only when an earlier hub wrote no name there, or the history has lost that line.
    """
    previous = previous or {}
    ids = [line.get("id") for line in changes]
    if LAST_CHANGE in previous and previous[LAST_CHANGE] in (None, *ids):
        last = previous[LAST_CHANGE]
        return set(ids if last is None else ids[ids.index(last) + 1:])
    built = previous.get("built") or ""
    return {line.get("id") for line in changes if (line.get("time") or "") > built}


def left_out(line, previous, unseen):
    """Whether an "off" in the history that no settings file holds was left out by an earlier hub.

    Otherwise the user took it out of the file by hand, and it stays out. The apply before this one tells:

    - it knew no such flag, or resolved.json is missing, so the history is all there is;
    - it had the flag off by its default, and the default moved since;
    - it ran before the change (unseen holds its id), which a chat on the earlier copy then made. That copy
      drops the entry that was there, so this counts for a flag that was off already too.
    """
    record = flags_before(previous).get(line["flag"])
    if record is None or (record["set"] == "off" and had_default(record)):
        return True
    return line.get("id") in unseen


def keep_earlier_offs(tree, previous, profile, changes):
    """Store each "off" that an earlier hub left out of a settings file, for a flag whose default is no longer off.

    That hub does not store an "off" from Claude, setup or the tuner when it equals its own default, and only
    the history keeps it. A chat that was open before the update still runs that hub, so each apply looks.
    An entry the user took out by hand does not come back while resolved.json is there and the default stays
    (see left_out). Each scope has its own newest line and its own file. A user file that is gone stays gone.

    Returns [flag, scope, repo] of each "off" that waits, because the repo is missing, or its file is not there,
    as on another branch, or hub can not read or write it. resolved.json keeps that list, so a later apply
    stores the "off" once the file is back.
    """
    facts = facts_for("claude_code", profile)
    waited, waiting = (previous or {}).get("waiting_offs") or [], []
    unseen = unseen_changes(changes, previous)
    newest = {(line["flag"], line.get("scope", "user"), line.get("repo")): line
              for line in changes if line.get("flag") in tree.nodes}
    for (flag_id, scope, repo), line in newest.items():
        change = [flag_id, scope, repo]
        if line.get("new") != "off" or default_value(tree.nodes[flag_id], profile, facts) == "off" \
                or not (change in waited or left_out(line, previous, unseen)):
            continue
        if scope != "user" and not os.path.exists(os.path.join(repo or "", ".git")):
            waiting.append(change)
            continue
        path = settings.scope_path(scope, repo=repo)
        try:
            data = settings.read(path)
            if data is None:
                if scope != "user":
                    waiting.append(change)
                continue
            if settings.entry(data, flag_id) is not None:
                continue
            if tree.nodes[flag_id].privacy != "none" and settings.shared(scope, path):
                continue  # a shared file can not lower a privacy flag, so an "off" there would do nothing
            settings.put(data, flag_id, "off", line.get("by", "user"))
            settings.write(path, data)
        except (settings.SettingsError, OSError):
            if scope == "user":
                raise
            waiting.append(change)  # one repo with a broken or read-only file does not stop the apply of the hub
    return waiting


def is_update(previous, sig):
    """Whether a manifest or the plugin copy changed since the last apply.

    An older copy that may not build clears the signature (see apply.mark_stale). Then nothing tells what
    changed, so it counts as no update. A missing line is better than a false one.
    """
    old = previous.get("signature")
    if old is None:
        return False
    return old["plugin"] != sig["plugin"] or any(
        old["files"].get(path) != sig["files"][path] for path in tree_module.manifest_paths(files.PARTS_DIR))


def switched_by_update(tree, previous, sig, flags):
    """Ids of the parts and switches that run now and did not before, or stopped, because of an update.

    One that a settings file sets is left out, since its value did not change. So is a switch that only
    followed its part.
    """
    before = flags_before(previous)
    if not before or not is_update(previous, sig):
        return []
    return [flag_id for flag_id, node in tree.nodes.items()
            if flag_id in before and before[flag_id]["runs"] != flags[flag_id]["runs"]
            and had_default(before[flag_id]) and had_default(flags[flag_id])
            and (node.parent is None or before[flag_id]["set"] != flags[flag_id]["set"])]


def texts(tree):
    return {node.id: os.path.join(files.PARTS_DIR, node.part.id, node.text)
            for node in tree.nodes.values() if node.text}


def apply(tree=None, write=True):
    """Resolve the user scope and write the state files. Returns the resolved data.

    With write=False the caller writes resolved.json itself, after the files
    built from it, so a hook that finds resolved.json fresh never reads a
    half-built set.
    """
    tree = tree or tree_module.load(files.PARTS_DIR)
    seen = files.read_state("seen.json")
    offers = files.read_state("offers.json", {"offers": []})
    previous, profile = files.read_state(RESOLVED), load_profile()
    changes = history.lines()  # read once, so a change another chat makes during this apply is not marked as seen
    waiting_offs = keep_earlier_offs(tree, previous, profile, changes)
    user = [(scope, path, data) for scope, path, data in settings.layers() if scope == "user"]
    stored = {flag_id for flag_id in tree.nodes for _scope, _path, data in user
              if settings.entry(data, flag_id) is not None}
    # A part that starts on needs no offer, unless a stored value keeps it off, as after the tuner turned it off.
    # An offer for a part that no longer ships is dropped too, since its Turn on button would fail.
    offers = {"offers": [offer for offer in offers["offers"] if offer["id"] in tree.nodes
                         and (offer["id"] in stored or not starts_on(tree, offer["id"]))]}
    summary = files.read_state("update-summary.json", {"changes": []})
    part_ids = [part.id for part in tree.parts]
    child_ids = [node.id for node in tree.nodes.values() if node.parent is not None]
    new_flags = []
    if seen is not None:
        offered = {offer["id"] for offer in offers["offers"]}
        offers["offers"] += [{"id": part_id, "since": now(), "does": tree.nodes[part_id].does}
                             for part_id in new_offers(tree, seen, offered)]
        new_flags = [part_id for part_id in part_ids if part_id not in seen["parts"] and starts_on(tree, part_id)]
        new_flags += [flag_id for flag_id in child_ids
                      if flag_id not in seen["nodes"] and tree.nodes[flag_id].part.id in seen["parts"]]
    offer_ids = {offer["id"] for offer in offers["offers"]}
    sig = signature()
    resolved = resolve(tree, user, profile, offer_ids)
    # The user files the start text reads are stamped too, before slots.write reads them, so an edit
    # made after this point is seen at the next start.
    watched = sorted({path for tool in resolved for path in slots.watched(tree, resolved[tool]["flags"])})
    sig = dict(sig, files={**sig["files"], **{path: files.stamp(path) for path in watched}})
    listed = {change["id"] for change in summary["changes"]}
    for flag_id in new_flags:
        record = resolved["claude_code"]["flags"][flag_id]
        if record["runs"] and flag_id not in listed:
            summary["changes"].append({"id": flag_id, "value": record["value"], "since": now()})
    for flag_id in switched_by_update(tree, previous, sig, resolved["claude_code"]["flags"]):
        record = resolved["claude_code"]["flags"][flag_id]
        summary["changes"] = [change for change in summary["changes"] if change["id"] != flag_id]
        summary["changes"].append({"id": flag_id, "value": record["value"] if record["runs"] else "off",
                                   "since": now(), "switched": True})
    data = {"version": 1, "built": now(), "signature": sig, "watched": watched, "texts": texts(tree),
            "tools": resolved, "waiting_offs": waiting_offs,
            LAST_CHANGE: changes[-1].get("id") if changes else None}
    if write:
        files.write_json(files.state_path(RESOLVED), data)
    files.write_json(files.state_path("offers.json"), offers)
    files.write_json(files.state_path("update-summary.json"), summary)
    files.write_json(files.state_path("seen.json"),
                     {"parts": sorted(set(part_ids) | set((seen or {}).get("parts", []))),
                      "nodes": sorted(set(child_ids) | set((seen or {}).get("nodes", [])))})
    return data


def current(cwd=None, session=None):
    """The resolved data for a working folder.

    It reads resolved.json, and applies again first when that file is missing
    or older than a settings file or a manifest, or a recorded link is gone
    (see apply.ensure_fresh). A repo with its own .hub/ files is resolved in
    memory with those scopes on top.
    """
    from .apply import ensure_fresh  # apply imports this module
    data = ensure_fresh(session)
    repo = settings.find_repo(cwd)
    if repo is None:
        return data
    layer_list = settings.layers(cwd)
    if not any(scope != "user" for scope, _path, _data in layer_list):
        return data
    tree = tree_module.load(files.PARTS_DIR)
    offers = {offer["id"] for offer in files.read_state("offers.json", {"offers": []})["offers"]}
    return dict(data, tools=resolve(tree, layer_list, load_profile(), offers))

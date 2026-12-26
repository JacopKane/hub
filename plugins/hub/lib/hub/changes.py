"""Set a flag in one scope, and undo the last change. Every door calls these.

A value set by the user is pinned: it stays in the file even when it equals
the default, and setup and the tuner leave it alone. hub sets who made a change from where it runs,
never from what the caller says: a change inside a tool call is set by the
model, and it is never a pin. A value from setup, the tuner or the model that
equals the default is dropped, except an "off", which is always stored.

Setup and the tuner leave a protected flag (see protect.py) and a value the
user set by hand alone, and never turn on what a chat turned off. The user
and a command the model runs may change any flag, except that a file a clone
brings can not lower a privacy flag.
"""
import contextlib
import copy
import json
import os

from . import apply, bug_reminder, clock, files, history, links, protect, resolve, self_update, settings, tree as tree_module


class ChangeError(ValueError):
    pass


# set_flag's expected value when any value may be overwritten.
ANY = object()
CHANGED_SINCE = "{change} can not be undone, because {flag} changed since. It is {value} now. Set it again by name."
REPO_FILE_WINS = "In this repo {flag} is still {value}, because {path} sets it, and that file wins over {under}."
OWN_REPOS_LIST = "own_repos.repos"  # a chat adds a repo to it only with the user's words (parts/own_repos/handler.py)


def own_repos_check(tree, old, value, place):
    """Refuse a chat's change of the own repos list that adds a repo the user did not ask for."""
    from . import user_words  # only this list needs the part's own check

    def part_runs():
        return resolved_files(tree, place)["claude_code"]["flags"]["own_repos"]["runs"]

    reason = user_words.part_module("own_repos").refusal(old, value, part_runs)
    if reason is not None:
        raise ChangeError(reason)


def settings_path(scope, repo):
    return files.user_settings_path() if scope == "user" else settings.scope_path(scope, repo=repo)


def scope_value(node, data):
    """The value a flag holds in one scope's file: its entry there, else its default."""
    stored = settings.entry(data, node.id)
    if stored is not None:
        return stored["value"]
    profile = resolve.load_profile()
    return resolve.default_value(node, profile, resolve.facts_for("claude_code", profile))


def holds(tree, line):
    """True when a history line's flag still holds the value that line set, in the line's scope."""
    node = tree.get(line["flag"])
    if node is None:
        return False
    scope = line.get("scope", "user")
    if scope != "user" and not os.path.exists(os.path.join(line.get("repo") or "", ".git")):
        return False
    data = settings.read(settings_path(scope, line.get("repo"))) or settings.empty()
    return scope_value(node, data) == line["new"]


def repo_for(scope, cwd, repo=None):
    """The repo a project or local value goes into, or None for the user scope."""
    if scope == "user":
        return None
    if repo is not None:
        if not os.path.exists(os.path.join(repo, ".git")):
            raise ChangeError(f"{repo} is no longer a git repo, so its {scope} value can not change")
        return repo
    found = settings.find_repo(cwd)
    if found is None:
        raise ChangeError(f"--scope {scope} needs a git repo, and {cwd} is not in one. "
                          "Run it inside the repo, or use --scope user.")
    return found


# Options that hold quiet hours. A text hub can not read would leave them off without a word.
HOURS_OPTIONS = ("quiet_hours",)


def check_value(node, value):
    if node.type == "list":
        if not isinstance(value, list):
            raise ChangeError(f"{node.id} takes a list")
        return value
    if node.type == "number":
        try:
            number = float(value) if "." in str(value) else int(value)
        except ValueError:
            raise ChangeError(f"{node.id} takes a number") from None
        bounds = node.data.get("range")
        if bounds and not bounds[0] <= number <= bounds[1]:
            raise ChangeError(f"{node.id} takes a number from {bounds[0]} to {bounds[1]}")
        return number
    if node.type == "text":
        if node.name in HOURS_OPTIONS and str(value).strip() and clock.hours_window(str(value)) is None:
            raise ChangeError(f"{node.id} takes hours in 24-hour time such as 22:00-07:00, or an empty text for none")
        return str(value)
    if value not in node.allowed_values():
        raise ChangeError(f"{node.id} takes one of {', '.join(node.allowed_values())}")
    return value


def on_value(node):
    """What `on` means for a node: on for a switch, the default mode for a mode part."""
    if node.type == "mode":
        default = node.data.get("default")
        return default if default in node.values and default != "off" else next(v for v in node.values if v != "off")
    if node.type in ("switch", "choice"):
        return "on" if "on" in node.allowed_values() else node.values[0]
    raise ChangeError(f"{node.id} is a {node.type}, so set it with a value")


# Options that name a model. A release can move their default to a newer model.
MODEL_CHOICES = ("model",)


def drops_default(node, value, by):
    """Whether a value equal to the default leaves the file instead of being stored.

    The user's own values are always stored, as pins. So is every "off" and a
    model the user asked Claude for, so a release that moves the default does
    not move them. So is self_update's "on", because it stands over the user's
    opt-out variables. Any other value stays only when it differs from the
    default.
    """
    if by == "user" or value == "off":
        return False
    return not (by == "model" and (node.name in MODEL_CHOICES or node.id == self_update.PART))


def planned(data, node, value, by):
    """A copy of one scope's data with the change in it, as set_flag writes it."""
    changed = copy.deepcopy(data)
    profile = resolve.load_profile()
    default = resolve.default_value(node, profile, resolve.facts_for("claude_code", profile))
    if drops_default(node, value, by) and value == default:
        settings.drop(changed, node.id)
    else:
        settings.put(changed, node.id, value, by)
    return changed


def resolved_files(tree, place):
    """What each tool runs with, read straight from the settings files. It takes no lock and applies nothing."""
    offers = {offer["id"] for offer in files.read_state("offers.json", {"offers": []})["offers"]}
    return resolve.resolve(tree, settings.layers(place), resolve.load_profile(), offers)


def weakened(tree, node, value, by, scope, path, place):
    """The flag a change weakens, or None.

    It is the flag itself when the flag is protected and the change lowers it,
    either in its own scope or in what a tool runs with all scopes applied. It
    can also be another flag that runs now and would stop, such as a gate
    part's check when the part is turned off while the check runs. That
    other flag counts when it is protected, or when the user set it by hand
    and setup or the tuner makes the change. A privacy option that loosens a
    check does not count, because stopping it makes the check stricter.
    """
    data = settings.read(path) or settings.empty()
    protected = protect.is_protected(node)
    if protected and protect.lowers(node, value, scope_value(node, data)):
        return node.id
    before = settings.layers(place)
    changed = planned(data, node, value, by)
    after = [(name, layer_path, changed if name == scope else layer_data) for name, layer_path, layer_data in before]
    if not any(name == scope for name, _path, _data in before):
        after.append((scope, path, changed))
        after.sort(key=lambda layer: settings.SCOPES.index(layer[0]))
    profile = resolve.load_profile()
    offers = {offer["id"] for offer in files.read_state("offers.json", {"offers": []})["offers"]}
    old, new = resolve.resolve(tree, before, profile, offers), resolve.resolve(tree, after, profile, offers)
    if protected and any(protect.lowers(node, new[tool]["flags"][node.id]["set"], old[tool]["flags"][node.id]["set"])
                         for tool in old):
        return node.id
    for tool in old:
        for flag_id, record in old[tool]["flags"].items():
            other = tree.nodes[flag_id]
            if flag_id == node.id or not record["runs"] or new[tool]["flags"][flag_id]["runs"]:
                continue
            set_by_hand = record["by"] == "user" and by != "user"
            if set_by_hand or (protect.is_protected(other) and other.privacy != "loosens"):
                return flag_id
    return None


def pinned_elsewhere(flag_id, scope, place):
    """Whether the user set the flag by hand in another scope that applies here."""
    for name, _path, data in settings.layers(place):
        stored = settings.entry(data, flag_id)
        if name != scope and stored is not None and stored.get("by", "user") == "user":
            return True
    return False


def is_users_off(stored):
    """Whether a stored entry, or a resolved record with its set value, is an off from the user or from a chat."""
    return stored is not None and stored.get("set", stored.get("value")) == "off" \
        and stored.get("by", "user") in ("user", "model")


GO, SKIP = "go", "skip"
# The setters that leave a protected flag and a value the user set by hand alone.
AUTOMATIC = ("setup", "tuner")


def taken_back(flag_id, value):
    """Whether the newest change of the flag is the user's or a chat's, and set another value than this one.

    An "on" a chat sets is not stored when it is the default, so only the history tells. Setup and the tuner ask
    this before they propose a change that nobody picked, and again right before they make it, because the user can
    change the flag while the answer is open.
    """
    every = [line for line in history.lines() if line.get("flag") == flag_id and line.get("scope", "user") == "user"]
    return bool(every) and every[-1].get("by") not in AUTOMATIC and every[-1].get("new") != value


def repo_file_note(tree, node, value, scope, place):
    """The line that names the repo file which wins over the value just set in a lower scope, or None."""
    record = resolved_files(tree, place)["claude_code"]["flags"][node.id]
    if record["scope"] not in settings.SCOPES[settings.SCOPES.index(scope) + 1:] or record["set"] == value \
            or (node.type == "list" and node.privacy != "none"):  # such a list adds up, so no file wins
        return None
    return REPO_FILE_WINS.format(flag=node.id, value=history.value_text(record["set"]),
                                 path=settings.scope_path(record["scope"], place),
                                 under="your own settings" if scope == "user" else "the project file")


def check_change(tree, node, value, by, scope, path, place, resolved_tools):
    """Whether a change may be written. Returns GO, or SKIP when setup or the tuner leaves the flag alone.
    Raises ChangeError for a refusal.

    resolved_tools gives what each tool runs with now. It is called only for a privacy flag in a shared file.
    """
    flag_id = node.id
    if node.privacy != "none" and settings.shared(scope, path):
        below = resolved_tools()["claude_code"]["flags"][flag_id]["set"]
        if resolve.lowers(node, value, below):
            if scope == "project":
                raise ChangeError(f"{flag_id} is a privacy flag, so a project file can not lower it. "
                                  "Use --scope local or --scope user.")
            raise ChangeError(f"{flag_id} is a privacy flag, and git tracks {path}. A tracked file is shared "
                              "like a project file, so it can not lower that flag. Use --scope user, or stop "
                              "tracking the file with git rm --cached.")
    if by not in AUTOMATIC:
        return GO
    if weakened(tree, node, value, by, scope, path, place) is not None or pinned_elsewhere(flag_id, scope, place):
        return SKIP
    if resolve.is_on(node, value) and any(is_users_off(settings.entry(data, flag_id))
                                          for _scope, _path, data in settings.layers(place)):
        return SKIP
    return GO


def set_flag(flag_id, value, by="user", scope="user", door=history.STEP_DOOR, cwd=None, reason="", undoes=None,
             repo=None, notes=None, expected=ANY, ordered=False, bug=""):
    """Write one value and apply. Returns the history line, or None when nothing changed.

    A project or local value needs a git repo: the one given, or else the one
    that holds cwd. The lines apply prints go into notes, when it is a list.
    When expected is given, the scope must still hold that value under the
    lock. Otherwise nothing is written. ordered is whether the user has just
    named this flag and value, which an undo or a pin does not.
    bug is what went wrong, when that is why the user switches the flag off (see bug_reminder.py).
    self_update has one value for all projects. So an off for one project is
    an off for all, and an on for one project is refused.
    """
    tree = tree_module.load(files.PARTS_DIR)
    node = tree.get(flag_id)
    if node is None:
        raise ChangeError(f"no flag named {flag_id!r}")
    value = check_value(node, value)
    if by == "user" and files.in_tool_call():
        by = "model"
    cwd = cwd or os.getcwd()
    turned_off = flag_id if ordered and not resolve.is_on(node, value) else None
    ordered = ordered and resolve.is_on(node, value)
    bug = bug_reminder.cleaned(bug) if bug else ""
    all_projects = flag_id == self_update.PART and scope != "user"
    if all_projects:
        if resolve.is_on(node, value):
            raise ChangeError(self_update.ONE_PROJECT_LINE)
        scope, repo = "user", None
    repo = repo_for(scope, cwd, repo)
    path = settings_path(scope, repo)
    place = repo or cwd
    if check_change(tree, node, value, by, scope, path, place, lambda: resolve.current(repo)["tools"]) == SKIP:
        return None
    with files.locked():
        # The same checks again under the lock, so a file written after the first checks is seen.
        # resolve.current takes this lock to apply, so the files are resolved here directly.
        if check_change(tree, node, value, by, scope, path, place, lambda: resolved_files(tree, place)) == SKIP:
            return None
        data = settings.read(path) or settings.empty()
        stored = settings.entry(data, flag_id)
        if by in AUTOMATIC and stored is not None and (stored.get("by", "user") == "user" or is_users_off(stored)):
            return None  # an off a chat set keeps its setter too, or a later setup could turn it on
        profile = resolve.load_profile()
        default = resolve.default_value(node, profile, resolve.facts_for("claude_code", profile))
        old = stored["value"] if stored is not None else default
        if expected is not ANY and old != expected:
            raise ChangeError(CHANGED_SINCE.format(change=undoes or flag_id, flag=flag_id,
                                                   value=json.dumps(old, ensure_ascii=False)))
        if flag_id == OWN_REPOS_LIST and by == "model":
            own_repos_check(tree, old, value, place)
        if ordered and flag_id == self_update.PART:
            off_reason = self_update.off_before_order(stored is not None)
            if off_reason is not None:
                old, reason = "off", off_reason  # so undo turns updates off again
        settings.layers()  # the apply below reads these files too, so a broken one stops the change before any write
        if drops_default(node, value, by) and value == default:
            settings.drop(data, flag_id)
        else:
            settings.put(data, flag_id, value, by)
        settings.write(path, data)
        line = history.add(flag_id, scope, old, value, by, door, bug or reason, undoes, repo,
                           bug_version=(bug_reminder.own_version() or "unknown") if bug else None)
        acted_on(flag_id)
        # Setup reads the lines too, but its change of one flag is no answer about another part.
        lines = apply.run(tree, ordered=flag_id if ordered else None, answered=notes is not None and by != "setup",
                          turned_off=turned_off)
    if notes is not None:
        notes.extend([self_update.ALL_PROJECTS_LINE, *lines] if all_projects else lines)
        with contextlib.suppress(settings.SettingsError):  # the change is made, so a broken repo file only costs the note
            note = repo_file_note(tree, node, value, scope, place)
            notes.extend([note] if note else [])
    return line


def acted_on(flag_id):
    """A change to a flag answers its open offer and its update line, so both leave the strip."""
    offers_path, summary_path = files.state_path("offers.json"), files.state_path("update-summary.json")
    offers = files.read_state("offers.json")
    if offers and any(offer["id"] == flag_id for offer in offers.get("offers", [])):
        files.write_json(offers_path, {"offers": [offer for offer in offers["offers"] if offer["id"] != flag_id]})
    summary = files.read_state("update-summary.json")
    if summary and any(change["id"] == flag_id for change in summary.get("changes", [])):
        files.write_json(summary_path, {"changes": [change for change in summary["changes"] if change["id"] != flag_id]})


def decline_offer(part_id, door=history.STEP_DOOR):
    """Say no to an offered part. It stays off, and undo brings the offer back."""
    with files.locked():
        offers_path = files.state_path("offers.json")
        offers = files.read_state("offers.json", {"offers": []})
        found = [offer for offer in offers["offers"] if offer["id"] == part_id]
        if not found:
            raise ChangeError(f"there is no open offer for {part_id!r}")
        files.write_json(offers_path, {"offers": [offer for offer in offers["offers"] if offer["id"] != part_id]})
        # Without the offer the part would take its default, so a no keeps it off with a pin.
        settings_path = files.user_settings_path()
        data = settings.read(settings_path) or settings.empty()
        pinned = settings.entry(data, part_id) is None
        if pinned:
            settings.put(data, part_id, "off", "user")
            settings.write(settings_path, data)
        history.add_action("decline_offer", door, part=part_id, offer=found[0], pinned=pinned)
        apply.run()
    return found[0]


def pin(flag_id, scope="user", door=history.STEP_DOOR, cwd=None, notes=None):
    """Write a flag's current value as set by the user, so setup and the tuner leave it."""
    cwd = cwd or os.getcwd()
    record = resolve.current(repo_for(scope, cwd) or cwd)["tools"]["claude_code"]["flags"].get(flag_id)
    if record is None:
        raise ChangeError(f"no flag named {flag_id!r}")
    return set_flag(flag_id, record["set"], by="user", scope=scope, door=door, cwd=cwd, notes=notes)


def take_offer(part_id, door=history.STEP_DOOR, notes=None):
    """Hold the user's agent of the same name and make hub's link. Undo moves it back."""
    with files.locked():
        try:
            line = links.take(part_id, door)
        except links.LinkError as error:
            raise ChangeError(str(error)) from None
        lines = apply.run()
    if notes is not None:
        notes.extend(lines)
    return line


def computer_cli_module():
    """The computer part's commands, which undo a change to its block list. Loaded by path, as parts are."""
    import importlib.util
    path = os.path.join(files.PARTS_DIR, "computer_control", "computer_cli.py")
    spec = importlib.util.spec_from_file_location("hub_part_computer_control_computer_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def undo(door=history.STEP_DOOR, cwd=None, line_id=None, notes=None):
    """Restore the old value of a change, pinned, in the repo it changed.

    With no id it undoes the newest change. When the change took an offer to
    switch, the user's file goes back. When it said no to an offer, the offer
    comes back. The lines apply prints after a change of a value go into
    notes, when it is a list.
    """
    if line_id is None:
        line = history.last_undoable()
        if line is None:
            raise ChangeError("there is nothing to undo")
    else:
        line = history.undoable(line_id)
    if line.get("action") == "decline_offer":
        with files.locked():
            settings_path = files.user_settings_path()
            data = settings.read(settings_path) or settings.empty()
            stored = settings.entry(data, line["part"])
            if line.get("pinned") and stored is not None and stored["value"] != "off":
                # the user chose another value after their no, and the undo would drop it
                raise ChangeError(CHANGED_SINCE.format(change=line["id"], flag=line["part"],
                                                       value=json.dumps(stored["value"], ensure_ascii=False)))
            offers_path = files.state_path("offers.json")
            offers = files.read_state("offers.json", {"offers": []})
            if not any(offer["id"] == line["part"] for offer in offers["offers"]):
                offers["offers"].append(line["offer"])
                files.write_json(offers_path, offers)
            if line.get("pinned"):
                settings.drop(data, line["part"])
                settings.write(settings_path, data)
            history.add_action("undo_decline_offer", door, undoes=line["id"], part=line["part"])
            apply.run()
        return line
    if line.get("action") == "take_offer":
        with files.locked():
            try:
                links.undo_take(line)
            except links.LinkError as error:
                raise ChangeError(str(error)) from None
            history.add_action("undo_take_offer", door, undoes=line["id"], part=line["part"])
            apply.run()
        return line
    if line.get("action") == "computer_blocks":
        with files.locked():
            computer_cli = computer_cli_module()
            try:
                computer_cli.undo_change(line)
            except computer_cli.Refused as error:
                raise ChangeError(str(error)) from None
        return line
    if files.is_dropped_flag(line.get("flag", "")):
        raise ChangeError(f"{line['id']} changed {line['flag']}, which hub no longer has, so there is "
                          "nothing to undo.")
    if self_update.false_replaced_since(line):
        line = {**line, "old": "off"}
        if notes is not None:
            notes.append(self_update.STAYS_OFF_LINE)
    # Undo only while the flag still holds what this change set. Otherwise an older line
    # would overwrite a newer change.
    set_flag(line["flag"], line["old"], by="user", scope=line.get("scope", "user"), door=door, cwd=cwd,
             reason=f"undo of {line['id']}", undoes=line["id"], repo=line.get("repo"), expected=line["new"],
             notes=notes)
    return line

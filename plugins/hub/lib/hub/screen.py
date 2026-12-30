"""The screen model every door prints: the step's show, /hub, the band and the pane.

    header    the machine, the profile's use, the parts on out of all, the start text
    strip     the newest changes not undone, open offers and update lines, newest first,
              each with its reason and buttons; a button holds the step's arguments it runs.
              A change whose flag changed since has no undo button.
    families  one row per family that has a part, then a row per part and its children.
              The beta parts leave their family for a last group, labelled "Beta, untested".
              With --all every row also has its kind, its flag type, the values it takes and
              what it waits for, and each part row says if it is new (offered, not answered yet).
    band      the status_band flags the band draws from: which zones run, its first digit, how
              many minutes a change line and an offer line stay, and after how many minutes
              the rows below the top row fold away
    board     the other chats, every chat's task rows (board.band_tasks), the failed checks, this chat's
              unread notes (viewer_unread), whether this chat is the coordinator, and the claude.ai
              pages for the row under the prompt (board.band_pages), newest first, or None when that row is off
    away      since when away_guard counts the user away, in seconds, or None. While the user is
              away the band keeps its rows, and the strip keeps every change since then.
    hidden    how many flags are not relevant here
    command_clash  the names Claude Code refused the mod's command, or None (doctor.py)
    relay     whether permission_relay runs, so the mod asks it for waiting prompts
    phone_name  this chat's name and Remote Control connection, for the mod's /rename, or None (phone_names.py)
    chat_color  the prompt bar color this chat should get, for the mod's /color, or None (chat_colors.py)

Core has no family row and is left out of the counts. The header counts from
the manifests, so its total follows each new part. A line leaves the strip
when the user acts on it. A change, undo or update line also leaves after
status_band.notices.keep_minutes, and an offer after a day, since only the
strip takes or declines it. An offer to turn a reminder off comes back
after 30 days, until the user answers it. An undo still works later through its id.
"""
import calendar
import importlib.util
import os
import socket
import time

from . import alarms, apply, board as board_module, changes as changes_module, chat_colors, doctor, files, history, mail
from . import phone_names, private_chats, resolve, self_update, sessions, slots, tree as tree_module, tuner

STRIP_CHANGES = 5
STRIP_UPDATES = 3  # more than this many flags an update switched or added share one line
KEEP_MINUTES = "status_band.notices.keep_minutes"
KEEP_MINUTES_DEFAULT = 5
COLLAPSE_MINUTES = "status_band.collapse_minutes"
COLLAPSE_MINUTES_DEFAULT = 3
OFFER_KEEP_MINUTES = 24 * 60
PHONE_NAMES = "remote_control.phone_names"
CHAT_COLORS = "chat_colors"
AGENT_KINDS = {"agent", "skill"}


def seconds(stamp):
    try:
        return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return 0


def said(value):
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) or "none"
    return str(value)


def computer_blocks_text(line):
    """A change to the computer block list in words, such as "model blocked Seed Planner in the computer tools"."""
    if line.get("action") == "undo_computer_blocks":
        return "undone, so the computer block list is back as it was"
    by = line.get("by", "user")
    if line.get("change") == "reset":
        return f"{by} reset the computer block list, which drops the user's own blocks"
    return f"{by} {line.get('change', 'changed')} {line.get('name', 'an app')} in the computer tools"


def change_text(line):
    action = line.get("action")
    if action == "take_offer":
        return f"hub's {line['part']} took the place of your agent of the same name"
    if action == "decline_offer":
        return f"you said no to {line['part']}"
    if action == "undo_take_offer":
        return f"your agent {line['part']} is back"
    if action == "undo_decline_offer":
        return f"the offer of {line['part']} is back"
    if action in ("computer_blocks", "undo_computer_blocks"):
        return computer_blocks_text(line)
    flag, new = line["flag"], line["new"]
    if "undoes" in line:
        return f"undone, so {flag} is {said(new)} again"
    verb = f"turned {flag} {new}" if new in ("on", "off") else f"set {flag} to {said(new)}"
    return f"{line['by']} {verb}"


def mark(line):
    """+ turned something on, - turned it off, ~ changed a value or undid a change."""
    action = line.get("action")
    if action == "computer_blocks":
        return {"blocked": "+", "unblocked": "-"}.get(line.get("change"), "~")
    if action:
        return {"take_offer": "+", "decline_offer": "-"}.get(action, "~")
    if "undoes" in line:
        return "~"
    if line["new"] == "off":
        return "-"
    return "+" if line.get("old") == "off" else "~"


def offered(offer):
    does = offer.get("does", "").rstrip(".")
    return f"hub offers {offer['id']}, " + does[:1].lower() + does[1:] if does else f"hub offers {offer['id']}"


def update_line(change):
    """The strip line of one flag an update added or switched. Its button takes that back."""
    flag_id, value = change["id"], said(change.get("value"))
    off = value == "off"
    text = f"this update added {flag_id}, which is {value}"
    if change.get("switched"):
        text = f"this update turned {'off' if off else 'on'} {flag_id}"
    button = {"label": "Turn on", "args": ["on", flag_id]} if off else {"label": "Turn off", "args": ["off", flag_id]}
    return {"id": f"update:{flag_id}", "kind": "update", "mark": "-" if off else "+", "time": change.get("since"),
            "text": text, "reason": "", "buttons": [button]}


def update_lines(changes):
    """One line per flag an update added or switched, or one line for all of them when they are many.

    A change with its own text always keeps its own line."""
    told = [dict(update_line(change), text=change["text"]) for change in changes if change.get("text")]
    changes = [change for change in changes if not change.get("text")]
    if len(changes) <= STRIP_UPDATES:
        return told + [update_line(change) for change in changes]
    verbs = []
    for verb, is_off in (("turned on", False), ("turned off", True)):
        ids = [change["id"] for change in changes if (change.get("value") == "off") is is_off]
        what = "parts and switches" if any("." in flag_id for flag_id in ids) else "parts"
        if ids:
            verbs.append(f"{verb} {', '.join(ids) if len(ids) <= STRIP_UPDATES else f'{len(ids)} {what}'}")
    return told + [{"id": "update:many", "kind": "update", "mark": "~", "text": "this update " + " and ".join(verbs),
                    "time": max((change.get("since") for change in changes), key=seconds), "reason": "",
                    "buttons": [{"label": "Show", "args": ["show"], "prints": True}]}]


def strip(keep_minutes, now=None, away_since=None, flags=None):
    """While the user is away, every change made since they left stays too, so they see it when they are back."""
    now = now or resolve.epoch()
    oldest = now - keep_minutes * 60 if away_since is None else min(now - keep_minutes * 60, away_since)
    oldest_offer = now - OFFER_KEEP_MINUTES * 60
    lines = []
    every = history.lines()
    undone = {line["undoes"] for line in every if isinstance(line.get("undoes"), str)}
    changes = [line for line in every if line["id"] not in undone and seconds(line.get("time")) >= oldest]
    tree = tree_module.load(files.PARTS_DIR)
    for place, line in enumerate(changes[-STRIP_CHANGES:], start=1):
        entry = {"id": line["id"], "kind": "undo" if "undoes" in line else "change", "mark": mark(line),
                 "time": line.get("time"),
                 "place": place,
                 "text": change_text(line), "reason": line.get("reason", ""), "buttons": []}
        if line.get("flag") == self_update.PART and entry["reason"] == self_update.OVER_FALSE:
            entry["reason"] = ""  # a note for undo, and not why the user turned it on
        if "undoes" in line:
            entry["undoes"] = line["undoes"]
        # When the flag changed since, the line stays but has no undo. An undo would overwrite the newer value.
        elif "flag" not in line or changes_module.holds(tree, line):
            entry["buttons"] = [{"label": "Undo", "args": ["undo", line["id"]]}]
        lines.append(entry)
    for offer in files.read_state("offers.json", {"offers": []}).get("offers", []):
        if seconds(offer.get("since")) < oldest_offer:
            continue
        lines.append({"id": f"offer:{offer['id']}", "kind": "offer", "mark": "+", "time": offer.get("since"),
                      "text": offered(offer),
                      "reason": offer.get("reason", ""),
                      "buttons": [{"label": "Turn on", "args": ["on", offer["id"]]},
                                  {"label": "No", "args": ["no", offer["id"]]}]})
    for offer in tuner.open_offers(flags or {}, oldest_offer):
        lines.append({"id": f"turn-off:{offer['flag']}:{offer['since']}", "kind": "offer", "mark": "-",
                      "time": offer["since"], "text": f"hub could turn off {offer['flag']}", "reason": offer["reason"],
                      "buttons": [{"label": "Turn off", "args": ["off", offer["flag"]]},
                                  {"label": "Keep", "args": ["pin", offer["flag"]]}]})
    summary = files.read_state("update-summary.json", {"changes": []})
    lines += update_lines([change for change in summary.get("changes", []) if seconds(change.get("since")) >= oldest])
    # Newest first. Within one second, a later history line is newer.
    lines.sort(key=lambda entry: (seconds(entry["time"]), entry.get("place", 0)), reverse=True)
    for entry in lines:
        entry.pop("place", None)
        # history and offers are files on disk, so a forged line still shows as one plain line
        entry["text"], entry["reason"] = files.one_line(entry["text"]), files.one_line(entry["reason"])
    return lines


def number_set(flags, flag_id, default):
    found = flags.get(flag_id, {}).get("set")
    return found if isinstance(found, (int, float)) and not isinstance(found, bool) else default


def band(flags, keep_minutes):
    def runs(flag_id):
        return bool(flags.get(flag_id, {}).get("runs"))
    digit = flags.get("status_band.first_digit", {}).get("value")
    return {"runs": runs("status_band"),
            "notices": runs("status_band.notices"), "offers": runs("status_band.offers"),
            "chats": runs("status_band.chats"), "tasks": runs("status_band.tasks"),
            "problems": runs("status_band.problems"), "unread": runs("status_band.unread"),
            "pages": runs("status_band.pages"),
            "first_digit": digit if isinstance(digit, int) else 1, "keep_minutes": keep_minutes,
            "offer_keep_minutes": OFFER_KEEP_MINUTES,
            "collapse_minutes": number_set(flags, COLLAPSE_MINUTES, COLLAPSE_MINUTES_DEFAULT)}


def away_since(flags):
    """Since when away_guard counts the user away, in seconds. None when away_guard does not run or the user is here.

    It reads away_guard's own state, so the band and the questions agree on who is away. A broken
    file means not away, as in away_guard.
    """
    if not flags.get("away_guard", {}).get("runs"):
        return None
    try:
        spec = importlib.util.spec_from_file_location(
            "hub_screen_away", os.path.join(files.PARTS_DIR, "away_guard", "away.py"))
        away = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(away)
        state = away.current(away.Options.from_values(lambda flag_id: flags.get(flag_id, {}).get("value")))
    except (OSError, ValueError, ImportError):
        return None
    return state["since"] if state else None


def viewer_unread(all_flags, counts, data):
    """The unread notes the band shows for the chat it runs in: the chat's own notes, plus the user's when it is
    the coordinator chat or when no coordinator chat runs. It needs no chat board, so it reads the board only
    when a stale note may lack a card."""
    if not counts["user"] and not counts["chats"]:
        return 0
    viewer = board_module.own_session()
    record = sessions.record(viewer) if viewer else None
    name = record.get("title") if isinstance(record, dict) else None
    own = board_module.unread_of(name, counts) if isinstance(name, str) else 0
    coordinator_name = all_flags.get("coordinator.name", {}).get("value") or "HUB"
    is_coordinator = bool(all_flags.get("coordinator", {}).get("runs")) and sessions.same_name(name, coordinator_name)
    if not is_coordinator and mail.coordinator_running(all_flags):
        return own
    if counts["stale"]:
        data = data or board_module.load(at=board_module.now(), notice=False, unread=counts)
    names = [card["name"] for card in data["cards"]] if data else []
    return own + board_module.unread_for_user(counts, names)


def coordinator_mark(all_flags, flag_id):
    """Whether this chat is the coordinator with this switch on."""
    if not all_flags.get(flag_id, {}).get("runs"):
        return {"coordinator": False}
    viewer = board_module.own_session()
    record = sessions.record(viewer) if viewer else None
    name = all_flags.get("coordinator.name", {}).get("value") or "HUB"
    return {"coordinator": isinstance(record, dict) and sessions.same_name(record.get("title"), name)}


def schedule_mark(all_flags):
    """Whether this chat is the coordinator with hub's schedule on, so its mod starts the schedule timer."""
    return coordinator_mark(all_flags, "coordinator.schedule")


def periodic_mark(all_flags):
    """Whether this chat is the coordinator with upkeep on, so its mod runs the check that hands out due work."""
    return coordinator_mark(all_flags, "coordinator.upkeep")


def alarm_zone(band_flags, all_flags):
    """The alarm rows every chat draws, also with the band off, where the mod shows the short line instead.

    The failed setup checks join as one error row while the band's problems zone is on. check_coordinator says
    whether this chat looks at the coordinator's heartbeat: only when it is not the coordinator, and either the
    coordinator's schedule runs and jobs wait, or the no-coordinator alarm is stored and a check may clear it.
    coordinator says this chat stamps the heartbeat.
    """
    failed, checks_end = board_module.last_checks() if band_flags["problems"] else (0, None)
    view = alarms.band_view(failed_checks=failed, checks_end=checks_end)
    is_coordinator = schedule_mark(all_flags)["coordinator"]
    schedule_runs = bool(all_flags.get("coordinator.schedule", {}).get("runs"))
    jobs_wait = schedule_runs and alarms.waiting_jobs() > 0
    return dict(view, coordinator=is_coordinator,
                check_coordinator=not is_coordinator and (jobs_wait or alarms.coordinator_down_stored()))


def restart_stopping(all_flags):
    """The folder where a restart marks each chat it is about to stop, as restart.py writes it, so the mod closes
    hub's own dialogs in that chat. None while the restart part does not run."""
    if not all_flags.get("restart", {}).get("runs"):
        return None
    return files.state_path(os.path.join("restart", "stopping"))


def board_zones(flags, all_flags=None):
    """The band's view of the chat board: the other chats, every chat's tasks, the failed checks, the viewer's
    unread notes, and whether this chat is the coordinator. The coordinator's band rereads the board while
    the chat is idle."""
    all_flags = all_flags or {}
    chats = failed = tasks = None
    coordinator = False
    unread = 0
    wants_board = flags["runs"] and (flags["chats"] or flags["tasks"])
    counts = mail.unread_counts(all_flags, at=board_module.now())
    data = board_module.load(unread=counts, flags=all_flags or None) if wants_board else None
    if flags["runs"] and flags["tasks"]:
        tasks = board_module.band_tasks(data)
    if flags["runs"] and flags["chats"]:
        viewer = board_module.own_session()
        chats = board_module.band_zone(data, viewer)
        name = all_flags.get("coordinator.name", {}).get("value") or "HUB"
        record = sessions.record(viewer) if viewer else None
        coordinator = bool(all_flags.get("coordinator", {}).get("runs")) and isinstance(record, dict) and \
            sessions.same_name(record.get("title"), name)
    if flags["runs"] and flags["problems"]:
        failed = board_module.failed_checks()
    if flags["runs"] and flags["unread"]:
        unread = viewer_unread(all_flags, counts, data)
    pages = None
    if flags["runs"] and flags["pages"] and all_flags.get("chat_board.pages", {}).get("runs"):
        pages = board_module.band_pages(board_module.now())
    return {"chats": chats, "tasks": tasks, "failed": failed or 0, "unread": unread, "coordinator": coordinator,
            "pages": pages}


def row(node, record):
    """A flag's row. Only a part that owns MCP servers has the key servers, so other rows stay as the mod knows them."""
    part = node.part
    name = node.id if node.parent is None else node.id[len(part.id) + 1:]
    servers = {"servers": list(node.servers)} if node.servers else {}
    return {**servers, "id": node.id, "name": name, "depth": node.id.count("."), "does": node.does,
            "value": record["set"], "effective": record["value"], "runs": record["runs"],
            "by": record["by"], "scope": record["scope"], "relevant": record["relevant"],
            "hidden_because": record["hidden_because"], "cost": node.data.get("cost", ""),
            "next_session": slots.is_start_text(node) or (node.parent is None and part.kind in AGENT_KINDS),
            "stage": node.stage}


def waits_for(node, flags):
    """Why a flag that is on does not run.

    It names the topmost part or flag above it that does not run, or else each need that does not
    run. When that flag above is on but waits too, its own answer is passed on, so the list names the root.
    """
    if not resolve.is_on(node, flags[node.id]["value"]) or flags[node.id]["runs"]:
        return []
    above = []
    parent = node.parent
    while parent is not None:
        above.append(parent)
        parent = parent.parent
    for ancestor in reversed(above):
        if not flags[ancestor.id]["runs"]:
            return waits_for(ancestor, flags) or [ancestor.id]
    found = [need for need in node.needs if not flags[need]["runs"]]
    if node.needs_any and not any(flags[need]["runs"] for need in node.needs_any):
        found.append(" or ".join(node.needs_any))
    return found


def picker_row(node, flags, offered):
    """A row with the fields only the picker reads."""
    found = row(node, flags[node.id])
    found.update({"kind": node.kind, "type": node.type, "values": list(node.allowed_values()),
                  "waits_for": waits_for(node, flags)})
    if node.parent is None:
        found["new"] = node.id in offered
    return found


def model(cwd=None, tool="claude_code", everything=False):
    """The screen model. For a private chat it has no phone name and no chat color, and nothing is kept for either,
    whichever door asks: the band, /hub, show or setup."""
    data = resolve.current(cwd or os.getcwd())
    flags = data["tools"][tool]["flags"]
    names_chat = flags.get(PHONE_NAMES, {}).get("runs") or flags.get(CHAT_COLORS, {}).get("runs")
    private = bool(names_chat) and private_chats.in_calling_chat()
    tree = tree_module.load(files.PARTS_DIR)
    profile = resolve.load_profile()
    parts = [part for part in tree.parts if part.family != "core"]
    keep = flags.get(KEEP_MINUTES, {}).get("set")
    keep = keep if isinstance(keep, (int, float)) else KEEP_MINUTES_DEFAULT
    since_away = away_since(flags)
    families = []
    offered = {offer["id"] for offer in files.read_state("offers.json", {"offers": []})
               .get("offers", [])} if everything else set()
    groups = [(family, [part for part in parts if part.family == family and part.stage != tree_module.BETA])
              for family in tree_module.FAMILIES]
    groups.append((tree_module.BETA, [part for part in parts if part.stage == tree_module.BETA]))
    for family, members in groups:
        if not members:
            continue
        rows = []
        for part in members:
            if not everything and not flags[part.id]["relevant"]:
                continue
            if everything:
                part_row = picker_row(part, flags, offered)
                part_row["children"] = [picker_row(node, flags, offered) for node in part.walk() if node is not part]
            else:
                part_row = row(part, flags[part.id])
                part_row["children"] = [
                    row(node, flags[node.id]) for node in part.walk() if node is not part
                    and flags[node.id]["relevant"] and flags[node.id]["by"] != "default"]
            rows.append(part_row)
        if rows:
            group = {"family": family, "parts_on": sum(1 for part in members if flags[part.id]["runs"]),
                     "parts_total": len(members), "parts": rows}
            if family == tree_module.BETA:
                group["label"] = tree_module.BETA_LABEL
            families.append(group)
    return {
        "tool": tool,
        "header": {"machine": socket.gethostname().split(".")[0], "use": profile.get("use", ""),
                   "parts_on": sum(1 for part in parts if flags[part.id]["runs"]), "parts_total": len(parts),
                   "start_text": apply.cost(tool)["total"]["start_text"]},
        "strip": strip(keep, away_since=since_away, flags=flags),
        "band": band(flags, keep),
        "away": since_away,
        "board": board_zones(band(flags, keep), flags),
        "schedule": schedule_mark(flags),
        "periodic": periodic_mark(flags),
        "alarms": alarm_zone(band(flags, keep), flags),
        "relay": bool(flags.get("permission_relay", {}).get("runs")),
        "restart_stopping": restart_stopping(flags),
        "phone_name": phone_names.own() if flags.get(PHONE_NAMES, {}).get("runs") and not private else None,
        "chat_color": chat_colors.own() if flags.get(CHAT_COLORS, {}).get("runs") and not private else None,
        "families": families,
        "hidden": sum(1 for record in flags.values() if not record["relevant"]),
        "everything": everything,
        "command_clash": doctor.command_clash(),
        "tuner": tuner.screen_state(flags),
    }


def row_for(flag_id, cwd=None, tool="claude_code"):
    """One flag's row, as /hub and the step print it after a change."""
    data = resolve.current(cwd or os.getcwd())
    node = tree_module.load(files.PARTS_DIR).get(flag_id)
    return row(node, data["tools"][tool]["flags"][flag_id])

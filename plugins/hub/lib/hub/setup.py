"""hub setup: turn the setup agent's answer into a dialog, then apply the user's replies.

    setup --answer FILE    checks the agent's JSON answer, keeps it, prints the questions
    setup --reply JSON     {question id: option label}, with the ids --answer printed. Skip or a
                                  left-out id changes nothing, and an id setup did not ask is refused

The answer is {profile: {this_machine, user_background?}, questions: [{id, text, options:
[{label, does, flags?, machine?, user_background?}]}], instructions_off: [ids], offers: [ids]}.
Setup keeps only what the tree has: an unknown flag or a bad value is
dropped, then an option with nothing left, then a question with no option,
and questions past tuner.setup.questions. Setup also drops a flag change
that would weaken a protected flag (see protect.py) or turn on what the user
turned off, also in a chat, and an option that had one says so. It drops one
that turns on a beta flag, since only a direct switch does that. A flag in USER_PICKS,
such as own_repos.own_account behind Ship it, loosens but stays, because it is the
user's own pick, and its summary line says how to turn it off. Every question gets
Skip as its last option and an id of hub's own. The agent's id stays as the
question's topic.

An option with user_background sets only that, so the flag history never
holds what the user says about themselves. Setup drops it when the answer or
the profile has the background already, when the user pinned it, and while
working_rules.questions.fit_the_user is off. That question
also takes words the user typed, and their answer is pinned.

Setup adds one question of its own for remote_control, last, outside
tuner.setup.questions. On comes first, and a skip counts as On, even over a
false the user set earlier (see apply.setup_run). When DO_NOT_TRACK or
DISABLE_TELEMETRY is set, the question says why Remote Control stays off and
offers no way to turn it on. Setup leaves the question out once the user
switched the part by hand or picked Off in an earlier setup. The part then stays as they chose
until they ask for a change in plain words.

The reply scans this machine into the profile, applies the chosen options
by setup, turns off the instructions compare_rules found, writes hub.json
(so the first run is over), applies, and returns the summary.
"""
import json
import os
import secrets

from . import apply, changes, files, keys, profile, protect, resolve, scan, screen, settings, tree as tree_module

PENDING = os.path.join("setup", "pending.json")
SKIP = {"label": "Skip", "does": "Changes nothing."}
# The facts about this machine a setup question may set, with the values each takes.
MACHINE_ANSWERS = {"use": {"work", "home", "both"}}
MAX_TEXT = 300
PROTECTED = "Setup does not change {flags}, because it never lowers a protection."
KEPT_OFF = "Setup leaves {flags} off, as you chose."
# Loosening flags that setup still sets when the user picks an option that carries them, such as Ship it.
USER_PICKS = {"own_repos.own_account"}
# Switches whose summary line says in plain words what is now on and how to turn it off.
ON_LINES = {"own_repos.own_account": os.path.join(files.PARTS_DIR, "own_repos", "text", "own_account_on.md")}
REMOTE_TOPIC = "remote_control"
REMOTE_TEXT = ("Start every new Claude Code chat with Remote Control on? You can then follow and steer a chat "
               "from claude.ai or the Claude app, and hub keeps the claude.ai chat link out of your commits and "
               "pull requests. Setup turns it on unless you pick Off.")
REMOTE_OPTIONS = [{"label": "On", "does": "Turns Remote Control on for every new chat.", "flags": {REMOTE_TOPIC: "on"}},
                  {"label": "Off", "does": "Leaves Remote Control as your Claude Code settings have it.",
                   "flags": {REMOTE_TOPIC: "off"}}]
REMOTE_OPTED_OUT = ("Remote Control stays off, because {variable} is set. Say \"turn on remote_control\" later "
                    "if you want it.")
REMOTE_KEEP_OFF = [{"label": "Keep it off", "does": "Leaves Remote Control as your Claude Code settings have it.",
                    "flags": {REMOTE_TOPIC: "off"}}]
FIT_RULE = "working_rules.questions.fit_the_user"
BACKGROUND_NOTED = ("hub noted your background as \"{background}\", so that questions fit you. It keeps this on this "
                    "machine and gives it to each new chat. Tell Claude if it is wrong.")
UNKNOWN_IDS = ("Nothing changed, because setup did not ask {unknown}. Use the question ids that "
               "setup --answer printed: {asked}.")


class SetupError(ValueError):
    pass


def text(value):
    return value.strip()[:MAX_TEXT] if isinstance(value, str) and value.strip() else None


def weakens_protected(node, value, flags):
    """Whether this value would weaken a protected flag below what it runs with now."""
    record = flags.get(node.id)
    return protect.is_protected(node) and (record is None or protect.lowers(node, value, record["set"]))


def valid_flags(tree, wanted, flags):
    """(the flag changes setup keeps, the ids of the protected flags it leaves as they are, the ids it leaves off
    because the user turned them off)."""
    kept, protected, kept_off = {}, [], []
    for flag_id, value in (wanted or {}).items() if isinstance(wanted, dict) else ():
        node = tree.get(flag_id)
        if node is None:
            continue
        try:
            value = changes.check_value(node, value)
        except changes.ChangeError:
            continue
        if node.stage == tree_module.BETA and resolve.is_on(node, value):
            continue  # only a direct switch turns a beta flag on, so setup never offers it
        if flag_id in USER_PICKS:
            kept[flag_id] = value
        elif weakens_protected(node, value, flags):
            protected.append(flag_id)
        elif resolve.is_on(node, value) and changes.is_users_off(flags.get(flag_id)):
            kept_off.append(flag_id)
        else:
            kept[flag_id] = value
    return kept, protected, kept_off


def valid_machine(wanted):
    if not isinstance(wanted, dict):
        return {}
    return {fact: value for fact, value in wanted.items() if value in MACHINE_ANSWERS.get(fact, ())}


def valid_option(tree, option, current, asks_background):
    if not isinstance(option, dict) or not text(option.get("label")) or text(option["label"]) == SKIP["label"]:
        return None
    kept = {"label": text(option["label"]), "does": text(option.get("does")) or ""}
    if profile.USER_BACKGROUND in option:
        background = profile.one_line_background(option[profile.USER_BACKGROUND])
        return {**kept, profile.USER_BACKGROUND: background} if background and asks_background else None
    flags, protected, kept_off = valid_flags(tree, option.get("flags"), current)
    machine = valid_machine(option.get("machine"))
    for left_alone, note in ((protected, PROTECTED), (kept_off, KEPT_OFF)):
        if left_alone:
            kept["does"] = f"{kept['does']} {note.format(flags=', '.join(left_alone))}".strip()
    if flags:
        kept["flags"] = flags
    if machine:
        kept["machine"] = machine
    return kept if flags or machine else None


def valid_questions(tree, questions, limit, current, asks_background):
    """The questions setup keeps. Each gets a random id of hub's own, and the agent's id becomes its topic."""
    kept, seen = [], set()
    for question in questions if isinstance(questions, list) else []:
        if not isinstance(question, dict):
            continue
        topic, wording = text(question.get("id")), text(question.get("text"))
        options = [found for found in (valid_option(tree, option, current, asks_background)
                                       for option in question.get("options") or []) if found]
        if not topic or topic in seen or not wording or not options:
            continue
        seen.add(topic)
        kept.append({"id": secrets.token_hex(4), "topic": topic, "text": wording, "options": options})
    return kept[:limit]


def check_answer(answer, flags):
    """The agent's answer with everything the tree does not have dropped."""
    if not isinstance(answer, dict):
        raise SetupError("the setup answer must be one JSON object")
    tree = tree_module.load(files.PARTS_DIR)
    limit = int(flags["tuner.setup.questions"]["value"]) if flags["tuner.setup.questions"]["runs"] else 0
    wanted_profile = answer.get("profile") if isinstance(answer.get("profile"), dict) else {}
    machine = text(wanted_profile.get("this_machine"))
    fits = flags[FIT_RULE]["runs"]
    background = profile.one_line_background(wanted_profile.get(profile.USER_BACKGROUND)) if fits else ""
    stored = profile.read()
    asks_background = fits and not background and stored.get(profile.USER_BACKGROUND) is None \
        and not profile.pinned(stored, profile.USER_BACKGROUND)
    off = []
    if flags["tuner.setup.compare_rules"]["runs"]:
        off = [flag_id for flag_id in answer.get("instructions_off") or []
               if isinstance(flag_id, str) and tree.get(flag_id) is not None
               and tree.get(flag_id).kind == "instruction" and not weakens_protected(tree.get(flag_id), "off", flags)
               and not changes.taken_back(flag_id, "off")]
    offers = [part_id for part_id in answer.get("offers") or []
              if isinstance(part_id, str) and tree.get(part_id) is not None and tree.get(part_id).parent is None
              and not flags[part_id]["runs"] and not resolve.starts_on(tree, part_id)]
    questions = valid_questions(tree, answer.get("questions"), limit, flags, asks_background)
    remote = remote_question(tree)
    if remote:
        questions = [question for question in questions if question["topic"] != REMOTE_TOPIC] + [remote]
    return {"this_machine": machine, profile.USER_BACKGROUND: background, "questions": questions,
            "instructions_off": off, "offers": offers}


def remote_question(tree):
    """Setup's own question for remote_control, or None where it does not apply."""
    if tree.get(REMOTE_TOPIC) is None:
        return None
    stored = settings.entry(settings.read(files.user_settings_path()) or settings.empty(), REMOTE_TOPIC)
    if apply.chosen_by_user(REMOTE_TOPIC) or (stored is not None and stored.get("value") == "off"):
        return None
    variable = keys.opt_out_variable(apply.REMOTE_OPT_OUT)
    if variable:
        return {"id": secrets.token_hex(4), "topic": REMOTE_TOPIC, "text": REMOTE_OPTED_OUT.format(variable=variable),
                "options": REMOTE_KEEP_OFF, "skip": True}
    return {"id": secrets.token_hex(4), "topic": REMOTE_TOPIC, "text": REMOTE_TEXT, "options": REMOTE_OPTIONS,
            "skip": False}


def take_answer(path, cwd):
    """Check and keep the agent's answer. Returns the dialog to show."""
    try:
        with open(path, encoding="utf-8") as handle:
            answer = json.load(handle)
    except (OSError, ValueError) as error:
        raise SetupError(f"hub could not read the setup answer {path} ({error})") from None
    flags = resolve.current(cwd)["tools"]["claude_code"]["flags"]
    pending = check_answer(answer, flags)
    files.write_json(files.state_path(PENDING), pending)
    return {"questions": [{**{key: value for key, value in question.items() if key != "skip"},
                           "options": [*({"label": option["label"], "does": option["does"]}
                                         for option in question["options"]),
                                       *([SKIP] if question.get("skip", True) else [])]}
                          for question in pending["questions"]]}


def chosen(pending, replies):
    """The options the user picked, one per question they did not skip."""
    for question in pending["questions"]:
        label = replies.get(question["id"])
        takes_words = isinstance(label, str) and any(profile.USER_BACKGROUND in option
                                                     for option in question["options"])
        typed_skip = takes_words and label.strip().lower() == SKIP["label"].lower()
        if label is None or label == SKIP["label"] or typed_skip:
            continue
        match = [option for option in question["options"] if option["label"] == label]
        if not match and takes_words:
            match = [{"label": label, profile.USER_BACKGROUND: profile.one_line_background(label)}]
        if not match:
            raise SetupError(f"{question['id']} has no option {label!r}. Pick one of "
                             + ", ".join(option["label"] for option in question["options"]) + ", or Skip.")
        yield question, match[0]


def take_reply(raw, cwd):
    """Apply the user's replies, end the first run, and return the summary lines."""
    try:
        replies = json.loads(raw)
    except ValueError as error:
        raise SetupError(f"the reply must be JSON, such as {{\"use\": \"work\"}} ({error})") from None
    if not isinstance(replies, dict):
        raise SetupError("the reply must be one JSON object of question ids and option labels")
    pending = files.read_json(files.state_path(PENDING))
    if pending is None:
        raise SetupError("there is no setup answer yet. Run setup --answer <file> first.")
    asked = [question["id"] for question in pending["questions"]]
    unknown = sorted(reply_id for reply_id in replies if reply_id not in asked)
    if unknown:
        raise SetupError(UNKNOWN_IDS.format(unknown=", ".join(unknown), asked=", ".join(asked) or "none"))
    with apply.setup_run():
        return apply_replies(pending, replies, cwd)


def changed_line(line):
    """The summary line for one change setup made."""
    if line["new"] == "on" and line["flag"] in ON_LINES:
        with open(ON_LINES[line["flag"]], encoding="utf-8") as handle:
            return f"- {handle.read().strip()}"
    return (f"- {line['flag']} is {json.dumps(line['new'])} now, because {line['reason']}. "
            f"Say \"undo {line['id']}\" to take it back.")


def apply_replies(pending, replies, cwd):
    """take_reply's work once the reply checks out, as setup's own run."""
    picks = list(chosen(pending, replies))
    data = profile.from_scan(scan.run(cwd), name=pending.get("this_machine"))
    machine = data["this_machine"]
    for _question, option in picks:
        for fact, value in option.get("machine", {}).items():
            profile.merge(data, f"machines.{machine}.{fact}", value)
    background = pending.get(profile.USER_BACKGROUND)
    noted = bool(background) and profile.merge(data, profile.USER_BACKGROUND, background)
    for _question, option in picks:
        if option.get(profile.USER_BACKGROUND):
            profile.put(data, profile.USER_BACKGROUND, option[profile.USER_BACKGROUND])
            profile.pin(data, profile.USER_BACKGROUND)
    profile.write(data)
    changed, notes = [], []  # notes are what the applies of the single changes say, such as a part that goes off
    for question, option in picks:
        for flag_id, value in option.get("flags", {}).items():
            by = "user" if flag_id in USER_PICKS else "setup"
            line = changes.set_flag(flag_id, value, by=by, door="setup", cwd=cwd,
                                    reason=f"you picked {option['label']} for {question.get('topic', question['id'])}",
                                    notes=notes)
            if line:
                changed.append(line)
    for flag_id in pending["instructions_off"]:
        if changes.taken_back(flag_id, "off"):
            continue
        line = changes.set_flag(flag_id, "off", by="setup", door="setup", cwd=cwd,
                                reason="your own rules already say this", notes=notes)
        if line:
            changed.append(line)
    with files.locked():
        path = files.user_settings_path()
        if not os.path.exists(path):
            settings.write(path, settings.empty())
        add_offers(pending["offers"])
        lines = apply.run()
    os.unlink(files.state_path(PENDING))
    return summary(cwd, changed, background if noted else None) + list(dict.fromkeys(notes + lines))


def add_offers(part_ids):
    if not part_ids:
        return
    tree = tree_module.load(files.PARTS_DIR)
    offers = files.read_state("offers.json", {"offers": []})
    known = {offer["id"] for offer in offers["offers"]}
    for part_id in part_ids:
        if part_id not in known:
            offers["offers"].append({"id": part_id, "since": resolve.now(), "does": tree.get(part_id).does,
                                     "reason": "setup thinks you may need it"})
    files.write_json(files.state_path("offers.json"), offers)


def next_session(row):
    """Whether a part, or a child of it that runs, waits for the next session, such as start text or an agent."""
    return row["next_session"] or any(child["runs"] and next_session(child) for child in row.get("children", []))


def start_line(row):
    """The line under the coordinator's row that says how a chat becomes the coordinator."""
    if row["id"] != "coordinator":
        return []
    name = next((child["effective"] for child in row.get("children", []) if child["id"] == "coordinator.name"), None)
    return [f"  To start it, type /rename {name or 'HUB'} in the chat you want."]


def summary(cwd, changed, background=None):
    model = screen.model(cwd, everything=True)
    rows = [part for family in model["families"] for part in family["parts"] if part["runs"] and part["relevant"]]
    now = [row for row in rows if not next_session(row)]
    later = [row for row in rows if next_session(row)]
    lines = [f"hub is set up, with {len(rows)} parts on."]
    for heading, group in (("Works now", now), ("Starts next session", later)):
        lines += ["", heading + ":"]
        for row in group:
            lines += [f"- {row['id']}: {row['does']}"] + start_line(row)
    if changed:
        lines += ["", "Setup changed:"] + [changed_line(line) for line in changed]
    if background:
        lines += ["", BACKGROUND_NOTED.format(background=background)]
    # An offer to turn something off has the mark -. It is on, so it does not belong in this list.
    offered = [entry for entry in model["strip"] if entry["kind"] == "offer" and entry["mark"] == "+"]
    if offered:
        lines += ["", "Offered. These stay off until you say yes:"] + [f"- {entry['text']}" for entry in offered]
    lines += ["", "Ask for any change in plain words, such as \"turn off scout\"."]
    return lines

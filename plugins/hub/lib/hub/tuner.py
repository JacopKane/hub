"""The tuner: a rule filter over the signal log, then a cheap model decides.

    candidates(cwd, tool)  the changes the rules pick, with no model
    run_if_due(cwd, tool)  the filter at a session start, at most once per tuner.tune.every_hours
                           and only when the log has new lines since the last run
    decide(answer, cwd)    {"pick": [flag ids]} from the model; only candidates land, by the tuner
    open_offers(flags, oldest)  the offers to turn off a reminder few agents follow. Only the user takes one
    ask(cwd)               the model request for the mod's side call, and the mod's mark
    mod_decides(flags)     whether the mod takes the candidates, so the chat does not get them
    give_back(since)       the mod's side call gave up on the list it tried, so the next chat gets it
    take_given_back()      that list, once, for the chat
    take_notices(tool)     the tuner's one-line notices a session start shows once
    band_read(model)       the band's read of the screen model: it notes the line the band shows
                           and hides the lines a chat already told, so each notice shows once
    band_problem()         one line for the doctor when hub can not read what the band showed

The filter never picks a flag the user pinned, a flag a project or local
file sets, a flag that is off already, a change the user took back in a chat, or a protected flag (see
protect.py). Each rule is a named constant, so its test can name it.
"""
import json
import os

from . import build, changes, files, history, protect, resolve, signals, tree as tree_module

SIGNALS = "signals.jsonl"
FOLDER = "tuner"
PENDING = os.path.join(FOLDER, "pending.json")
LAST_RUN = os.path.join(FOLDER, "last-run.json")
NOTICES = os.path.join(FOLDER, "notices.json")
TURN_OFF_OFFERS = os.path.join(FOLDER, "turn-off-offers.json")
# The mod writes this mark each time it asks. With a fresh mark, the chat does not get the candidates.
SIDE_CALL = os.path.join(FOLDER, "side-call.json")
SIDE_CALL_FRESH_DAYS = 14
# The strip lines the band showed, and the ones a Claude Code start text told. A notice in one list never
# goes to the other, so the user sees it once, whichever comes first.
BAND = os.path.join(FOLDER, "band.json")
BAND_KEEP = 200
AGENT_TUNING = "## Tuning"
NOTICE_TRIES = 5  # the chat starts a notice that fails by itself gets before hub drops it

# A check the user went past often enough is turned off.
WENT_PAST_MIN_WARNINGS = 10
WENT_PAST_SHARE = 0.8
# A reminder that few of the judged agents followed is offered to the user, and never turned off by hub. Agents also
# end by chance soon after a useless reminder, about a quarter of them, so the limit is a third.
RARELY_FOLLOWED_MIN = 30
RARELY_FOLLOWED_SHARE = 1 / 3
OFFER_AGAIN_DAYS = 30
FOLLOWED_OFFER = "followed_offer.md"  # in the text folder of the flag's part
AGENT_OFFER = "{count} of {judged} agents handed back within {steps} replies"  # for a part with no row of its own
TOOLS = ("claude_code",)
# How soon the user answers questions moves the periodic sweep's every_hours, at most once per tuner run.
QUESTIONS_FLAG = "coordinator.task_sweep.periodic.every_hours"
QUESTIONS_EVENT = "question"
QUESTIONS_MIN_ANSWERS = 5
QUESTIONS_SOON_SHARE = 0.8  # with at least two rows put off again, every_hours grows by QUESTIONS_LONGER
QUESTIONS_PUT_OFF_MIN = 2
QUESTIONS_LATE_MIN = 2  # this many late answers make every_hours shorter by QUESTIONS_SHORTER
QUESTIONS_LONGER = 1.5
QUESTIONS_SHORTER = 0.75


def stored(name):
    """One of the tuner's own files. A missing or damaged one is empty, and the next write makes it good again."""
    try:
        return files.read_object(files.state_path(name))
    except (OSError, ValueError):
        return {}


def has_time(record):
    """Whether the record is an object with a time hub can read."""
    try:
        resolve.seconds(record["time"])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def is_signal(line):
    return has_time(line) and all(isinstance(line.get(key, ""), str) for key in ("flag", "signal"))


def signal_lines(keep_days=None):
    """The signal log without its damaged lines. With keep_days, lines older than that are pruned from the file first."""
    path = files.state_path(SIGNALS)
    every = [line for line in files.read_lines(path, skip_damaged=True) if is_signal(line)]
    if keep_days is None:
        return every
    oldest = resolve.epoch() - keep_days * 86400
    kept = [line for line in every if resolve.seconds(line.get("time")) >= oldest]
    if len(kept) != len(every):
        with files.locked("signals.lock"):
            files.write_text(path, "".join(json.dumps(line, sort_keys=True) + "\n" for line in kept))
    return kept


def counts(lines):
    found = {}
    for line in lines:
        flag = found.setdefault(line.get("flag", ""), {})
        flag[line.get("signal", "")] = flag.get(line.get("signal", ""), 0) + 1
    return found


def may_change(record, node):
    """Whether the tuner may change a flag. It must run, be unprotected and unpinned, and no project or local file may set it."""
    return (node is not None and not protect.is_protected(node) and record["runs"]
            and record["scope"] in ("shipped", "user") and record["by"] in ("default", "model", "setup", "tuner"))


def went_past(flag_id, signal_counts):
    warned, ahead = signal_counts.get("warned", 0), signal_counts.get("went_ahead", 0)
    if warned >= WENT_PAST_MIN_WARNINGS and ahead >= WENT_PAST_SHARE * warned:
        return {"flag": flag_id, "value": "off", "reason": f"you went past it {ahead} times"}
    return None


def offer_words(node):
    """The flag's row of its part's text/followed_offer.md, a key=text table keyed by the flag's last id part."""
    try:
        with open(os.path.join(files.PARTS_DIR, node.part.name, "text", FOLLOWED_OFFER), encoding="utf-8") as handle:
            rows = dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)
    except OSError:
        return None
    return rows.get(node.name)


def rarely_followed(node, signal_counts):
    """Why to offer turning the flag off, or None. Only a flag whose own manifest lists not_followed is judged, in
    the words its part gives it, else in AGENT_OFFER. Words with a field the tuner does not fill are kept as written."""
    followed, ignored = signal_counts.get("followed", 0), signal_counts.get("not_followed", 0)
    judged = followed + ignored
    if "not_followed" not in node.signals or judged < RARELY_FOLLOWED_MIN or followed / judged > RARELY_FOLLOWED_SHARE:
        return None
    words = offer_words(node) or AGENT_OFFER
    count = f"only {followed}" if followed else "none"
    try:
        return words.format(count=count, judged=judged, steps=signals.HAND_BACK_STEPS)
    except (KeyError, IndexError, ValueError, AttributeError, TypeError):
        return words


def to_offer(flags):
    """{flag: reason} of the reminders hub may offer to turn off now."""
    tree = tree_module.load(files.PARTS_DIR)
    found = {}
    for flag_id, signal_counts in counts(signal_lines()).items():
        record, node = flags.get(flag_id), tree.get(flag_id)
        if record is None or not may_change(record, node) or changes.taken_back(flag_id, "off"):
            continue
        reason = rarely_followed(node, signal_counts)
        if reason:
            found[flag_id] = reason
    return found


def stored_offers():
    """{flag: the time its offer was made}, without the damaged ones."""
    since = stored(TURN_OFF_OFFERS).get("offers")
    return {flag: time for flag, time in since.items() if has_time({"time": time})} if isinstance(since, dict) else {}


def renew_offers(flags):
    """Keep each offer for OFFER_AGAIN_DAYS, so a share near the limit does not make it new again and again."""
    oldest = resolve.epoch() - OFFER_AGAIN_DAYS * 86400
    kept = {flag: since for flag, since in stored_offers().items() if resolve.seconds(since) > oldest}
    files.write_json(files.state_path(TURN_OFF_OFFERS),
                     {"offers": {**dict.fromkeys(to_offer(flags), resolve.now()), **kept}})


def open_offers(flags, oldest):
    """The offers made since oldest, in seconds, that still hold for these flags, as {flag, reason, since}."""
    if not flags.get("tuner.tune.offer_off", {}).get("runs"):
        return []
    offers = {flag: since for flag, since in stored_offers().items() if resolve.seconds(since) >= oldest}
    reasons = to_offer(flags) if offers else {}  # the band asks often, so the log is read only for an open offer
    return [{"flag": flag, "reason": reasons[flag], "since": since} for flag, since in sorted(offers.items())
            if flag in reasons]


def tool_flags(cwd, tool):
    return resolve.current(cwd)["tools"][tool]["flags"]


def candidates(cwd, tool="claude_code"):
    flags = tool_flags(cwd, tool)
    if not flags.get("tuner.tune", {}).get("runs"):
        return []
    keep = flags.get("tuner.signals.keep_days", {}).get("value") if flags.get("tuner.signals", {}).get("runs") else None
    tree = tree_module.load(files.PARTS_DIR)
    found = []
    for flag_id, signal_counts in sorted(counts(signal_lines(keep)).items()):
        record = flags.get(flag_id)
        if record is None or not may_change(record, tree.get(flag_id)):
            continue
        if flag_id == QUESTIONS_FLAG:
            picked = question_pace(record, tree.get(flag_id), question_counts())
            if picked and not changes.taken_back(flag_id, picked["value"]):
                found.append(picked)
            continue
        if flags.get("tuner.tune.turn_off", {}).get("runs"):
            picked = went_past(flag_id, signal_counts)
            if picked and not changes.taken_back(flag_id, picked["value"]):
                found.append(picked)
    return found


def question_counts():
    """{signal: count} of the question lines since the last run, or of every kept line on the first run."""
    last = stored(LAST_RUN)
    since = resolve.seconds(last["time"]) if has_time(last) else None
    lines = [line for line in signal_lines() if line.get("flag") == QUESTIONS_FLAG
             and line.get("event") == QUESTIONS_EVENT and (since is None or resolve.seconds(line["time"]) > since)]
    return counts(lines).get(QUESTIONS_FLAG, {})


def question_pace(record, node, found):
    """The every_hours candidate from the question counts, with the value code chose, or None."""
    soon, late = found.get("answered_soon", 0), found.get("answered_late", 0)
    put_off, undone, answers = found.get("put_off_again", 0), found.get("hub_pick_undone", 0), soon + late
    value = record.get("value")
    if answers < QUESTIONS_MIN_ANSWERS or not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    if soon >= QUESTIONS_SOON_SHARE * answers and put_off >= QUESTIONS_PUT_OFF_MIN:
        factor = QUESTIONS_LONGER
        reason = f"{soon} of {answers} questions were answered within {value:g} hours, {put_off} were put off a second time"
    elif late >= QUESTIONS_LATE_MIN:
        factor, reason = QUESTIONS_SHORTER, f"{late} of {answers} questions were answered late"
    else:
        return None
    low, high = (node.data.get("range") or [value, value]) if node is not None else [value, value]
    new = min(max(round(value * factor), low), high)
    if new == value:
        return None
    undid = f", and you undid {undone} of hub's picks" if undone else ""
    return {"flag": QUESTIONS_FLAG, "value": str(new), "reason": reason + undid}


def run_if_due(cwd, tool):
    """Run the filter when it is due. Returns the candidates it wrote, or [] when it did not run."""
    flags = tool_flags(cwd, tool)
    if not flags.get("tuner.tune", {}).get("runs"):
        return []
    every_hours = flags.get("tuner.tune.every_hours", {}).get("value") or 24
    with files.locked("tuner.lock"):
        last = stored(LAST_RUN)
        last = last if has_time(last) and isinstance(last.get("signals"), int) else {}
        lines = len(signal_lines())
        if last and lines <= last["signals"]:
            return []
        if last and resolve.epoch() - resolve.seconds(last["time"]) < every_hours * 3600:
            return []
        found = candidates(cwd, tool)
        files.write_json(files.state_path(LAST_RUN), {"time": resolve.now(), "signals": len(signal_lines())})
        files.write_json(files.state_path(PENDING), {"time": resolve.now(), "candidates": found})
        if flags.get("tuner.tune.offer_off", {}).get("runs"):
            renew_offers(flags)
    return found


def candidate_lines(found):
    return "\n".join(f"- {candidate['flag']} {candidate['value']}: {candidate['reason']}" for candidate in found)


def waiting():
    """The list that waits for a decision, with only the candidates that are whole."""
    pending = stored(PENDING)
    found = pending.get("candidates") if isinstance(pending.get("candidates"), list) else []
    return {**pending, "candidates": [one for one in found if isinstance(one, dict)
                                      and all(isinstance(one.get(key), str) for key in ("flag", "value", "reason"))]}


def screen_state(flags):
    """What the mod reads in the screen model: how many candidates wait for it, since when, and whether it decides.
    A list the mod gave back waits for the chat, so it counts none here."""
    pending = waiting()
    count = 0 if "given_back" in pending else len(pending["candidates"])
    return {"pending": count, "since": pending.get("time", ""),
            "side_call": bool(flags.get("tuner.tune.side_call", {}).get("runs"))}


def mod_decides(flags):
    """Whether the mod's side call takes the candidates: it is on, in Claude Code, and the mod asked lately."""
    if flags.tool != "claude_code" or not flags.runs("tuner.tune.side_call"):
        return False
    mark = stored(SIDE_CALL)
    if not has_time(mark):
        return False
    return resolve.epoch() - resolve.seconds(mark["time"]) < SIDE_CALL_FRESH_DAYS * 86400


def tuning_text(flags):
    """The Tuning part of the tuner agent's text, built for these flags."""
    part = tree_module.load(files.PARTS_DIR).get("tuner")
    shipped = os.path.join(files.PARTS_DIR, "tuner", "agent.md")
    built, _changed = build.build(files.read_text(shipped) or "", part, flags, shipped)
    body = build.split(built)[1]
    return body[body.find(AGENT_TUNING):].strip() if AGENT_TUNING in body else body.strip()


def ask(cwd):
    """The request the mod sends to the model, and the mark that it asked."""
    flags = tool_flags(cwd, "claude_code")
    files.write_json(files.state_path(SIDE_CALL), {"time": resolve.now()})
    found = waiting()["candidates"]
    return {"model": flags["tuner.tune.model"]["value"], "system": tuning_text(flags),
            "prompt": "hub's rules found these changes:\n" + candidate_lines(found) if found else "",
            "candidates": found}


def give_back(since):
    """The mod could not decide the list it read at `since`. A newer list stays the mod's."""
    with files.locked("tuner-decide.lock"):
        pending = waiting()
        if not pending["candidates"] or pending.get("time") != since or "given_back" in pending:
            return False
        files.write_json(files.state_path(PENDING), {**pending, "given_back": resolve.now()})
    return True


def take_given_back():
    """The list the mod gave back, once. It stays pending until a decision clears it."""
    with files.locked("tuner-decide.lock"):
        pending = waiting()
        if "given_back" not in pending or pending.get("handed"):
            return []
        files.write_json(files.state_path(PENDING), {**pending, "handed": True})
    return pending["candidates"]


def decide(answer, cwd):
    """Make the changes the model picked from the candidates. Returns the history lines."""
    picked = answer.get("pick") if isinstance(answer, dict) else None
    if not isinstance(picked, list):
        raise changes.ChangeError('the tuner answer must be {"pick": [flag ids]}')
    with files.locked("tuner-decide.lock"):
        return make_picked(picked, cwd)


def make_picked(picked, cwd):
    """Under the lock, so a chat and the mod deciding at once make each change once."""
    pending = waiting()
    flags = tool_flags(cwd, "claude_code")
    tree = tree_module.load(files.PARTS_DIR)
    made = []
    for candidate in pending["candidates"]:
        record = flags.get(candidate["flag"])
        if candidate["flag"] not in picked or record is None or not may_change(record, tree.get(candidate["flag"])) \
                or changes.taken_back(candidate["flag"], candidate["value"]):
            continue
        line = changes.set_flag(candidate["flag"], candidate["value"], by="tuner", door="tuner", cwd=cwd,
                                reason=candidate["reason"])
        if line:
            made.append(line)
            add_notice(line)
    files.write_json(files.state_path(PENDING), {"time": resolve.now(), "candidates": []})
    return made


def notice_text(line):
    return (f"hub's tuner turned {line['flag']} {line['new']}, because {line['reason']}. "
            f"Say \"undo {line['id']}\" to take it back.")


def add_notice(line):
    queue_notice({"id": line["id"], "text": notice_text(line)})


def queue_notice(notice):
    with files.locked("tuner.lock"):
        notices = stored(NOTICES)
        files.write_json(files.state_path(NOTICES),
                         {**notices, **{tool: notices_of(notices, tool) + [notice] for tool in TOOLS}})


def notices_of(notices, tool):
    """The waiting notices of a tool, without the entries that are no notice."""
    found = notices.get(tool)
    return [notice for notice in found if isinstance(notice, dict)] if isinstance(found, list) else []


def tries(notice):
    """The chat starts at which this notice failed by itself."""
    return notice["tries"] if isinstance(notice.get("tries"), int) else 0


def put_back(failed, tool):
    """Put notices that failed back on the list for the next chat. One that failed NOTICE_TRIES times is dropped."""
    again = [notice for notice in failed if tries(notice) < NOTICE_TRIES]
    with files.locked("tuner.lock"):
        notices = stored(NOTICES)
        files.write_json(files.state_path(NOTICES), {**notices, tool: again + notices_of(notices, tool)})


def take_notices(tool):
    """The notices this tool has not shown yet, whose change still holds. They are shown once.

    When the look at them fails, as when hub can not read the history, they all wait for the next chat, and that counts
    as no try of theirs. When only one fails, the others show.
    """
    with files.locked("tuner.lock"):
        notices = stored(NOTICES)
        waiting = notices_of(notices, tool)
        if waiting:
            files.write_json(files.state_path(NOTICES), {key: kept for key, kept in notices.items() if key != tool})
    if not waiting:
        return []
    try:
        return notice_lines(waiting, tool)
    except Exception:
        put_back(waiting, tool)
        raise


def notice_lines(waiting, tool):
    """The text of each of these notices whose change still holds and that the band has not shown."""
    tree = tree_module.load(files.PARTS_DIR)
    every = history.lines()
    lines = {line["id"]: line for line in every if "flag" in line and isinstance(line.get("id"), str)}
    undone = {line["undoes"] for line in every if isinstance(line.get("undoes"), str)}

    def still_true(notice):
        line = lines.get(notice.get("id"))
        return line is not None and line["id"] not in undone and changes.holds(tree, line)

    true, failed = [], []
    for notice in waiting:
        try:
            true += [notice] if still_true(notice) else []
        except (KeyError, TypeError):
            continue  # its line in the history lost a part for good, so nothing is left to show or undo
        except (OSError, ValueError) as error:
            notice["tries"] = tries(notice) + 1
            failed.append(notice)
            problem = error
    if failed and len(failed) == len(waiting):
        raise problem
    if tool == "claude_code":
        true = not_on_the_band(true)
    if failed:
        put_back(failed, tool)
    waiting = true
    return [files.one_line(notice.get("text", "")) for notice in waiting]


def band_problem():
    """One line that says why hub can not use the record of what the band showed and what to do, or "" when it can."""
    path = files.state_path(BAND)
    try:
        files.read_object(path)
    except (OSError, ValueError) as error:
        return (f"hub could not read {path} ({error}), so it does not change it, and a line may show both in the band "
                "and in a chat. Fix the file or delete it.")
    return ""


def band_state():
    """The lines the band showed and a chat told. A record hub can not read counts as empty, so it hides no line."""
    try:
        state = files.read_object(files.state_path(BAND))
    except (OSError, ValueError):
        state = {}
    return {key: [item for item in state.get(key, []) if isinstance(item, str)] if isinstance(state.get(key), list)
            else [] for key in ("shown", "told")}


def keep_band_state(state):
    """Keep the record, but never over one hub can not read, so the user can fix it."""
    if band_problem():
        return
    files.write_json(files.state_path(BAND), {key: items[-BAND_KEEP:] for key, items in state.items()})


def not_on_the_band(notices):
    """The notices the band has not shown, noted as told. Under the lock band_read takes too."""
    with files.locked("tuner.lock"):
        state = band_state()
        shown = set(state["shown"])
        left = [notice for notice in notices if notice.get("id") not in shown]
        if left:
            state["told"].extend(notice["id"] for notice in left if notice.get("id"))
            keep_band_state(state)
    return left


def band_line(model):
    """The strip line the band draws from the screen model, picked as register.tsx's shown() picks it."""
    flags = model.get("band") or {}
    if not flags.get("runs"):
        return None
    lines = [line for line in model.get("strip", []) if line.get("buttons")]
    if flags.get("notices"):
        for line in lines:
            if line.get("kind") in ("change", "update"):
                return line
    if flags.get("offers"):
        for line in lines:
            if line.get("kind") == "offer":
                return line
    return None


def band_read(model):
    """The model the band draws. A line a chat already told has no buttons, so the band skips it."""
    with files.locked("tuner.lock"):
        state = band_state()
        told = set(state["told"])
        for line in model.get("strip", []):
            if line.get("id") in told:
                line["buttons"] = []
        shown = band_line(model)
        if shown is not None and shown["id"] not in state["shown"]:
            state["shown"].append(shown["id"])
            keep_band_state(state)
    return model

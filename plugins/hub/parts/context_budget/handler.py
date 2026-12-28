"""context_budget: tells a chat or an agent when its context grows big.

On every tool call it reads what the caller's own transcript gained since
the last call. The state for each agent id, or for the main chat's session
id, sits in the state folder. The context size of one model reply is its
input tokens plus the cache reads and cache writes. A reply that the
transcript writes on several lines counts once, and stand-in replies with the
model <synthetic> do not count.

A reminder comes when the size or the step count crosses a point between two
calls. The points are the first one, then one after each gap. A line such as
"Hand-back point: 180k" in the agent's brief moves its first size point, up
to brief_point.max. Agents whose model starts with a name in skip_models get
no hand-back reminder. After a compaction an agent gets the path of its full
transcript.

A chat or an agent is also told when one step added step_jump.tokens or more.
A step adds the growth between two neighbouring replies, less the earlier
reply's own output. A first read is skipped, since its steps came before hub
read the transcript. In the main chat's transcript, sidechain lines do not
count. That reminder asks for nothing to stop.

Each hand-back reminder is judged once per agent, for the tuner. The agent
ends within signals.HAND_BACK_STEPS more replies (followed), or it goes on
(not_followed). An agent that is compacted or stopped before that is not
judged, and neither is one still below the point its brief sets.

Once a day per project, the main chat is told when the ledger file or the
memory folder beside its transcript outgrows the store_size limits: the
ledger's size and its lines whose first date is old, the size of MEMORY.md,
the count and size of the other notes, and notes that have not changed for a
long time. The day is kept for the project, so other chats in it are not told
that day. It reads these files and never changes them.

It only adds context and never stops a call. A damaged state
file starts over, and a file it can not open is skipped. Any other error goes
to the dispatcher, which logs it and lets the call run, so a reminder that
broke leaves a line in errors.log. Claude Code only.
"""
import datetime
import json
import os
import re
import time

from hub import alarms, clock, files, keys, prompts, sessions, signals
from hub.clock import local as zoned_time

PART = "context_budget"
STATE = "context_budget"
TAIL = 4 * 1024 * 1024  # a first read starts this far from the end of a long transcript
HEAD = 256 * 1024  # how much of an agent transcript to search for the brief
STATE_AGE = 7 * 24 * 3600
STATE_KEYS = {"offset": int, "steps": int, "size": int, "seen": list, "point": int}
BRIEF_POINT = re.compile(r"hand[- ]?back\s+point:?\s*(\d{2,3})(?:\s*k\b|,?000\b)", re.I)

AGENT_TEXT = ("This agent is at {size}k context after {steps} steps, and every step reads "
              "all of it again. Hand back at the next safe point, after the current step. Say what is done, "
              "what is left and the file paths, so a fresh agent can go on from a short brief. "
              "Never stop work half done. ({flags})")
MAIN_TEXT = ("The main chat is at {size}k context, and every step reads all of it again. "
             "Hand bigger reading to agents. ({flag})")
STORE = f"{PART}.store_size"
DAY = 24 * 3600
LEDGER_HEAD = 40  # a ledger line's date counts when it is this near the start of the line
MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
MONTH_SPELLINGS = {"mär": "mar", "mrz": "mar", "mai": "may", "okt": "oct", "dez": "dec"}  # German short months
LINE_DATE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b"
                       r"|\b(\d{1,2})\.? (Jan|Feb|Mar|Mär|Mrz|Apr|May|Mai|Jun|Jul|Aug|Sep|Oct|Okt|Nov|Dec|Dez)[a-z.]*")
NOTE_TEXT = ("Your context was just compacted, so your earlier steps are now a summary. Before the next step, "
             "read your brief and the files it names again. For a detail the summary left out, search your "
             "full transcript at {path} with grep or a short script, and never read it whole. ({flag})")


def transcript_for(hook_input):
    """The caller's transcript path, or None."""
    main = str(hook_input.get("transcript_path") or "")
    agent = hook_input.get("agent_id")
    if not agent:
        return main if os.path.isfile(main) else None
    derived = main[:-len(".jsonl")] + f"/subagents/agent-{agent}.jsonl" if main.endswith(".jsonl") else None
    for path in (hook_input.get("agent_transcript_path"), derived):
        if path and os.path.isfile(path):
            return path
    return None


def replies(lines, seen):
    """(size, model, output, sidechain) of each new model reply in the lines, and whether a compaction is among them.

    output is the reply's own output tokens, the largest across the copies these lines hold.
    """
    found, compacted, placed = [], False, {}
    for line in lines:
        if b'"compact_boundary"' in line:
            record = loads(line)
            if record.get("type") == "system" and record.get("subtype") == "compact_boundary":
                compacted = True
            continue
        if b'"usage"' not in line:
            continue
        record = loads(line)
        message = record.get("message") if record.get("type") == "assistant" else None
        usage = message.get("usage") if isinstance(message, dict) else None
        if not isinstance(usage, dict) or message.get("model") == "<synthetic>":
            continue
        key = (str(record.get("requestId")), str(message.get("id")))
        output = int(usage.get("output_tokens") or 0)
        if key in placed:
            size, model, before, sidechain = found[placed[key]]
            found[placed[key]] = (size, model, max(before, output), sidechain)
        if key in seen:
            continue
        seen.append(key)
        size = sum(int(usage.get(name) or 0) for name in
                   ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        placed[key] = len(found)
        found.append((size, message.get("model"), output, bool(record.get("isSidechain"))))
    return found, compacted


def biggest_step(previous, sizes):
    """The largest growth, in tokens, between neighbouring (size, output) replies, less the earlier one's output.

    previous is the reply before the first of sizes, or None. A pair whose first size is 0 does not count, and
    after a compaction the size falls, so that pair never counts either. 0 when no pair grew.
    """
    pairs = zip([previous, *sizes], sizes)
    return max([after[0] - before[0] - before[1] for before, after in pairs if before and before[0] > 0] + [0])


def last_counted(state):
    """The (size, output) of the last reply the step jump check counted, or None."""
    last = state.get("jump")
    if isinstance(last, list) and len(last) == 2 and all(isinstance(value, int) for value in last):
        return tuple(last)
    return None


def loads(line):
    try:
        record = json.loads(line)
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


def brief_point(path):
    """The hand-back point the agent's brief sets, in tokens, or 0. Reads the first user record only."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(HEAD)
    except OSError:
        return 0
    for line in head.split(b"\n"):
        if b'"user"' not in line:
            continue
        record = loads(line)
        if record.get("type") != "user":
            continue
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            content = " ".join(str(block.get("text") or "") for block in content if isinstance(block, dict))
        match = BRIEF_POINT.search(str(content or ""))
        return int(match.group(1)) * 1000 if match else 0
    return 0


def state_file(key):
    safe = "".join(character if character.isalnum() or character in "-_" else "_" for character in str(key))
    return os.path.join(STATE, (safe or "main") + ".json")


def prune(folder):
    cutoff = time.time() - STATE_AGE
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        return
    for entry in entries:
        try:
            if entry.name.endswith(".json") and entry.stat().st_mtime < cutoff:
                os.unlink(entry.path)
        except OSError:
            pass


def start_over_if_needed(state, path):
    """Reading starts over when the state is damaged, or the transcript is shorter than what was read."""
    whole = all(isinstance(state.get(key), kind) for key, kind in STATE_KEYS.items())
    if not whole or os.path.getsize(path) < state["offset"]:
        state.clear()


def read_new(state, path, is_agent):
    """Read what the transcript gained since state["offset"]. Returns (new replies, compacted)."""
    if "offset" not in state:
        start = max(0, os.path.getsize(path) - TAIL)
        state.update(offset=start, partial=start > 0, steps=0, size=0, model=None, seen=[],
                     point=brief_point(path) if is_agent else 0)
    with open(path, "rb") as handle:
        handle.seek(state["offset"])
        raw = handle.read()
    end = raw.rfind(b"\n")
    if end < 0:
        return [], False
    lines = raw[:end].split(b"\n")
    if state.pop("partial", False):
        lines = lines[1:]  # a first read from the middle starts inside a line
    seen = [tuple(key) for key in state["seen"]]
    found, compacted = replies(lines, seen)
    state["seen"] = [list(key) for key in seen[-20:]]
    state["offset"] += end + 1
    return found, compacted


def crossed(before, after, first, every):
    """Whether a point (first, then first plus each gap) lies in (before, after]."""
    if every <= 0:
        return before < first <= after
    point = first if before < first else first + ((before - first) // every + 1) * every
    return before < point <= after


def number(flags, flag_id):
    try:
        return int(flags.value(flag_id) or 0)
    except (TypeError, ValueError):
        return 0


def handle(event, hook_input, flags, answer):
    if event in LOOP_EVENTS:
        try:
            if flags.runs(LOOP) and not hook_input.get("agent_id") and hook_input.get("session_id"):
                compaction_event(event, hook_input, flags, answer)
        except OSError:
            return
        return
    if event == "SubagentStop" and hook_input.get("agent_id"):
        agent_ended(hook_input["agent_id"], answer)
    if event != "PreToolUse":
        return
    try:
        path = transcript_for(hook_input)
        if path is not None:
            check(path, hook_input, flags, answer)
    except OSError:
        return


def check(path, hook_input, flags, answer):
    is_agent = bool(hook_input.get("agent_id"))
    key = hook_input.get("agent_id") or hook_input.get("session_id") or os.path.basename(path)
    name = state_file(key)
    fired, late = [], []
    with files.locked(name + ".lock"):
        if not os.path.exists(files.state_path(name)):
            prune(files.state_path(STATE))
        state = read_state(name)
        start_over_if_needed(state, path)
        before_size, before_steps = state.get("size", 0), state.get("steps", 0)
        first_read = "offset" not in state  # a first read starts up to TAIL back, so its steps are old
        found, compacted = read_new(state, path, is_agent)
        if found:
            state["size"] = found[-1][0]
            state["model"] = found[-1][1] or state.get("model")
            state["steps"] += len(found)
        own = [(size, output) for size, _, output, sidechain in found if is_agent or not sidechain]
        jump = 0 if first_read else biggest_step(last_counted(state), own)
        if own:
            state["jump"] = list(own[-1])
        if is_agent:
            fired = agent_reminders(state, before_size, before_steps, bool(found), flags)
            late = settle(state, fired, compacted)
        files.write_json(files.state_path(name), state)
    jump_reminder(jump, is_agent, flags, answer)
    if is_agent:
        if fired:
            answer.add_context(AGENT_TEXT.format(size=state["size"] // 1000, steps=state["steps"],
                                                 flags=", ".join(fired)))
        for flag in fired:
            answer.signal(flag, "reminded")
        for flag in late:
            answer.signal(flag, "not_followed")
        if compacted and flags.runs(f"{PART}.compaction_note"):
            answer.add_context(NOTE_TEXT.format(path=path, flag=f"{PART}.compaction_note"))
            answer.signal(f"{PART}.compaction_note", "noted")
        return
    flag = f"{PART}.main_tokens"
    if found and flags.runs(flag) and crossed(before_size, state["size"], number(flags, f"{flag}.at"),
                                              number(flags, f"{flag}.every")):
        answer.add_context(MAIN_TEXT.format(size=state["size"] // 1000, flag=flag))
        answer.signal(flag, "reminded")
    if flags.runs(STORE):
        store_reminder(os.path.dirname(path), flags, answer)


def jump_reminder(growth, is_agent, flags, answer):
    """Tell the chat or agent when one step added at least step_jump.tokens."""
    flag = f"{PART}.step_jump"
    tokens = number(flags, f"{flag}.tokens")
    text = flags.text(flag) if tokens > 0 and growth >= tokens else ""
    if text:
        who = "agent" if is_agent else "chat"
        answer.add_context(text.replace("{who}", who).replace("{added}", str(growth // 1000)) + f" ({flag})")
        answer.signal(flag, "reminded")


def agent_reminders(state, before_size, before_steps, grew, flags):
    """The flags whose reminder this agent gets now."""
    model = str(state.get("model") or "")
    skipped = flags.value(f"{PART}.skip_models") or []
    if not grew or any(start and model.startswith(str(start)) for start in skipped):
        return []
    fired = []
    tokens = f"{PART}.agent_tokens"
    if flags.runs(tokens):
        first = number(flags, f"{tokens}.at")
        if state.get("point") and flags.runs(f"{PART}.brief_point"):
            first = min(state["point"], number(flags, f"{PART}.brief_point.max") or state["point"])
        if crossed(before_size, state["size"], first, number(flags, f"{tokens}.every")):
            fired.append(tokens)
    steps = f"{PART}.steps"
    if flags.runs(steps) and crossed(before_steps, state["steps"], number(flags, f"{steps}.at"),
                                     number(flags, f"{steps}.every")):
        fired.append(steps)
    return fired


def asked_flags(state):
    """{flag: the step of its first reminder, or None once it is judged} of one agent."""
    asked = state["asked"] if isinstance(state.get("asked"), dict) else {}
    return {flag: step for flag, step in asked.items() if step is None or isinstance(step, int)}


def settle(state, fired, compacted):
    """Note the reminders of this call, and return the flags the agent did not follow in time."""
    asked = asked_flags(state)
    if compacted:  # the summary may have lost the reminder
        asked = {flag: step for flag, step in asked.items() if step is None}
    if state["size"] >= state["point"]:  # below the point its brief sets, the agent may go on
        for flag in fired:
            asked.setdefault(flag, state["steps"])
    late = [flag for flag, step in asked.items()
            if step is not None and state["steps"] - step >= signals.HAND_BACK_STEPS]
    state["asked"] = {**asked, **dict.fromkeys(late)}
    return late


def agent_ended(agent_id, answer):
    """An agent that ends with an open reminder followed it."""
    name = state_file(agent_id)
    if not os.path.exists(files.state_path(name)):
        return
    with files.locked(name + ".lock"):
        state = read_state(name)
        followed = [flag for flag, step in asked_flags(state).items() if step is not None]
        if followed:
            state["asked"] = {**asked_flags(state), **dict.fromkeys(followed)}
            files.write_json(files.state_path(name), state)
    for flag in followed:
        answer.signal(flag, "followed")


# the ledger and memory size reminder

def store_reminder(project, flags, answer):
    """Tell the main chat, once a day per project, what in the ledger and memory is over its limits."""
    now = clock.epoch()
    day = zoned_time(now).strftime("%Y-%m-%d")
    name = state_file("store-" + os.path.basename(project))
    with files.locked(name + ".lock"):
        if read_state(name).get("day") == day:
            return
        files.write_json(files.state_path(name), {"day": day})
    ledger = os.path.basename(str(flags.value(f"{STORE}.ledger") or "ledger.md"))
    issues = store_issues(store_facts(project, ledger), ledger, store_limits(flags), now)
    text = flags.text(STORE)
    if issues and text:
        answer.add_context(text.replace("{issues}", " ".join(issues)) + f" ({STORE})")
        answer.signal(STORE, "reminded")


def store_limits(flags):
    names = ("ledger_bytes", "ledger_days", "index_bytes", "notes", "notes_bytes", "note_days")
    return {limit: number(flags, f"{STORE}.{limit}") for limit in names}


def store_facts(project, ledger):
    """What the limits are checked against. A file or folder that can not be read is None."""
    return {"ledger": read_ledger(os.path.join(project, ledger)),
            "index": size_of(os.path.join(project, "memory", "MEMORY.md")),
            "notes": read_notes(os.path.join(project, "memory"))}


def read_ledger(path):
    """(size in bytes, the start of each line), or None."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return None
    lines = raw.decode("utf-8", "replace").splitlines()
    from hub import lessons
    live = lessons.ageless(lines)  # a lesson waits up to 60 days for its verdict, so its lines do not age
    return len(raw), [line[:LEDGER_HEAD] for index, line in enumerate(lines) if index not in live]


def size_of(path):
    try:
        return os.path.getsize(path) if os.path.isfile(path) else None
    except OSError:
        return None


def read_notes(folder):
    """(size, time of last change) of each note but MEMORY.md, or None."""
    try:
        entries = [entry for entry in os.scandir(folder)
                   if entry.name.endswith(".md") and entry.name != "MEMORY.md" and entry.is_file()]
        return [(entry.stat().st_size, entry.stat().st_mtime) for entry in entries]
    except OSError:
        return None


def store_issues(facts, ledger, limits, now):
    """One plain sentence for each limit the facts pass. A limit of 0 is not checked."""
    return [*ledger_issues(facts["ledger"], ledger, limits, now),
            *index_issues(facts["index"], limits),
            *notes_issues(facts["notes"], limits, now)]


def ledger_issues(found, ledger, limits, now):
    if found is None:
        return []
    size, heads = found
    bytes_limit, days = limits["ledger_bytes"], limits["ledger_days"]
    too_big = [f"{ledger} is {size // 1000}k bytes, over the {bytes_limit // 1000}k limit."] \
        if bytes_limit and size > bytes_limit else []
    dates = [line_date(head, now) for head in heads] if days else []
    old = sum(1 for date in dates if date is not None and date < now - days * DAY)
    too_old = [f"{ledger} has {counted(old, 'entry', 'entries')} dated more than {days} days ago."] if old else []
    return too_big + too_old


def index_issues(size, limits):
    # The index_bytes default, 20000, is about 80% of the 25KB of MEMORY.md that Claude Code loads at
    # session start (https://code.claude.com/docs/en/memory#how-it-works, changelog 2.1.83), so the
    # reminder comes before Claude Code cuts the index off. Its 200-line limit is not checked.
    limit = limits["index_bytes"]
    return [f"MEMORY.md is {size // 1000}k bytes, over the {limit // 1000}k limit."] \
        if size is not None and limit and size > limit else []


def notes_issues(notes, limits, now):
    if notes is None:
        return []
    count, total = len(notes), sum(size for size, _ in notes)
    count_limit, bytes_limit, days = limits["notes"], limits["notes_bytes"], limits["note_days"]
    over = (count_limit and count > count_limit) or (bytes_limit and total > bytes_limit)
    named = [f"{count_limit} notes"] * bool(count_limit) + [f"{bytes_limit // 1000}k bytes"] * bool(bytes_limit)
    too_many = [f"The memory folder has {counted(count, 'note', 'notes')} and {total // 1000}k bytes, "
                f"over the limit of {' and '.join(named)}."] if over else []
    stale = sum(1 for _, changed in notes if changed < now - days * DAY) if days else 0
    too_stale = [f"{counted(stale, 'memory note has', 'memory notes have')} not changed in more than "
                 f"{days} days."] if stale else []
    return too_many + too_stale


def counted(count, one, many):
    return f"{count} {one if count == 1 else many}"


def line_date(text, now):
    """The first date in a ledger line as seconds since 1970, or None.

    A day and month with no year, such as "3 Okt", is in the year of now, or
    in the year before when that would put it more than a day after now.
    """
    match = LINE_DATE.search(text)
    if not match:
        return None
    try:
        if match.group(1):
            return day_start(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        spelled = match.group(5)[:3].lower()
        month, day_of_month = MONTHS[MONTH_SPELLINGS.get(spelled, spelled)], int(match.group(4))
        year = zoned_time(now).year
        this_year = day_start(year, month, day_of_month)
        return this_year if this_year <= now + DAY else day_start(year - 1, month, day_of_month)
    except (ValueError, KeyError, OverflowError):
        return None


def day_start(year, month, day_of_month):
    return datetime.datetime(year, month, day_of_month, tzinfo=datetime.timezone.utc).timestamp()


# the compaction loop warning
#
# A main chat that auto-compacts again and again reads its whole context each time and gets little done.
# PreCompact "auto" adds a time to the chat's state, and a manual /compact or a prompt the user typed clears it.
# PreCompact also reads the transcript for the load the chat started at after its previous compaction and the
# point it compacts at now. The warnings come at the next SessionStart, because Claude Code drops what a
# PreCompact hook shows the user and puts its output into the summary. So PreCompact never answers. A start
# or a resume compares the compaction window in the user's Claude Code settings with the start loads of the
# last days, so a window that changed shows at the first start. Agents are skipped, since they compact often
# in normal work.
#
# The loop warning also goes into hub's alarm list, so every other chat's band shows it. The alarm ends when the
# chat has not auto-compacted for the same minutes, when the count is cleared or when the chat ends.

LOOP = f"{PART}.compaction_loop"
LOOP_EVENTS = ("PreCompact", "SessionStart", "UserPromptSubmit", "SessionEnd")
ALARM_SOURCE = "compaction"
LOOP_STATE = os.path.join(STATE, "compaction")
LOOP_TAIL = 8 * 1024 * 1024  # a previous compaction further back than this means there is plenty of room
STARTS = os.path.join(LOOP_STATE, "starts.json")
WINDOW_ENV = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"
TEXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "text")


def compaction_event(event, hook_input, flags, answer):
    session = str(hook_input["session_id"])
    name = os.path.join(LOOP_STATE, state_file(session)[len(STATE) + 1:])
    now = clock.epoch()
    if event == "UserPromptSubmit":
        if prompts.from_user(hook_input):
            remove_state(name)
            end_loop_alarm(session)
        return
    if event == "SessionEnd":
        sessions.note(event, hook_input)
        answer.after_all(lambda final: end_loop_alarm(session))  # it can wait for a lock, so the other parts go first
        return
    if event == "PreCompact":
        with files.locked(os.path.join(LOOP_STATE, "state.lock")):
            record_compaction(hook_input, session, name, flags, now)
        if hook_input.get("trigger") == "manual":
            end_loop_alarm(session)
        return
    repeats = 0
    with files.locked(os.path.join(LOOP_STATE, "state.lock")):
        source = hook_input.get("source")
        if source == "compact":
            state = read_state(name)
            repeats = loop_count(state, flags, now)
            warnings = after_compaction(state, repeats, flags)
        elif source in ("startup", "resume"):
            warnings = window_warning(hook_input, session, flags, now)
        else:
            warnings = []
    for for_claude, for_user in warnings:
        answer.add_context(f"{for_claude} ({LOOP})")
        answer.notify(for_user)
    if warnings:
        answer.signal(LOOP, "warned")
    if repeats:  # last, so a held alarm file never costs the chat its own warning
        raise_loop_alarm(hook_input, session, repeats, flags, now)


def record_compaction(hook_input, session, name, flags, now):
    start, point, _ = since_compaction(hook_input.get("transcript_path"))
    if start:
        write_starts(dict(recent_starts(flags, now), **{session: [start, now]}))
    if hook_input.get("trigger") == "manual":
        remove_state(name)
    elif hook_input.get("trigger") == "auto":
        if not os.path.exists(files.state_path(name)):
            prune(files.state_path(LOOP_STATE))
        times = recent_times(read_state(name), flags, now) + [now]
        room = {"room": {"start": start, "point": point}} if start else {}
        files.write_json(files.state_path(name), {"auto": times, **room})


def loop_count(state, flags, now):
    """How many auto compactions the chat had in the last minutes when they make a loop, else 0."""
    count, limit = len(recent_times(state, flags, now)), number(flags, f"{LOOP}.repeats")
    return count if limit and count >= limit else 0


def loop_alarm_id(session):
    return f"{ALARM_SOURCE}:{session}"


def raise_loop_alarm(hook_input, session, count, flags, now):
    """Show the loop in every chat's band. Each further compaction updates the alarm and moves its end.

    It keeps the chat's record fresh first, because the alarm leaves once the process in that record is gone."""
    from hub import board

    sessions.note("SessionStart", hook_input)
    minutes = number(flags, f"{LOOP}.minutes")
    name = board.clean(sessions.name_of(hook_input), cell_limit=board.NAME_CELLS) or session[:8]
    alarms.raise_alarm(loop_alarm_id(session), ALARM_SOURCE, "loop", "warning",
                       loop_text("compaction_loop_alarm", name=name, count=count, minutes=minutes),
                       chat={"name": name, "session": session}, subject=session, ends_at=now + minutes * 60)


def end_loop_alarm(session):
    """Take the chat's loop alarm out. Looks first without the lock, since most chats have none."""
    if alarms.find(alarms.read_store()[0], loop_alarm_id(session)):
        alarms.clear_alarm(loop_alarm_id(session))


def after_compaction(state, count, flags):
    """The loop and room warnings after an auto compaction, as (for Claude, for the user) pairs."""
    minutes = number(flags, f"{LOOP}.minutes")
    loop = [(loop_text("compaction_loop", count=count, minutes=minutes),
             loop_text("compaction_loop_notice", count=count, minutes=minutes))] if count else []
    room = state.get("room") if isinstance(state.get("room"), dict) else {}
    start, point = whole(room.get("start")), whole(room.get("point"))
    least = number(flags, f"{LOOP}.room")
    values = dict(start=start, point=point, room=max(point - start, 0))
    tight = [(loop_text("compaction_room", **values), loop_text("compaction_room_notice", **values))] \
        if least and start and point - start < least else []
    return loop + tight


def window_warning(hook_input, session, flags, now):
    """The window warning at a start or a resume, as a list of at most one pair."""
    model = hook_input.get("model")
    if not model and hook_input.get("source") == "resume":
        model = since_compaction(hook_input.get("transcript_path"))[2]
    window, name = window_for(model, read_settings())
    starts, least = recent_starts(flags, now), number(flags, f"{LOOP}.room")
    if not window or not starts or not least:
        return []
    own = hook_input.get("source") == "resume" and session in starts
    start = starts[session][0] if own else max(load for load, _ in starts.values())
    point = window - number(flags, f"{LOOP}.reserve")
    if point - start >= least:
        return []
    values = dict(model=name, window=window, point=point, start=start, room=max(point - start, 0),
                  who=loop_text("compaction_window_own" if own else "compaction_window_all"))
    return [(loop_text("compaction_window", **values), loop_text("compaction_window_notice", **values))]


def since_compaction(path):
    """(start, point, model) since the last compaction in the transcript's tail.

    start is the context of the first main chat reply after it, and point the larger of that compaction's
    preTokens and the latest reply. Both are None when no compaction is in the tail.
    """
    try:
        with open(path, "rb") as handle:
            size = handle.seek(0, 2)
            handle.seek(max(0, size - LOOP_TAIL))
            lines = handle.read().split(b"\n")[1 if size > LOOP_TAIL else 0:]
    except (OSError, TypeError):
        return None, None, None
    start = point = model = None
    for line in lines:
        if b'"compact_boundary"' not in line and b'"usage"' not in line:
            continue
        record = loads(line)
        if record.get("isSidechain"):
            continue
        if record.get("type") == "system" and record.get("subtype") == "compact_boundary":
            metadata = record.get("compactMetadata")
            start, point = None, whole(metadata.get("preTokens") if isinstance(metadata, dict) else 0)
            continue
        message = record.get("message") if record.get("type") == "assistant" else None
        usage = message.get("usage") if isinstance(message, dict) else None
        if not isinstance(usage, dict) or message.get("model") == "<synthetic>":
            continue
        model = message.get("model") or model
        tokens = sum(whole(usage.get(key)) for key in
                     ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        if point is not None and tokens:
            start = tokens if start is None else start
            point = max(point, tokens)
    return (start, point, model) if start is not None else (None, None, model)


def window_for(model, settings):
    """(window, model name) from the environment, the model's own settings or the top-level key. 0 for none."""
    name = str(model or settings.get("model") or "").split("[")[0]
    if whole(os.environ.get(WINDOW_ENV)):
        return whole(os.environ.get(WINDOW_ENV)), name or "this model"
    per_model = settings.get("modelSettings") if isinstance(settings.get("modelSettings"), dict) else {}
    for key, value in sorted(per_model.items()):
        if name and isinstance(value, dict) and whole(value.get("autoCompactWindow")) and (key == name or name in key):
            return whole(value["autoCompactWindow"]), key
    return whole(settings.get("autoCompactWindow")), name or "this model"


def read_settings():
    return read_object(keys.settings_file())


def recent_times(state, flags, now):
    since = now - number(flags, f"{LOOP}.minutes") * 60
    times = state.get("auto") if isinstance(state.get("auto"), list) else []
    return [moment for moment in times if isinstance(moment, (int, float)) and moment > since]


def recent_starts(flags, now):
    since = now - number(flags, f"{LOOP}.days") * DAY
    return {session: [whole(load), moment] for session, (load, moment) in
            ((key, value) for key, value in read_object(files.state_path(STARTS)).items()
             if isinstance(value, list) and len(value) == 2 and isinstance(value[1], (int, float)))
            if moment > since and whole(load)}


def write_starts(starts):
    files.write_json(files.state_path(STARTS), starts)


def read_state(name):
    return read_object(files.state_path(name))


def read_object(path):
    """The JSON object in the file, or {} when it is missing, broken or not an object."""
    try:
        found = files.read_json(path, {})
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def remove_state(name):
    try:
        os.unlink(files.state_path(name))
    except OSError:
        pass


def whole(value):
    """A count of tokens as an int, or 0 for anything that is not a plain number."""
    try:
        return int(value) if not isinstance(value, bool) else 0
    except (TypeError, ValueError):
        return 0


def loop_text(text_name, **values):
    with open(os.path.join(TEXT, text_name + ".md"), encoding="utf-8") as handle:
        return files.fill_step(handle.read().strip()).format(**values)

"""The coordinator's skill nudge, delegate nudge, question guard and task sweep, in Claude Code.

- start_nudge: the chat with the coordinator's name is told to load the
  hub-coordinator skill, at session start and on each prompt, until a Skill
  call or a typed /hub-coordinator loads it. A compaction starts over.
- delegate_nudge: in the coordinator, every few Read, Grep, Glob, Bash, Edit
  or Write calls on one prompt carry one line that asks whether to delegate.
- question_guard: while a live chat with the coordinator's name runs, a
  question dialog in any other chat is refused, and the reason gives the
  coordinator's address and asks for the whole question. The coordinator's
  own dialogs pass.
- task_sweep: a working or queued board row that has not moved for
  unchanged_hours (4 by default), or that has waited for something outside the
  board for outside_hours (8 by default), or, for a row somebody waits for,
  waited_hours (1 by default), goes to its own chat as due work
  (due_stalled.py), never as a line on a coordinator prompt. A row its chat
  leaves with no result goes to the coordinator later, as late work. Later rows, rows that wait
  on the user and steps that wait for other rows never go out that way. A row
  that waits on the user and holds up work is named for a question dialog at once, and
  on every prompt after that until a coordinator dialog names it. A dialog
  counts as it opens, so one the user dismisses counts too, and one that hub
  refuses does not. One that closes by itself counts only while the user is away. When
  the user is back after being away, which away_guard tells, their next prompt
  or dialog answer here names every waiting row that way, and from then on a
  row that holds up work is named until a dialog after that return names it.
  Any other new row shows once for the list. Which rows it showed is kept in
  its own state file, so a compaction does not show them again.
  While the chat is idle, hub's mod may submit a prompt from the periodic
  check (check_cli.py). That prompt takes the mark the check left, and names
  the rows the check found waiting on the user for hours, once.
- verify_claims: when a coordinator question dialog or reply end asks for a
  merge, push or delete because of a state, such as "CI passes", and no
  "Checked: <source>" tag matches a Read, Bash or SendMessage call recorded
  after the named chats last started, merged or pushed, the user sees a Not
  checked notice. Each chat's record keeps its last start and its last merge
  or push, and the coordinator's record its newest checks. The rules are in
  lib/hub/claims.py. With block_once on, the first miss in a prompt the user
  typed is refused instead. Topic chats are never checked.
- resume_first: when the coordinator starts a work agent (a type in
  owner_types, or none) or a new named chat with a `claude -n` launch in
  Bash, and the call's words name a closed named chat that was active in
  the last days, the first such call in a prompt the user typed is refused
  with those chats, so a chat that owned the work comes back instead. A chat
  whose working folder is gone is left out. A `chats
  find` or `chats resume` the coordinator ran itself in that prompt lets
  every start run, and so does the resend. The rules are in
  lib/hub/closed_chats.py. When the newest message the user typed names a
  step that runs out of time, such as a checkout slot that ends in 10
  minutes, each Agent start or `claude -n` launch of the coordinator's own
  carries a reminder to take that step first, until the next typed message
  or for 30 minutes at most. The check itself still runs, and the model
  judges whether the step really runs out of time. lib/hub/timed_steps.py
  finds such a message with plain word lists.
- idle_sweep: the coordinator's chats are the ones it started with a
  `claude -n` launch, brought back with chats resume, or sent work with the
  idle notice. The coordinator is never one of them. Their record is kept
  whatever the switch says, so chats dispose works with it off; the switch
  turns on only the reminders below. A prompt the user typed names those
  that the listing shows idle with no open task and no open wait. Any other
  prompt, such as a chat's message or idle notice, names only the chats whose
  own message or notice it carries and those idle for 30 minutes, and only
  when the coordinator sent them a step since they were last named
  (lib/hub/prompts.py tells the two apart). If a chat the rule covers got no
  next step, dialog or dispose in this prompt, the turn end is held once:
  after a typed prompt for every idle chat, else only for the chats that
  prompt named. A chat that stays open for a reason, after chats keep or its
  own hold answer, is left out of both until it works again, gets a step or
  is closed, and for 12 hours at most. A chat that is missing from the
  listing, as during its restart, stays the coordinator's for an hour. The
  coordinator decides by itself whether to close an idle chat. A send to one
  without the idle notice is refused once per chat in a prompt. Another
  message to that chat in the same reply is refused too, so the chat never
  gets them in the wrong order. A wait opens
  with a send that has the idle notice and ends with the chat's message or
  notice, when the chat is seen working, or five minutes later at the next
  check. It has no timer of its own. A prompt that hub's mod submits in
  this chat, such as a scheduled job, counts like any other prompt the user
  did not type.
  The rules are in lib/hub/idle_chats.py.
- roadmap: while a board row waits for others or for something outside the
  board, a typed coordinator prompt carries up to four news lines on what
  changed since the last typed prompt, or one line that counts the changes
  after the user was away. The reply puts them under its answer. The
  coordinator's own board task calls are taken in silently, from a snapshot
  before and after each call. A step that got free is named once, a step
  that needs a check is sent once, and again after the coordinator starts
  again or is compacted, and a chat that ended over 30 minutes ago
  with steps on the roadmap gets a cleanup line until a dialog names it.
  That state is kept in coordinator_roadmap.json. A free question is left to
  the lines about waiting rows. The waits are worked out in lib/hub/roadmap.py. An error in
  it costs only these lines.
- broadcast: after a main chat's SendMessage whose words carry a rule, such
  as "never" or "from now on", the chat is reminded to add it to its own
  section of the project ledger and pass it to every other running agent. A
  message to another chat's inbox (uds:) or to another session, such as a
  Remote Control one, is skipped, because the coordinator passes rules
  between chats. It moved here from a removed part, and files.MOVED_FLAGS
  carries the value an older install set there over to this switch.
- urgent_notice: when a main chat's message to the live coordinator goes
  through, starts with [urgent] or names a step that runs out, and the
  coordinator has a question dialog or a main-thread permission prompt open,
  the Mac shows one notification that names the sending chat. The message
  words never go into it. It runs in the sender's hook, because Claude Code
  holds the message back from the coordinator until the dialog closes. A
  message sent to one window's inbox counts only a dialog in that window.

Calls from a subagent carry agent_id and are left alone, except a Bash
launch of a new named chat by the coordinator's own agents, which
resume_first checks too, and a Bash call that runs the schedule's pick
step. Only the owner's click in the mod's dialog adds a job, so that call
is refused in every chat, even while the hooks sleep, when it could add
one: a proposed job waits, the same call could propose one, as with the
add verb anywhere in it, or the jobs can not be read. With no such job the
step changes nothing, so the call runs. The mod runs pick outside any tool
call, so no hook sees it. The hook reads the words of the call, so clearing
the tool-call marker does not help. The question guard refuses a topic
chat's dialog,
verify_claims.block_once, when on, refuses the coordinator's first
unchecked claim in a user prompt, and resume_first refuses its first fresh
start that names a closed chat. Any error lets the call run (the dispatcher
logs it; resume_first logs only the error's type). A slow or failing chat
listing lets the dialog open and leaves one line in the doctor log.

The part is on by default, so its hooks sleep while no chat has the
coordinator's name. Each chat that has it gets a mark, a file named for its
session in the state folder's coordinator_chats, that holds the chat's pid.
A chat whose pid hub can not find gets no mark. The mark is set or dropped
at session start and on each prompt, from the title in the hook input or
the chat's record, and dropped at session end. pre_check.sh starts Python
for a tool call only while a mark's pid runs as this user, and awake()
uses the same rule.
A prompt that carries a title always starts it, so a /rename in a running
chat wakes the hooks. This handler follows the same rule when another part
starts Python, so it never reads the chat listing while it sleeps. Each
session start drops the marks of chats that are gone.
"""
import fnmatch
import functools
import importlib.util
import json
import os
import re
import shlex
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import (board, claims, clock, closed_chats, files, idle_chats, mail, needs_you, prompts,  # noqa: E402
                 restart_answers, schedule, sessions, step_calls, timed_steps)

PART = "coordinator"
TIMED_STEP_SECONDS = 30 * 60  # a timed step counts as gone half an hour after the user typed it
SKILL = "hub-coordinator"
COUNTED = {"Bash", "Read", "Grep", "Glob", "Edit", "Write"}
URGENT = "[urgent]"  # the mark that tells the coordinator the user is waiting
MARKS = "coordinator_chats"  # pre_check.sh reads the same folder
VERIFY = f"{PART}.verify_claims"
RESUME_FIRST = f"{PART}.resume_first"
IDLE = f"{PART}.idle_sweep"
BROADCAST = f"{PART}.broadcast"
URGENT_NOTICE = f"{PART}.urgent_notice"
ROADMAP = f"{PART}.roadmap"
# Words that mark a message as one that carries a rule, a correction or a fact others need.
RULE = re.compile(
    r"\b(?:never|must|rule|stop|do not|don't|from now on|instead|only use|not allowed|always"
    r"|correction|turned out|found that|is actually)\b", re.I)
# What SendMessage says when the message went to another Claude session rather than an agent of this chat.
OTHER_SESSION = re.compile(r"Claude session|Remote Control|cloud session")
# The words of a call that runs the schedule's pick or add step, through hub's step or the schedule script
# itself, read after QUOTING takes out quotes and backslashes. A comma between the words covers a Python list,
# and a $ in place of the verb a verb in a variable. No word boundary comes before the first word, since a
# variable may stand right before it, as in "$E"schedule. pre_check.sh wakes the hooks for any Bash call with
# "pick" in it.
QUOTING = re.compile(r"\\\n|['\"\\]")  # what the shell takes out of a word, as in the setup guard
SCHEDULE_PICK = re.compile(r"schedule(?:_cli\.py)?(?:\s*,\s*|\s+)(?:pick\b|\$)")
SCHEDULE_ADD = re.compile(r"schedule(?:_cli\.py)?(?:\s*,\s*|\s+)(?:(?:add|bounds)\b|\$)")
# The add or range verb anywhere in the call, so a first word in a variable can not hide a proposal. It is
# lowercase only, since the pick step's answer is "Add". A range dialog's id starts with the range verb, so a pick
# of it counts too.
ADD_WORD = re.compile(r"\b(?:add|bounds)\b")
SCHEDULE_SCRIPT = "schedule_cli"  # a call that names the script and picks may propose through it
OWNER_TYPES = ["worker", "builder", "general-purpose", "claude"]  # the option's default
COUNTS_LOCK = os.path.join(sessions.FOLDER, "counts.lock")
CLAIM_CHARS = 80  # of a claim in the notice and the refusal
SWEEP_HOURS = 4  # the default of task_sweep.unchanged_hours, how long a working or queued row may stand still
OUTSIDE_HOURS = 8  # the default of task_sweep.outside_hours, for a row that waits for something outside the board
PUT_OFF = ", put off"  # the words for a row somebody waits for that its chat put off by its own choice
WAITED_HOURS = 1  # the default of task_sweep.waited_hours, for a row somebody waits for
SWEEP_HOURS_MOST = 720  # the top of the options' range, so a huge value in the file never hides a row
SWEEP_NAMED = 5  # steps a line names, the first ones
NEEDS_YOU_STATE = "coordinator_needs_you.json"  # the rows a line showed, the rows a dialog asked, the last return
NEEDS_YOU_CHARS = 200  # of a waiting row's question in a line
ROADMAP_STATE = "coordinator_roadmap.json"  # the free steps told, the steps shown, the snapshots of own calls
ROADMAP_LOCK = "coordinator_roadmap.lock"
CLEANUP_AFTER = 30 * 60  # a chat counts as ended this long after hub first saw it ended, so a restart asks nothing
CLEANUP_DAYS = 7  # a kept step is asked about again after this many days
BOARD_TASK = re.compile(r"\bboard\s+task\b")
PERIODIC = f"{PART}.task_sweep.periodic"
UPKEEP = f"{PART}.upkeep"  # the switch of the check that hands out due work, the periodic sweep included
PERIODIC_STATE = "coordinator_periodic.json"  # the periodic check's wakes, and the sweep a wake left due
PERIODIC_LOCK = "coordinator_periodic.lock"
PERIODIC_WAKES_A_DAY = 10  # the most wakes the check sends in a day
SUBHUB = "subhub"  # the part, and the key of the mark on a sub-hub's own record, which holds its domain
SUBHUB_SKILLS = ("hub-subhub", "hub:subhub")


def coordinator_name(flags):
    return flags.value(f"{PART}.name") or closed_chats.COORDINATOR_NAME


def is_coordinator(hook_input, flags, use_listing=True):
    return sessions.same_name(sessions.name_of(hook_input, use_listing=use_listing), coordinator_name(flags))


# marks: which chats have the coordinator's name, so the hooks of every other chat can sleep

def mark_path(session):
    session = sessions.SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(MARKS, session)) if session else None


def set_mark(session, data):
    """Mark the chat with its pid. A chat with no known pid gets no mark, since nothing could tell it ended."""
    path = mark_path(session)
    pid = data.get("pid")
    if not isinstance(pid, int) or pid < 1:
        drop_mark(session)
    elif path:
        files.write_text(path, f"{pid}\n")


def drop_mark(session):
    path = mark_path(session)
    try:
        if path:
            os.unlink(path)
    except FileNotFoundError:
        pass


def marked():
    folder = files.state_path(MARKS)
    try:
        return [name for name in os.listdir(folder) if sessions.SAFE_ID.sub("", name) == name]
    except (FileNotFoundError, NotADirectoryError):
        return []


def runs_as_this_user(pid):
    """Whether pid runs as this user, as kill -0 in pre_check.sh tells. A chat always runs as its user, so
    another user's process holds a reused pid, and the chat that had it is gone."""
    try:
        os.kill(pid, 0)
    except (OSError, OverflowError):
        return False
    return True


def awake():
    """Whether a marked chat may run now, by the rule pre_check.sh uses: its mark holds a pid that runs as this user."""
    for session in marked():
        try:
            with open(mark_path(session)) as handle:
                pid = handle.readline().strip()
        except OSError:
            continue
        if pid.isdigit() and runs_as_this_user(int(pid)):
            return True
    return False


def prune_marks():
    """Drop the marks of chats that ended, were renamed, or whose process no longer runs."""
    for session in marked():
        data = sessions.record(session)
        gone = not data or not data.get("coordinator")
        if gone or (data.get("pid") is not None and not sessions.is_alive(data)):
            drop_mark(session)


def text(flags, flag_id, **values):
    return flags.text(f"{PART}.{flag_id}").format(**values)


# bookkeeping paths

def patterns(flags):
    state = files.state_dir()
    found = []
    for pattern in flags.value(f"{PART}.delegate_nudge.allowed") or []:
        pattern = pattern.replace("{state}", state)
        found.append(os.path.join(files.home(), pattern[2:]) if pattern.startswith("~/") else pattern)
    return found


def full_path(path, cwd):
    if path.startswith("~/"):
        path = os.path.join(files.home(), path[2:])
    return os.path.normpath(os.path.join(cwd or "/", path))


def bookkeeping(path, cwd, flags):
    full = full_path(path, cwd)
    return any(fnmatch.fnmatchcase(full, pattern) for pattern in patterns(flags))


def bash_bookkeeping(command, cwd, flags):
    if step_calls.runs_step(command):
        return True
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    return any(bookkeeping(word, cwd, flags) for word in words if os.sep in word)


def delegate_nudge(hook_input, flags, answer):
    tool, tool_input = hook_input.get("tool_name"), hook_input.get("tool_input") or {}
    every = flags.value(f"{PART}.delegate_nudge.every")
    if not flags.runs(f"{PART}.delegate_nudge") or tool not in COUNTED or not isinstance(every, int) or every < 1:
        return
    session = hook_input.get("session_id")
    data = sessions.record(session)
    if not data or not data.get("coordinator"):
        return
    cwd = hook_input.get("cwd")
    if tool == "Bash":
        if bash_bookkeeping(str(tool_input.get("command") or ""), cwd, flags):
            return
    else:
        target = tool_input.get("file_path") or tool_input.get("path")
        if isinstance(target, str) and target and bookkeeping(target, cwd, flags):
            return
    with files.locked(COUNTS_LOCK):
        data = sessions.record(session) or {}
        count = int(data.get("prompt_calls") or 0) + 1
        sessions.update(session, prompt_calls=count)
    if count % every == 0:
        answer.add_context(text(flags, "delegate_nudge", name=coordinator_name(flags)))


def question_guard(hook_input, flags, answer):
    if not flags.runs(f"{PART}.question_guard"):
        return
    if is_coordinator(hook_input, flags):  # the coordinator's own dialogs reach the user
        return
    name = coordinator_name(flags)
    live = sessions.find_live(name, sessions.listing(), exclude=hook_input.get("session_id"))
    if live is None:  # none runs, or the listing failed
        return
    answer.signal(f"{PART}.question_guard", "blocked")
    answer.refuse(text(flags, "question_guard", name=name, address=live["address"], urgent=URGENT))


# verify_claims: a claim that asks for a step needs a recorded check after its chats last changed

def part_text(file_name, **values):
    """A text from the part's own folder, for the texts that belong to no flag of their own."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "text", file_name), encoding="utf-8") as handle:
        return files.fill_step(handle.read().strip()).format(**values)


def title_for_address(target):
    """The title of the chat whose inbox address or session is target, so a message's key names the chat.

    A target may be a "uds:" address, while records keep the bare socket path.
    """
    if target.startswith("uds:"):
        title = sessions.chat_at(target)
        if title:
            return title
    for data in sessions.records():
        if target in (data.get("address"), data.get("session")):
            return data.get("title")
    return None


def target_of(address):
    """What a SendMessage `to` names, with the session in place of an inbox address. The session still finds a chat
    that was renamed since its last prompt, while its record holds the old title."""
    return next((data["session"] for data in sessions.records()
                 if data.get("address") and address == "uds:" + data["address"]), address)


def note_call(hook_input, flags):
    """Keep a merge or push from any chat, and each coordinator Read, Bash or SendMessage as a check."""
    if not flags.runs(VERIFY):
        return
    session, tool = hook_input.get("session_id"), hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input") or {}
    now = clock.epoch()
    kind = claims.change_kind(tool_input.get("command")) if tool == "Bash" else None
    data = sessions.record(session)
    coordinator = bool(data and data.get("coordinator"))
    key = claims.check_key(tool, tool_input, title_for_address) if coordinator else None
    if not kind and not key:
        return
    with files.locked(COUNTS_LOCK):
        data = sessions.record(session)
        if data is None:
            return
        values = {"last_change": {"time": now, "kind": kind}} if kind else {}
        if key:
            values["checks"] = claims.with_check(data.get("checks"), {"time": now, "tool": tool, "key": key})
        sessions.update(session, **values)


def latest(times):
    """The latest (time, phrase) of the changes that make older checks stale, or (0, None)."""
    found = [(at, phrase) for at, phrase in times if isinstance(at, (int, float))]
    return max(found, key=lambda item: item[0]) if found else (0, None)


def changes(name, data):
    start = data.get("last_start") if isinstance(data.get("last_start"), dict) else {}
    change = data.get("last_change") if isinstance(data.get("last_change"), dict) else {}
    return [(start.get("time"), f"{name} started"), (change.get("time"), f"{name} ran a {change.get('kind')}")]


def misses(session, data, found):
    """(claim, since) for each claim that no fresh recorded check backs."""
    others = {item.get("title"): item for item in sessions.records()
              if item.get("session") != session and isinstance(item.get("title"), str) and item.get("title")}
    missed = []
    for claim, scope in found:
        if claims.unverified(scope):
            continue
        sources = claims.tags(scope)
        times = changes("this chat", data)[:1]
        for name in claims.named(" ".join([claim, *sources]), others):
            times += changes(name, others[name])
        after, phrase = latest(times)
        if not claims.backed(sources, data.get("checks"), after):
            since = f"{phrase} at {clock.hour_minute(after)}" if phrase else "this chat started"
            missed.append((claim, since))
    return missed


def short(claim):
    claim = " ".join(claim.split())
    return claim if len(claim) <= CLAIM_CHARS else claim[:CLAIM_CHARS - 3].rstrip() + "..."


def verify(hook_input, flags, answer, found, refusal_text):
    """Label the first claim no fresh check backs, or with block_once refuse once per user prompt."""
    if not found or not flags.runs(VERIFY):
        return
    session = hook_input.get("session_id")
    data = sessions.record(session)
    if not data or not data.get("coordinator"):  # topic chats, and an unreadable record, pass
        return
    missed = misses(session, data, found)
    if not missed:
        return
    claim, since = short(missed[0][0]), missed[0][1]
    once = flags.runs(f"{VERIFY}.block_once") and not hook_input.get("stop_hook_active")
    if once:
        with files.locked(COUNTS_LOCK):
            data = sessions.record(session) or {}
            once = not data.get("verify_refused") and sessions.update(session, verify_refused=True) is not None
    if once:
        answer.refuse(part_text(refusal_text, claim=claim, since=since))
    else:
        answer.notify(text(flags, "verify_claims", claim=claim, since=since))


def verify_claims(event, hook_input, flags, answer):
    """The claim check on a coordinator question dialog or reply end. A bad record or text lets the call run."""
    try:
        if event == "Stop":
            found = claims.reply_claims(str(hook_input.get("last_assistant_message") or ""))
            verify(hook_input, flags, answer, found, "verify_stop.md")
        elif event == "PreToolUse" and hook_input.get("tool_name") == "AskUserQuestion":
            verify(hook_input, flags, answer, claims.dialog_claims(hook_input.get("tool_input")), "verify_refusal.md")
        elif event == "PreToolUse":
            note_call(hook_input, flags)
    except (OSError, ValueError, TypeError, KeyError):
        return


# resume_first: a closed chat that owned the work comes back before a fresh one starts

def fresh_start(hook_input, flags):
    """The words of a call that starts fresh work, or None: a work agent, or a Bash launch of a new named chat."""
    tool_input = hook_input.get("tool_input") or {}
    if hook_input.get("tool_name") == "Bash":
        return closed_chats.fresh_launch(tool_input.get("command"))
    if hook_input.get("tool_name") != "Agent" or hook_input.get("agent_id"):
        return None
    kind = tool_input.get("subagent_type")
    owner_types = flags.value(f"{RESUME_FIRST}.owner_types")
    if kind and kind not in (owner_types if isinstance(owner_types, list) else OWNER_TYPES):
        return None
    return " ".join(str(tool_input.get(key) or "") for key in ("description", "prompt"))


def looked(hook_input):
    """Whether this is the coordinator's own Bash call of chats find or chats resume."""
    command = (hook_input.get("tool_input") or {}).get("command")
    return hook_input.get("tool_name") == "Bash" and not hook_input.get("agent_id") and step_calls.looked(command)


def pass_mark(session):
    """Set the mark that lets fresh starts run for the rest of the prompt. True when this call set it."""
    with files.locked(COUNTS_LOCK):
        data = sessions.record(session) or {}
        return not data.get("resume_first_passed") and sessions.update(session, resume_first_passed=True) is not None


def check_resume_first(hook_input, flags, answer):
    session = hook_input.get("session_id")
    data = sessions.record(session)
    if not data or not data.get("coordinator") or data.get("resume_first_passed"):
        return
    if looked(hook_input):
        pass_mark(session)
        return
    words = fresh_start(hook_input, flags)
    if words is None:
        return
    days = flags.value(f"{RESUME_FIRST}.days")
    days = days if isinstance(days, int) and not isinstance(days, bool) and days > 0 else closed_chats.DAYS
    listed = sessions.listing()
    if listed is None:  # with no listing, every running chat would show as closed
        return
    now = clock.epoch()
    call = closed_chats.call_words(words)
    found = closed_chats.closed_chats(closed_chats.projects_folder(), now, call, closed_chats.live_names(listed),
                                      days, coordinator_name(flags))
    # Only a closed chat the call names stops it. ranked also adds recent chats the call does not name, for chats find.
    # A chat whose folder is gone, such as a test run in a temp folder, could not come back where it ran.
    rows = [row for row in found if closed_chats.names_call(row["name"], call) and os.path.isdir(row["cwd"])]
    if not rows or not pass_mark(session):
        return
    answer.signal(RESUME_FIRST, "blocked")
    answer.refuse(text(flags, "resume_first", chats="; ".join(closed_chats.row_line(row, now) for row in rows),
                       switch=RESUME_FIRST))


def timed_step_first(hook_input, answer):
    """A start of the coordinator's own, an Agent call or a `claude -n` launch, carries a reminder while the user's
    newest typed message seems to name a step that runs out of time and is at most 30 minutes old. The reminder is
    only a hint. The model judges the words, and the check for closed chats that may own the work still runs."""
    data = sessions.record(hook_input.get("session_id"))
    phrase = data.get("timed_step") if data and data.get("coordinator") else None
    typed = data.get("timed_step_time") if data else None
    if not phrase or not isinstance(phrase, str) or not isinstance(typed, (int, float)):
        return
    if clock.epoch() - typed > TIMED_STEP_SECONDS:  # half an hour on, the step is done or too late
        return
    tool_input = hook_input.get("tool_input") or {}
    starts = hook_input.get("tool_name") == "Agent" or closed_chats.fresh_launch(tool_input.get("command")) is not None
    if starts and not hook_input.get("agent_id"):
        answer.add_context(part_text("timed_step_first.md", words=phrase))


def resume_first(hook_input, flags, answer):
    """The look-first check on a coordinator's Agent or Bash call, then the timed step reminder. Any error lets the
    call run. Each runs on its own, so a failed reminder never skips the routing check.

    Its log line holds the error's type only, since a message could quote a transcript."""
    if hook_input.get("tool_name") not in ("Agent", "Bash") or not flags.runs(RESUME_FIRST) or not awake():
        return
    for check in (lambda: check_resume_first(hook_input, flags, answer), lambda: timed_step_first(hook_input, answer)):
        try:
            check()
        except Exception as error:  # noqa: BLE001, the call runs whatever went wrong
            try:
                line = f"{clock.stamp()} {RESUME_FIRST} {type(error).__name__}\n"
                files.append_text(files.state_path("errors.log"), line)
            except OSError:
                pass


def may_add_a_job(command):
    """Whether the call holds the words of the pick step while it could add a job or a range: a proposed job or
    range waits for the owner's answer, or the same call could propose one, which a call with the add or range verb
    anywhere counts as. With neither waiting the step changes nothing. A failed read of the jobs counts as a waiting
    job."""
    if "pick" not in command:
        return False
    plain = QUOTING.sub("", command)
    if not SCHEDULE_PICK.search(plain):
        return False
    if SCHEDULE_ADD.search(plain) or ADD_WORD.search(plain) or SCHEDULE_SCRIPT in plain:
        return True
    try:
        return any(event.get("proposed") or event.get("proposed_bounds") for event in schedule.read_events())
    except Exception:  # noqa: BLE001, the guard stays strict when it can not tell
        return True


def schedule_pick_guard(hook_input, answer):
    """Refuses a Bash call that runs the schedule's pick step while it could add a job, in any chat or agent."""
    if hook_input.get("tool_name") != "Bash":
        return
    command = (hook_input.get("tool_input") or {}).get("command")
    if isinstance(command, str) and may_add_a_job(command):
        answer.refuse(part_text("schedule_pick_refusal.md"))


def start_nudge(event, hook_input, flags, answer, data):
    if not data or not data.get("coordinator") or data.get("skill_loaded"):
        return
    if flags.runs(f"{PART}.start_nudge"):
        answer.add_context(text(flags, "start_nudge", name=coordinator_name(flags)))


def subhub_text(file_name, **values):
    """A line from the subhub part's text folder, with hub's step and the values filled in."""
    path = os.path.join(files.PARTS_DIR, SUBHUB, "text", file_name)
    with open(path, encoding="utf-8") as handle:
        return files.fill_step(handle.read().strip()).format(**values)


def subhub_lines(event, flags, answer, data):
    """In a chat whose record carries the sub-hub mark: the start line until it loads hub-subhub, and on each prompt
    the empty-group line while the part is off or no open topic has its domain. Both are lines and block nothing."""
    domain = (data or {}).get(SUBHUB)
    if not isinstance(domain, str) or not domain:
        return
    if flags.runs(SUBHUB) and not data.get("subhub_loaded"):
        answer.add_context(subhub_text("subhub_start.md", name=domain))
    if event == "UserPromptSubmit" and not (flags.runs(SUBHUB) and domain_names(domain)):
        answer.add_context(subhub_text("subhub_empty.md"))


def schedule_start_line(flags, answer):
    """The coordinator's start line about hub's schedule, when it holds a job that runs or an open run."""
    if not flags.runs(f"{PART}.schedule"):
        return
    try:
        now = clock.epoch()
        events, fires = schedule.read_events(), schedule.read_fires()
        approved = [event for event in events if not event.get("proposed") and not event.get("paused")
                    and not schedule.once_over(event, fires)]
        unfinished = schedule.unfinished_runs(fires, events, now)
        if not approved and not unfinished:
            return
        upcoming = schedule.next_run(approved, now)
        answer.add_context(text(flags, "schedule", count=len(approved), open=len(unfinished),
                                next=schedule.slot_text(upcoming) if upcoming else "-"))
    except (OSError, ValueError, KeyError) as error:
        files.append_text(files.state_path("errors.log"), f"{clock.stamp()} {PART}.schedule {type(error).__name__}\n")


def option_hours(flags, option, default):
    """The hours a task_sweep option holds, at most SWEEP_HOURS_MOST, or the default when its value is not a number
    above 0."""
    return min(mail.number(flags, f"{PART}.task_sweep.{option}", default) or default, SWEEP_HOURS_MOST)


def stand_still_hours(flags):
    """How long a row may stand still before its chat gets it: working or queued, waiting for something outside, and
    a row somebody waits for."""
    return {"working": option_hours(flags, "unchanged_hours", SWEEP_HOURS),
            "outside": option_hours(flags, "outside_hours", OUTSIDE_HOURS),
            "waited": option_hours(flags, "waited_hours", WAITED_HOURS)}


def checked_at(task):
    """When the row's chat last marked it checked, or 0."""
    checked = task.get("checked")
    return checked["at"] if isinstance(checked, dict) and isinstance(checked.get("at"), (int, float)) else 0


def waits_on_question(task, ledgers):
    """Whether the row waits on a row that waits on the user."""
    def state_of(link):
        return next((row["state"] for row in ledgers.get(link.get("session"), (0, []))[1]
                     if row["text"] == link.get("text")), "")
    return any(state_of(link) == "needs_you" for link in (task.get("waits") or {}).get("left", []))


def put_off_at(task, ledgers):
    """When its chat put off a row somebody waits for by its own choice, or 0. The chat parked it as later, or left
    it queued to wait for other rows, and has not marked it checked since with the user's words as the reason. A
    row that waits on a question to the user is not put off. Nor is a working row, even one on a stacked branch
    whose base is still open."""
    waits = task.get("waits") or {}
    parked = task["state"] == "later"
    held = task["state"] == "queued" and bool(waits.get("left")) and not waits_on_question(task, ledgers)
    at = max(task["time"], waits.get("since", 0)) if parked or held else 0
    return at if task.get("waited") and at and checked_at(task) < at else 0


def sweep_age(task, at, hours, since=0, put_off=0):
    """How long the row stood still, what it waits for outside the board, and how long it may, as (seconds, words,
    hours). It counts from the latest of a move, the wait's start, the last checked and since, the time a round
    carried the row along before its time. Later rows, every row that waits on the user, also one with an outside
    wait, and steps that wait for other rows give (0, "", 0), since they wait by design. A step that got free counts
    from then. A row somebody waits for may stand still for waited hours, also while it waits for something
    outside, and also when its chat put it off by its own choice (put_off_at), counted from then."""
    waits = task.get("waits") or {}
    if put_off:
        return at - max(put_off, checked_at(task), since), PUT_OFF, hours["waited"]
    if task["state"] not in ("working", "queued") or waits.get("left"):
        return 0, "", 0
    start = max(checked_at(task), since)
    waited = hours["waited"] if task.get("waited") else None
    outside = (task.get("after") or {}).get("outside") if waits.get("state") in ("waits", "look") else None
    if outside:
        return at - max(outside["since"], start), f", waits for {outside['text']}", waited or hours["outside"]
    if waits.get("state") == "waits":
        return 0, "", 0
    return at - max(task["time"], waits.get("since", 0), start), "", waited or hours["working"]


def due_tasks(ledgers, at, hours, carried):
    """{session: [(age, task, outside wait, due)]}: each chat's open rows that can fall due (sweep_age), the rows
    somebody waits for first, then the oldest, with whether each stood still past its time. carried is
    {session: {row: when a round carried it along}}."""
    def aged(session, task):
        age, wait, limit = sweep_age(task, at, hours, carried.get(session, {}).get(task["text"], 0),
                                     put_off_at(task, ledgers))
        return age, task, wait, limit, age >= limit * 3600
    rows = {session: sorted([row for row in map(lambda task: aged(session, task), tasks) if row[3]],
                            key=lambda row: (not row[1].get("waited"), -row[0]))
            for session, (_, tasks) in sorted(ledgers.items())}
    return {session: [(age, task, wait, due) for age, task, wait, _, due in found]
            for session, found in rows.items() if found}


def named_tasks(found, label):
    named = [label(item) for item in found[:SWEEP_NAMED]]
    return named + ([f"and {len(found) - SWEEP_NAMED} more"] if len(found) > SWEEP_NAMED else [])


def all_waiting_rows(ledgers):
    """Every row that waits on the user, put off or not, as (session, row)."""
    return [(session, task) for session, tasks in sorted(ledgers.items()) for task in tasks
            if task["state"] == "needs_you"]


def waiting_rows(at, ledgers=None):
    """The rows that wait on the user now, oldest wait first, as (session, row), and what each holds up (held_up).
    A row put off to a later time is left out until then. ledgers is {session: rows}, read here when not given."""
    if ledgers is None:
        ledgers = {session: tasks for session, (_, tasks) in board.task_ledgers().items()}
    rows = needs_you.counted(all_waiting_rows(ledgers), at)
    return sorted(rows, key=lambda item: needs_you.waiting_since(item[1], at)), board.held_up(ledgers)


def row_key(session, task):
    return [session, task["text"], task.get("asked", task["time"])]


def holds_up(session, task, held):
    """The steps a waiting row holds up, as 'chat "step"' sorted by chat and step and joined by commas, or "" when it
    holds up none. Only the chats of these steps get their names looked up."""
    steps = sorted((board.chat_name(step_session), step)
                   for step_session, step in held.get((session, task["text"]), []))
    return ", ".join(named_tasks(steps, lambda step: f'{step[0]} "{step[1]}"'))


def clock_time(at):
    return time.strftime("%H:%M", time.localtime(at))


def text_row(file_name, key, **values):
    """One row of a key=text table in the part's own folder, filled with values."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "text", file_name), encoding="utf-8") as handle:
        rows = dict(line.split("=", 1) for line in files.fill_step(handle.read().strip()).splitlines() if "=" in line)
    return rows[key].format(**values)


def source_dialogs(last):
    """{row key: when a coordinator dialog last named the row} for the rows with a source, from the stored pairs."""
    pairs = last.get("source_asked") if isinstance(last.get("source_asked"), list) else []
    return {tuple(pair[0]): pair[1] for pair in pairs if isinstance(pair, list) and len(pair) == 2
            and isinstance(pair[0], list) and all(isinstance(part, (str, int, float)) for part in pair[0])
            and isinstance(pair[1], (int, float))}


def source_part(session, task, source_asked):
    """Where a waiting row's answer would show and whether its chat read it since the last dialog that named the row,
    or "" for a row with no source. With no dialog yet, the ask counts as the read. A read that is not fresh sends
    the row to its chat first, or brings that chat back once it has ended."""
    if not task.get("source") or task["source"].strip().lower() == board.USER_SOURCE:
        return ""
    chat, read_at = board.chat_name(session), checked_at(task)
    dialog = source_asked.get(tuple(row_key(session, task)))
    if dialog is None or read_at > dialog:
        read_at = read_at if dialog is not None else max(read_at, task.get("asked", task["time"]))
        return ", and " + text_row("row_source.md", "fresh", source=task["source"], chat=chat, time=clock_time(read_at))
    key = "closed" if board.chats_ended({session}) else "stale"
    return ", and " + text_row("row_source.md", key, source=task["source"], chat=chat, time=clock_time(dialog),
                               session=session)


def new_row_text(session, task, held, source_asked):
    """One waiting row in full: its name, chat, question and options, why it needs a look before its turn, where its
    answer would show and whether it was read there (source_part), the steps it holds up, and, on an approval row,
    each option that sends a text. The text never goes into the line, so a row takes the same room for a long text
    as for a short one. The coordinator reads the text whole in board --json."""
    options = ", ".join(f'"{option["label"]}" ({option["leads"]})' if option.get("leads") else f'"{option["label"]}"'
                        for option in task.get("options", []))
    question = board.clean(task.get("question"), NEEDS_YOU_CHARS)
    reason = board.look_reason(task, words_for_user=False)
    look = f", and it needs a look first, because {reason}" if reason else ""
    steps = holds_up(session, task, held)
    blocks = f", and it holds up {steps}" if steps else ""
    sends = task.get("kind") == "approval"
    texts = "".join(" " + part_text("option_text.md", label=option["label"])
                    for option in task.get("options", []) if sends and option.get("preview"))
    return (f'"{task["text"]}" from {board.chat_name(session)}, asking "{question}", with the options '
            f'{options}{look}{source_part(session, task, source_asked)}{blocks}{texts}')


def named_in(rows, words):
    """The rows whose name the words hold as whole words, such as a dialog's questions."""
    return [row for row in rows if re.search(needs_you.name_pattern(row[1]["text"]), needs_you.plain(words))]


def needs_you_state():
    last = board.read(files.state_path(NEEDS_YOU_STATE))
    return last if isinstance(last, dict) else {}


def told_keys(last, key):
    return last[key] if isinstance(last.get(key), list) else []


def row_told(last, key, holds):
    """Whether a waiting row counts as told: one that holds up work once a dialog asked it, any other once a line
    named it. The held list of an older hub is not read, since a line that named a row for a dialog did not ask it."""
    return key in told_keys(last, "asked" if holds else "named")


def dialog_words(tool_input):
    """A dialog's questions, headers, option labels and descriptions as one text, a space between each, so a name
    at the start of a line is a whole word."""
    listed = tool_input.get("questions") if isinstance(tool_input, dict) else None
    questions = [question for question in listed if isinstance(question, dict)] if isinstance(listed, list) else []
    options = [option for question in questions if isinstance(question.get("options"), list)
               for option in question["options"] if isinstance(option, dict)]
    fields = [question.get(key) for question in questions for key in ("question", "header")] + \
        [option.get(key) for option in options for key in ("label", "description")]
    return " ".join(field for field in fields if isinstance(field, str))


def sweep_runs_here(hook_input, flags):
    return bool((sessions.record(hook_input.get("session_id")) or {}).get("coordinator")
                and flags.runs(f"{PART}.task_sweep"))


def asked_with_dialog(hook_input, last):
    """The asked rows that still hold up work, and the rows that hold up work which this dialog names and no dialog
    asked yet. A row that holds up nothing is left out, since a dialog may hold its name by chance."""
    rows, held = waiting_rows(board.now())
    holding = [row for row in rows if (row[0], row[1]["text"]) in held]
    asked = [key for key in told_keys(last, "asked") if key in [row_key(*row) for row in holding]]
    added = [row_key(*row) for row in named_in(holding, dialog_words(hook_input.get("tool_input")))
             if row_key(*row) not in asked]
    return asked, added


def note_dialog_opens(hook_input, flags, final):
    """A coordinator dialog that every part let through counts as it opens, so one the user dismisses counts, since
    no PostToolUse may come for it. A refused dialog, or one that waits on a permission question, counts only when
    it is answered. A second run of the same call, as when two copies of hub load, keeps the rows the first added."""
    if final.refusal is not None or final.question is not None or not sweep_runs_here(hook_input, flags):
        return
    last = needs_you_state()
    asked, added = asked_with_dialog(hook_input, last)
    call = hook_input.get("tool_use_id")
    opened = last.get("open_dialog") if isinstance(last.get("open_dialog"), dict) else {}
    earlier = opened.get("added") if call and opened.get("id") == call and isinstance(opened.get("added"), list) else []
    board.write(files.state_path(NEEDS_YOU_STATE),
                dict(last, asked=asked + added, open_dialog={"id": call, "added": earlier + added},
                     source_asked=source_asked_after(hook_input, last)))


def source_asked_after(hook_input, last):
    """The stored dialog times plus this dialog's. Each waiting row with a source that this dialog names gets now,
    also a row that holds up nothing, since a chance match costs one more read and never a missed one. Pairs whose
    row no longer waits are dropped."""
    waiting = all_waiting_rows({session: tasks for session, (_, tasks) in board.task_ledgers().items()})
    keys = [row_key(*row) for row in waiting]
    named = [row_key(*row) for row in named_in([row for row in waiting if row[1].get("source")],
                                                dialog_words(hook_input.get("tool_input")))]
    kept = [[list(key), at] for key, at in source_dialogs(last).items() if list(key) in keys and list(key) not in named]
    return kept + [[key, board.now()] for key in named]


def note_dialog_closes(hook_input, flags):
    """An answered coordinator dialog counts. One that closed by itself counts only while the user is away, since
    only their return names its rows again. Else the rows its opening added are named for a dialog again."""
    if not sweep_runs_here(hook_input, flags):
        return
    last = needs_you_state()
    asked, added = asked_with_dialog(hook_input, last)
    response = hook_input.get("tool_response")
    if not (isinstance(response, dict) and response.get("afkTimeoutMs")) or user_is_away(flags):
        board.write(files.state_path(NEEDS_YOU_STATE), dict(last, asked=asked + added))
        return
    opened = last.get("open_dialog") if isinstance(last.get("open_dialog"), dict) else {}
    undone = opened.get("added") if opened.get("id") == hook_input.get("tool_use_id") else []
    undone = undone if isinstance(undone, list) else []
    board.write(files.state_path(NEEDS_YOU_STATE), dict(last, asked=[key for key in asked if key not in undone]))


def needs_you_lines(at, came_back=None, asked=""):
    """The lines about rows that wait on the user.

    came_back is when the user last came back, on their own prompt or answer, else None. A return no line told yet
    names every row for a dialog, the ones that hold up work first, but none that asked, a dialog's words, holds.
    Such a row counts as told only when a line told it before, since the dialog may have asked something else.
    A return keeps as asked only the rows that hold up work and that asked names, so the others are named again on
    each later prompt until a dialog asks them. With no such return, a row that holds up work is named for a
    dialog on every prompt until a coordinator dialog names it (note_dialog_opens), and any other new row shows
    once for the list. Keys this step does not know stay in the state."""
    last = needs_you_state()
    told = {key: told_keys(last, key) for key in ("named", "asked")}
    told_return = last["returned"] if isinstance(last.get("returned"), (int, float)) else 0
    ledgers = {session: tasks for session, (_, tasks) in board.task_ledgers().items()}
    rows, held = waiting_rows(at, ledgers)
    holding = [row for row in rows if (row[0], row[1]["text"]) in held]
    others = [row for row in rows if row not in holding]
    skipped = []
    if came_back and came_back != told_return:
        skipped = named_in(rows, asked)
        dialog = [row for row in holding + others if row not in skipped]
        listed = []
        still_asked = [row_key(*row) for row in skipped if row in holding]
    else:
        dialog = [row for row in holding if not row_told(last, row_key(*row), True)]
        listed = [row for row in others if not row_told(last, row_key(*row), False)]
        still_asked = [key for key in told["asked"] if key in [row_key(*row) for row in holding]]
    shown = [row_key(*row) for row in rows if row not in skipped or row_key(*row) in told["named"]]
    settled, source_told = settled_lines(last, ledgers)
    board.write(files.state_path(NEEDS_YOU_STATE),
                dict(last, named=shown, asked=still_asked, returned=came_back or told_return, source_told=source_told))
    source_asked = source_dialogs(last)
    return [part_text(name, rows="; ".join(new_row_text(*row, held, source_asked) for row in named))
            for name, named in (("ask_now.md", dialog), ("needs_you_new.md", listed)) if named] + settled


def settled_lines(last, ledgers):
    """A line for each row that the reply watch dropped as settled at its source and no line has told yet, plus the
    told keys to keep. A key is the row's key and the time it was dropped, so a row reopened and settled again is
    told again. A key goes once its row leaves the ledgers."""
    told = told_keys(last, "source_told")
    found = [(session, task, row_key(session, task) + [task["time"]]) for session, tasks in sorted(ledgers.items())
             for task in tasks if task["state"] == "dropped" and task.get("settled")]
    lines = []
    for session, task, key in found:
        if key not in told:
            chat = board.chat_name(session)
            quoted = f"{shlex.quote(task['text'])} --chat {shlex.quote(chat)}"
            lines.append(part_text("settled_at_source.md", row=task["text"], chat=chat, source=task.get("source", ""),
                                   said=task["settled"], quoted=quoted))
    return lines, [key for _, _, key in found]


def user_came_back(hook_input, flags):
    """When the user last came back, as away_guard tells it, or None when this is no sign of the user. The away state
    is brought up to date here too, because this part may run before away_guard."""
    response = hook_input.get("tool_response")
    if hook_input.get("hook_event_name") == "PostToolUse":
        if isinstance(response, dict) and response.get("afkTimeoutMs"):  # the dialog closed by itself
            return None
    elif not prompts.from_user(hook_input) \
            or sessions.is_print_run((sessions.record(hook_input.get("session_id")) or {}).get("args")):
        return None
    if not flags.runs("away_guard"):
        return 0
    away = away_module()
    return away.user_is_here(away.Options.from_values(flags.value), prompt="prompt" in hook_input)


def away_module():
    spec = importlib.util.spec_from_file_location(
        "hub_coordinator_away", os.path.join(files.PARTS_DIR, "away_guard", "away.py"))
    away = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(away)
    return away


def user_is_away(flags):
    """Whether away_guard runs and the user's next prompt or answer will count as a return: an away state is set,
    or they have been silent over the idle limit. Quiet hours alone bring no return, so they do not count."""
    if not flags.runs("away_guard"):
        return False
    away, now = away_module(), clock.epoch()
    silent = now - away.last_active().get("at", now) > away.Options.from_values(flags.value).idle_minutes * 60
    return silent or away.flag(now) is not None


def answer_after_return(hook_input, flags, answer):
    """The user's answer to a dialog in the coordinator chat may be the first sign that they are back."""
    came_back = user_came_back(hook_input, flags)
    if not came_back or not (sessions.record(hook_input.get("session_id")) or {}).get("coordinator") \
            or not flags.runs(f"{PART}.task_sweep"):
        return
    last = board.read(files.state_path(NEEDS_YOU_STATE))
    if isinstance(last, dict) and last.get("returned") == came_back:
        return
    answer.add_context(" ".join(needs_you_lines(board.now(), came_back, dialog_words(hook_input.get("tool_input")))))


def old_copy_line(session, flags, answer, came_back):
    """Offer the user a restart when a newer hub replaced the copy this chat runs, once and again at each return.

    While restart.after_update runs, the periodic check restarts this chat itself, so there is no line."""
    from hub import apply, newest
    if came_back is None or flags.runs("restart.after_update") or not apply.replaced():
        return
    told = [newest.manifest_version(files.PLUGIN_ROOT), came_back]
    if (sessions.record(session) or {}).get("old_copy_told") != told:
        answer.add_context(part_text("old_copy_offer.md", version=told[0]))
        sessions.update(session, old_copy_told=told)


def due_mark(state):
    """The sweep a wake of the periodic check left due, or None."""
    due = state.get("due") if isinstance(state, dict) else None
    return due if isinstance(due, dict) else None


def periodic_mark(flags):
    """The sweep the periodic check left due, or None, read without the lock and left in place."""
    return due_mark(board.read(files.state_path(PERIODIC_STATE))) if flags.runs(PERIODIC) else None


def take_periodic_mark(mark):
    """Whether this prompt took the sweep the periodic check left due. It takes it under the lock, so only one prompt
    runs it, and only while the state still holds the mark this prompt read: when another prompt took it, or a newer
    wake left a new one, the new one stays for its own prompt."""
    path = files.state_path(PERIODIC_STATE)
    with files.locked(PERIODIC_LOCK):
        state = board.read(path)
        if due_mark(state) != mark:
            return False
        board.write(path, {key: value for key, value in state.items() if key != "due"})
    return True


def forced_lines(mark, at, lines):
    """The lines that name, for a dialog, the rows the periodic check found waiting for every_hours, leaving out those
    the lines already name. Only those rows, so the text's "waited on the list for hours" stays true."""
    keys = mark.get("rows") if isinstance(mark.get("rows"), list) else []
    rows, held = waiting_rows(at) if keys else ([], {})
    shown = " ".join(lines)
    source_asked = source_dialogs(needs_you_state()) if keys else {}
    forced = [row for row in rows if row_key(*row) in keys and new_row_text(*row, held, source_asked) not in shown]
    return [part_text("ask_now.md", rows="; ".join(new_row_text(*row, held, source_asked) for row in forced))] \
        if forced else []


def task_sweep(session, flags, answer, came_back):
    """The lines for rows that wait on the user on a coordinator prompt (needs_you_lines). When the periodic check
    left a sweep due, the prompt also names the rows it found, once. Stalled rows go to their own chats as due work
    (due_stalled.py), so no line here names them. needs_you_lines saves its rows as told, so it runs last of the steps
    that may fail together, and its lines come even when the mark can not be taken."""
    if not flags.runs(f"{PART}.task_sweep"):
        return
    try:  # a bad ledger or state file leaves the line out, never the coordinator's other lines
        at = board.now()
        mark = periodic_mark(flags)
        lines = needs_you_lines(at, came_back)
    except (OSError, ValueError, TypeError, KeyError):
        return
    line = " ".join(lines + marked_lines(mark, at, lines))
    if line:
        answer.add_context(line)


def marked_lines(mark, at, lines):
    """The forced lines, once this prompt takes the mark. With no mark, or when this prompt does not take it (another
    prompt took it, a newer wake replaced it, or an error), none. A mark not taken stays for a later prompt."""
    if mark is None:
        return []
    try:
        forced = forced_lines(mark, at, lines)
        if take_periodic_mark(mark):
            return forced
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return []


# answer_match: the user answers a waiting row by typing its name in the coordinator chat

def row_names(rows):
    return ", ".join(f'"{task["text"]}" ({board.chat_name(session)})' for session, task in rows)


def record_answers(ledgers, answers, at):
    """Record each answer in its chat's rows, in memory only. Returns the forward lines and the changed chats."""
    lines, changed = [], []
    for session, task, words, pick in answers:
        ledgers[session], line = board.take_answer(ledgers[session], session, task, words, needs_you.TYPED_BY, at, pick,
                                                   typed=True)
        lines.append(line)
        changed += [] if session in changed else [session]
    return lines, changed


def question_signals(prompt, ledgers, at):
    """The signal names the typed answers give, read from the rows before they change."""
    outcome = needs_you.match(prompt, all_waiting_rows(ledgers), at)
    if outcome[0] != "answers":
        return []
    hours = board.question_hours()
    return [board.question_signal("answer", task, at, hours, not pick and needs_you.says_later(task, words))
            for _session, task, words, pick in outcome[1]]


def match_lines(prompt, ledgers, at):
    """The lines for one typed prompt and the chats whose rows changed in memory: a forward line per answer, else
    the several or the unclear line and the typed time, then the rows still open. Nothing is written here, so a
    line that fails leaves every row as it was."""
    outcome = needs_you.match(prompt, all_waiting_rows(ledgers), at)
    lines, changed = record_answers(ledgers, outcome[1], at) if outcome[0] == "answers" else ([], [])
    if outcome[0] == "several":
        lines.append(part_text("answer_several.md", names=row_names(outcome[1])))
    still_open = needs_you.counted(all_waiting_rows(ledgers), at)
    if outcome[0] == "unclear":
        lines.append(part_text("answer_unclear.md", reply=board.clean(needs_you.plain(prompt), board.TEXT_CHARS),
                               names=row_names(still_open)))
    if outcome[0] != "answers":
        lines.append(part_text("answer_typed_at.md", time=mail.time_of(at)))
    if still_open:
        lines.append(part_text("answer_still_open.md", names=row_names(still_open)))
    return lines, changed


def answer_match(hook_input, flags, answer):
    """Match the user's own typed prompt to the waiting rows. It never blocks the prompt, and an error, such as
    a broken ledger or a busy lock, leaves the lines out."""
    prompt = hook_input.get("prompt")
    if not flags.runs(f"{PART}.answer_match") or not isinstance(prompt, str) \
            or not prompts.from_user(hook_input):
        return
    try:
        with board.tasks_locked():
            at = board.now()
            ledgers = {session: tasks for session, (_, tasks) in board.task_ledgers().items()}
            paced = question_signals(prompts.typed_part(prompt), ledgers, at)
            lines, changed = match_lines(prompts.typed_part(prompt), ledgers, at)
            for session in changed:  # written last, once every line is built
                board.write_ledger(session, ledgers[session])
            board.log_question_signals(paced)
    except (OSError, ValueError, TypeError, KeyError):
        return
    if lines:
        answer.add_context(" ".join(lines))


# roadmap: the steps that wait on each other, told as short news lines under the reply

def roadmap_state():
    """The saved roadmap state as a dict, {} when it is missing or can not be read."""
    last = board.read(files.state_path(ROADMAP_STATE))
    return last if isinstance(last, dict) else {}


def tell_free_steps(ledgers, answer):
    """One line that names each step whose turn it is, once. The state is saved after the line is added."""
    from hub import roadmap  # a board without waits never loads it
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        told = last.get("told") if isinstance(last.get("told"), list) else []
        open_rows = [[session, task["text"]] for session, (_, tasks) in ledgers.items() for task in tasks
                     if board.is_open(task)]
        kept = [key for key in told if isinstance(key, list) and key[:2] in open_rows]
        fresh = [step for step in roadmap.free_steps(ledgers) if not step["asks"] and step["key"] not in kept]
        if fresh:
            named = ", ".join(f'"{step["text"]}" ({board.chat_name(step["session"])})' for step in fresh)
            answer.add_context(part_text("step_freed.md", steps=named))
        if fresh or kept != told:
            board.write(files.state_path(ROADMAP_STATE), dict(last, told=kept + [step["key"] for step in fresh]))


def tracked_keys(ledgers, shown, *more):
    """The steps the news follows: the drawn ones, the ones shown last time, and any more key sets."""
    from hub import roadmap
    return set(roadmap.linked_steps(ledgers)) | set(shown) | {key for keys in more for key in keys}


def roadmap_news(ledgers, answer, came_back):
    """The news lines about steps that changed since the last prompt, and the steps shown now saved. On the first
    typed prompt after a return, one line counts the changes in place of them. Without a saved list, as an older hub
    left it, the steps are saved and nothing is told."""
    from hub import roadmap
    at = board.now()
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        shown = roadmap.from_rows(last.get("shown"))
        drawn = set(roadmap.linked_steps(ledgers))
        new = roadmap.step_states(ledgers, drawn | set(shown or {}), at)
        found = roadmap.changes(shown, new) if shown is not None else []
        back = bool(came_back) and came_back != last.get("returned")
        kept = {key: value for key, value in last.items() if key != "before"}
        board.write(files.state_path(ROADMAP_STATE),
                    dict(kept, shown=roadmap.as_rows({key: new[key] for key in drawn}),
                         **({"returned": came_back} if back else {})))
    if back:
        count = roadmap.count_line(found)
        if count:
            answer.add_context(part_text("roadmap_count.md", count=count))
    elif found:
        answer.add_context(part_text("roadmap_news.md", news="\n".join(roadmap.news_lines(ledgers, found))))


def roadmap_lines(answer, came_back=None):
    """The lines about steps that wait, last on a coordinator prompt. Without waits and with nothing shown before,
    it adds and writes nothing, and a task folder that can not be read leaves them out."""
    board.note_waits()  # it takes the ledgers' lock itself
    try:
        ledgers = board.task_ledgers()
    except OSError:
        return
    shown = roadmap_state().get("shown")
    if any("waits" in task for _, tasks in ledgers.values() for task in tasks) or (isinstance(shown, list) and shown):
        logged(ROADMAP, tell_free_steps, ledgers, answer)
        if came_back is not None:
            logged(ROADMAP, roadmap_news, ledgers, answer, came_back)
            logged(ROADMAP, roadmap_cleanup, ledgers, answer, board.now())
        logged(ROADMAP, roadmap_check, ledgers, answer, board.now())


def a_dict(value):
    return value if isinstance(value, dict) else {}


def cleanup_line(ledgers, session, steps):
    """The line about one ended chat: its steps, the live steps that wait on them, and the commands."""
    from hub import roadmap
    step = files.fill_step(files.STEP_PLACEHOLDER)
    safe = sessions.SAFE_ID.sub("", session)
    # -- ends the options, so a name that starts with a dash is not read as one
    drop = "; ".join(f"{step} board task drop --session {safe} -- {shlex.quote(name)}" for name in steps)
    waiting = roadmap.waiting_on(ledgers, session)
    said = roadmap.words()
    count = said["steps_one"] if len(steps) == 1 else said["steps_many"].format(count=len(steps))
    return part_text("roadmap_cleanup_chat.md", chat=roadmap.safe_text(board.chat_name(session)), count=count,
                     steps=", ".join(roadmap.safe_text(name) for name in steps),
                     waiting=", ".join(waiting) or said["no_steps"],
                     resume=f"{step} chats resume {safe}", drop=drop)


def roadmap_cleanup(ledgers, answer, at):
    """One line for each chat that ended at least CLEANUP_AFTER ago with steps on the roadmap, named again on each
    typed prompt until a dialog names it, and again once its CLEANUP_DAYS are over. A chat whose name a live chat
    has is left out, since its steps move to that chat. A chat that runs again or has no steps left loses its entry."""
    from hub import roadmap
    steps = roadmap.chat_steps(ledgers)
    ended = board.chats_ended(set(steps))
    live = [card["name"] for card in board.card_files().values() if card.get("state") != "offline"]
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        seen_before, cleanup = a_dict(last.get("cleanup_seen")), a_dict(last.get("cleanup"))
        seen, named, lines = {}, {}, []
        for session in sorted(ended):
            if any(sessions.same_name(board.chat_name(session), name) for name in live):
                continue
            first = seen_before.get(session)
            seen[session] = first if isinstance(first, (int, float)) else at
            until = a_dict(cleanup.get(session)).get("until")
            if at - seen[session] < CLEANUP_AFTER or (isinstance(until, (int, float)) and until > at):
                continue
            named[session] = steps[session]
            lines.append(cleanup_line(ledgers, session, steps[session]))
        board.write(files.state_path(ROADMAP_STATE),
                    dict(last, cleanup={key: value for key, value in cleanup.items() if key in seen},
                         cleanup_seen=seen, cleanup_named=named))
    if lines:
        answer.add_context(part_text("roadmap_cleanup.md", chats="\n".join(lines)))


def roadmap_check(ledgers, answer, at):
    """One line that names each step marked ? with what to check, once for each step and reasons. A step that loses
    its mark and gets it again is named again."""
    from hub import roadmap
    found = roadmap.check_steps(ledgers, roadmap.ended_chats(ledgers), at)
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        told = last.get("checked") if isinstance(last.get("checked"), list) else []
        fresh = [row for row in found if row not in told]
        if found != told:
            board.write(files.state_path(ROADMAP_STATE), dict(last, checked=found))
    if fresh:
        answer.add_context(part_text("roadmap_check.md", steps=roadmap.check_line(ledgers, fresh)))


def forget_checks():
    """Drop the checks already told, so a coordinator that starts again or was compacted hears each one again."""
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        if "checked" in last:
            rest = {key: value for key, value in last.items() if key != "checked"}
            board.write(files.state_path(ROADMAP_STATE), rest)


def roadmap_runs_here(hook_input, flags):
    return bool(flags.runs(ROADMAP) and (sessions.record(hook_input.get("session_id")) or {}).get("coordinator"))


def cleanup_opens(hook_input, flags, final):
    """A coordinator dialog that every part let through and that names an ended chat the cleanup line named counts
    as asked as it opens, so a dismissed one counts too and keeps the steps for CLEANUP_DAYS."""
    if final.refusal is not None or final.question is not None or not roadmap_runs_here(hook_input, flags):
        return
    words = needs_you.plain(dialog_words(hook_input.get("tool_input")))
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        named = a_dict(last.get("cleanup_named"))
        added = {session: steps for session, steps in named.items() if isinstance(steps, list)
                 and re.search(needs_you.name_pattern(board.chat_name(session)), words)}
        if not added:
            return
        until = board.now() + CLEANUP_DAYS * 86400
        cleanup = dict(a_dict(last.get("cleanup")), **{session: {"until": until, "rows": steps}
                                                         for session, steps in added.items()})
        board.write(files.state_path(ROADMAP_STATE),
                    dict(last, cleanup=cleanup,
                         cleanup_named={key: value for key, value in named.items() if key not in added},
                         cleanup_dialog={"call": hook_input.get("tool_use_id"), "added": added}))


def cleanup_closes(hook_input, flags):
    """A dialog that closed by itself asked nothing, so the chats its opening counted are named again."""
    if not roadmap_runs_here(hook_input, flags):
        return
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        opened = a_dict(last.get("cleanup_dialog"))
        if not opened or opened.get("call") != hook_input.get("tool_use_id"):
            return
        rest = {key: value for key, value in last.items() if key != "cleanup_dialog"}
        response = hook_input.get("tool_response")
        if isinstance(response, dict) and response.get("afkTimeoutMs"):
            added = a_dict(opened.get("added"))
            rest["cleanup"] = {key: value for key, value in a_dict(last.get("cleanup")).items() if key not in added}
            rest["cleanup_named"] = dict(a_dict(last.get("cleanup_named")), **added)
        board.write(files.state_path(ROADMAP_STATE), rest)


def own_board_call(hook_input, flags):
    """The call id of a coordinator's Bash call that runs `board task`, else None."""
    command = (hook_input.get("tool_input") or {}).get("command")
    call = hook_input.get("tool_use_id")
    if not isinstance(command, str) or not BOARD_TASK.search(command) or not isinstance(call, str) or \
            not flags.runs(ROADMAP) or not (sessions.record(hook_input.get("session_id")) or {}).get("coordinator"):
        return None
    return call


def roadmap_before(hook_input, flags, final):
    """Before the coordinator's own `board task` call runs, the steps as they stand, so its change is not news."""
    call = own_board_call(hook_input, flags)
    if call is None or final.refusal is not None or final.question is not None:
        return
    from hub import roadmap
    ledgers = board.task_ledgers()
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        shown = roadmap.from_rows(last.get("shown"))
        if shown is None:  # an older hub's state, which the next prompt fills in
            return
        before = last.get("before") if isinstance(last.get("before"), dict) else {}
        states = roadmap.step_states(ledgers, tracked_keys(ledgers, shown), board.now())
        board.write(files.state_path(ROADMAP_STATE),
                    dict(last, before=dict(before, **{call: roadmap.as_rows(states)})))


def roadmap_after(hook_input, flags):
    """After the coordinator's own `board task` call, ran or failed, the steps it changed count as shown."""
    call = own_board_call(hook_input, flags)
    if call is None:
        return
    from hub import roadmap
    ledgers = board.task_ledgers()
    with files.locked(ROADMAP_LOCK):
        last = roadmap_state()
        before = last.get("before") if isinstance(last.get("before"), dict) else {}
        if call not in before:
            return
        entry = roadmap.from_rows(before[call])
        others = {key: value for key, value in before.items() if key != call}
        shown = roadmap.from_rows(last.get("shown"))
        rest = {key: value for key, value in last.items() if key != "before"}
        if shown is not None and entry is not None:
            after = roadmap.step_states(ledgers, tracked_keys(ledgers, shown, entry), board.now())
            rest["shown"] = roadmap.as_rows(roadmap.applied(shown, entry, after))
        board.write(files.state_path(ROADMAP_STATE), dict(rest, **({"before": others} if others else {})))


# idle_sweep: none of the coordinator's chats sits idle with no next step

def idle_state_path():
    return files.state_path(idle_chats.STATE)


def changed_idle_state(change):
    """Read the state, apply change(state), which returns (new state, result), and write it. Returns the result."""
    with files.locked(idle_chats.LOCK):
        new_state, result = change(idle_chats.read_state(idle_state_path()))
        files.write_json(idle_state_path(), new_state)
    return result


def coordinator_sessions():
    return {data.get("session") for data in sessions.records() if data.get("coordinator")}


def topics_module():
    """The topic list's code, loaded from its file the way away_module loads away_guard."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topics_cli.py")
    spec = importlib.util.spec_from_file_location("hub_coordinator_topics_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def domain_names(domain):
    """The names of the open topics in this domain. A topic list hub can not read gives none."""
    topics_cli = topics_module()
    try:
        topics = topics_cli.read_topics(board.now())
    except topics_cli.TopicError:
        return []
    return [item["name"] for item in topics if item["closed"] is None
            and sessions.same_name(item.get("domain") or "", domain)]


def live_subhubs(flags, rows):
    """{sub-hub session: (its live chats, the chats it owns)} for each live chat whose record carries the sub-hub
    mark. A chat in a closed topic is not in the domain, and a chat with a row that waits on the user, put off or
    not, is not owned, so it stays the coordinator's until the user answers. Nothing while the part is off."""
    if not flags.runs(SUBHUB) or not rows:
        return {}
    marked = [(data.get("session"), data[SUBHUB]) for data in sessions.records()
              if isinstance(data.get(SUBHUB), str) and data[SUBHUB] and sessions.live_rows_of(data.get("session"), rows)]
    if not marked:
        return {}
    ledgers = {session: tasks for session, (_, tasks) in board.task_ledgers().items()}
    asking = {session for session, _ in all_waiting_rows(ledgers)}
    found = {}
    for subhub, domain in marked:
        names = domain_names(domain)
        live = {row["sessionId"] for row in rows if isinstance(row, dict) and row.get("sessionId") != subhub
                and any(sessions.same_name(row.get("name"), name) for name in names) and sessions.live_chat(row)}
        found[subhub] = (live, live - asking)
    return found


def owned_chats(flags, rows):
    """The chats the reminders leave out: each chat a live sub-hub owns, and the sub-hub itself while its domain
    has a live chat other than itself."""
    subhubs = live_subhubs(flags, rows)
    return set().union(*(owned for _, owned in subhubs.values())) | {subhub for subhub, (live, _) in subhubs.items()
                                                                     if live}


def idle_rows(flags, max_age=sessions.LISTING_SECONDS):
    """The rows the check may name, or None when the listing failed."""
    rows = sessions.listing(max_age=max_age)
    return None if rows is None else idle_chats.candidates(rows, coordinator_name(flags), coordinator_sessions())


def busy_chats(flags):
    if not flags.runs("task_list"):
        return set()
    from hub import tasks
    return idle_chats.busy_sessions(tasks.Store(files.state_path("task_list")).open_tasks())


def staying_chats(state, now):
    """The sessions that stay open for a reason, which the reminders leave out."""
    return idle_chats.staying_open(state, restart_answers.stay_times(), now)


def close_clause(flags):
    """The safe close, or, while restart is off and nothing can close a chat safely, what to do instead."""
    return " " + part_text("idle_close.md" if flags.runs("restart") else "idle_no_close.md")


def idle_prompt(hook_input, flags, answer, remind):
    """Keep the record on every prompt. Name a copy of a damaged file once, whatever the switch says. Name the due
    chats only while the reminders are on."""
    rows = idle_rows(flags)
    now = clock.epoch()
    prompt = hook_input.get("prompt")

    busy = busy_chats(flags) if remind and rows is not None else set()
    owned = owned_chats(flags, rows) if remind and rows is not None else set()

    def due_chats(state):
        new_state = idle_chats.begin_prompt(state, prompt, rows, now,
                                            typed=prompts.from_user(hook_input), busy=busy,
                                            mode=hook_input.get("permission_mode"))
        if rows is None or not remind:
            return new_state, []
        staying = staying_chats(new_state, now) | owned
        new_state = idle_chats.unraised(new_state, staying, restart_answers.stay_times(), now)
        return idle_chats.due_at_prompt(new_state, rows, busy | staying, now)

    def change(state):
        new_state, due = due_chats(dict(state, set_aside=None))
        return new_state, (state["set_aside"], due)

    set_aside, due = changed_idle_state(change)
    if set_aside:
        answer.add_context(part_text("idle_state_set_aside.md", copy=set_aside))
    if due:
        answer.add_context(text(flags, "idle_sweep", name=coordinator_name(flags), chats=idle_chats.chats_text(due),
                                close=close_clause(flags)))


def scheduled_send(hook_input, session):
    """The send is the schedule's own delivery of a due job, which the mod makes with no way to add the idle notice."""
    events = {event["id"]: event for event in schedule.read_events()}
    return schedule.job_send(schedule.read_fires(), events, session, hook_input.get("session_id"),
                             (hook_input.get("tool_input") or {}).get("message")) is not None


def idle_send_check(hook_input, flags, answer):
    """Refuse a send without the idle notice once per chat, and keep the messages to that chat in order."""
    tool_input = hook_input.get("tool_input") or {}
    flagged = tool_input.get("notify_when_idle") is True
    rows = idle_rows(flags)
    row = idle_chats.target_row(target_of(tool_input.get("to")), rows or [], title_for_address)
    if row is None or scheduled_send(hook_input, row["sessionId"]):
        return
    subhubs = live_subhubs(flags, rows)
    if row["sessionId"] in subhubs or any(row["sessionId"] in owned for _, owned in subhubs.values()):
        return  # a live sub-hub, busy or idle, and each chat it owns take sends without the idle notice
    refusal = changed_idle_state(lambda state: idle_chats.checked_send(
        state, row["sessionId"], tool_input.get("message"), flagged, clock.epoch()))
    if refusal:
        answer.signal(IDLE, "blocked")
        answer.refuse(part_text(refusal, chat=row["name"], switch=IDLE))


def send_change(tool_input, rows):
    """A send that ran: with the idle notice it makes the chat the coordinator's and opens a wait."""
    row = idle_chats.target_row(target_of(tool_input.get("to")), rows, title_for_address)
    flagged = tool_input.get("notify_when_idle") is True
    if row is None:
        return None
    now = clock.epoch()

    def change(state):
        if not flagged and row["sessionId"] not in state["chats"]:
            return state, None
        return idle_chats.acted(state, row["sessionId"], row["name"], "step", now,
                                wait=now if flagged else None), None

    return change


def resumed_name(session):
    chat = closed_chats.chat_by_session(closed_chats.projects_folder(), session)
    return chat["name"] if chat else None


def bash_change(tool_input, flags):
    """Each chats resume makes that chat the coordinator's at once. A `claude -n` launch waits until it ran."""
    command = tool_input.get("command")
    sessions_back = step_calls.resumed_sessions(command)
    own = coordinator_sessions() if sessions_back else set()
    resumed = {session: resumed_name(session) for session in sessions_back if session not in own}
    name = idle_chats.launched_name(closed_chats.fresh_launch(command))
    if resumed:
        return lambda state: (functools.reduce(
            lambda done, session: idle_chats.with_chat(done, session, name=resumed[session], raised=False),
            resumed, state), None)
    if name and not sessions.same_name(name, coordinator_name(flags)):
        now = clock.epoch()
        return lambda state: (idle_chats.launch_allowed(state, name, now), None)
    return None


def dialog_change(tool_input):
    now = clock.epoch()

    def change(state):
        named = idle_chats.named_in_dialog(tool_input, state)
        return functools.reduce(lambda done, session: idle_chats.acted(
            done, session, done["chats"][session]["name"], "dialog", now), sorted(named), state), None

    return change


def idle_marks(hook_input, flags, final):
    """What a coordinator call that no part refused tells about its chats: a send, a resume, a launch or a dialog."""
    if final.refusal is not None:
        return
    tool, tool_input = hook_input.get("tool_name"), hook_input.get("tool_input") or {}
    if tool == "SendMessage":
        change = send_change(tool_input, idle_rows(flags) or [])
    elif tool == "Bash":
        change = bash_change(tool_input, flags)
    elif tool == "AskUserQuestion":
        change = dialog_change(tool_input)
    else:
        change = None
    if change is not None:
        changed_idle_state(change)


def idle_launch_ran(hook_input, flags, answer):
    """A coordinator Bash call ran. A `claude -n` launch in it may now mark its chat."""
    response = hook_input.get("tool_response") if isinstance(hook_input.get("tool_response"), dict) else {}
    name = idle_chats.launched_name(closed_chats.fresh_launch((hook_input.get("tool_input") or {}).get("command")))
    if name and not response.get("interrupted"):
        changed_idle_state(lambda state: (idle_chats.launch_ran(state, name), None))


def idle_turn_end(hook_input, flags, answer):
    if hook_input.get("stop_hook_active") or answer.refusal is not None:
        return
    rows = idle_rows(flags, max_age=0)
    if rows is None:
        return
    now = clock.epoch()
    busy = busy_chats(flags)
    owned = owned_chats(flags, rows)

    def change(state):
        new_state = idle_chats.refreshed(state, rows, now, busy)
        if new_state["held"]:
            return new_state, []
        new_state, due = idle_chats.due_at_turn_end(new_state, rows, busy | owned | staying_chats(new_state, now), now)
        return (dict(new_state, held=True) if due else new_state), due

    due = changed_idle_state(change)
    if due:
        answer.signal(IDLE, "blocked")
        answer.refuse(part_text("idle_stop.md", chats=idle_chats.chats_text(due), close=close_clause(flags),
                                switch=IDLE))


def logged(flag_id, step, *args):
    """Run one step of a switch. Any error lets the call run, and its log line holds the error's type only."""
    try:
        step(*args)
    except Exception as error:  # noqa: BLE001, the call runs whatever went wrong
        try:
            files.append_text(files.state_path("errors.log"), f"{clock.stamp()} {flag_id} {type(error).__name__}\n")
        except OSError:
            pass


def idle_logged(step, *args):
    logged(IDLE, step, *args)


def idle_sweep(event, hook_input, flags, answer):
    """The idle check on a coordinator prompt, call or turn end, while the coordinator runs.

    The record of the coordinator's chats is kept whatever the switch says, so dispose works with it off. The
    switch turns on only the reminders: the prompt line, the turn-end hold and the send check."""
    if not awake():
        return
    remind = flags.runs(IDLE)
    if event == "UserPromptSubmit":
        idle_logged(idle_prompt, hook_input, flags, answer, remind)
        return
    data = sessions.record(hook_input.get("session_id")) or {}
    if not data.get("coordinator"):
        return
    if event == "Stop":
        if remind:
            idle_logged(idle_turn_end, hook_input, flags, answer)
    elif event == "PostToolUse" and hook_input.get("tool_name") == "Bash":
        idle_logged(idle_launch_ran, hook_input, flags, answer)
    elif event == "PreToolUse" and hook_input.get("tool_name") in ("SendMessage", "Bash", "AskUserQuestion"):
        if remind and hook_input.get("tool_name") == "SendMessage":
            idle_logged(idle_send_check, hook_input, flags, answer)
        answer.after_all(lambda final: idle_logged(idle_marks, hook_input, flags, final))


def broadcast(hook_input, flags, answer):
    """After a main chat's message to one of its agents that carries a rule, ask it to note the rule and pass it on."""
    tool_input = hook_input.get("tool_input")
    if not flags.runs(BROADCAST) or not isinstance(tool_input, dict):
        return
    message = tool_input.get("message")
    if not isinstance(message, str) or not RULE.search(message):
        return
    if str(tool_input.get("to") or "").startswith("uds:"):
        return
    if OTHER_SESSION.search(json.dumps(hook_input.get("tool_response"), ensure_ascii=False)):
        return
    answer.add_context(text(flags, "broadcast"))


def urgent_words(message):
    """Whether a message's first line starts with the urgent mark, in any case, or it names a step that runs out."""
    lines = message.strip().splitlines()
    first_line = lines[0].strip() if lines else ""
    return first_line.lower().startswith(URGENT) or bool(timed_steps.time_phrase(message))


def addresses_of(data):
    """The inbox addresses of a record: its own and each window's."""
    windows = [entry.get("address") for entry in sessions.windows_of(data)]
    return {address for address in [data.get("address"), *windows] if address}


def inbox_address(target):
    """The inbox address a SendMessage `to` names, or None for a name or a session id."""
    return target[len("uds:"):] if target.startswith("uds:") else None


def to_live_coordinator(target, flags, live):
    """Whether a SendMessage `to` names a live coordinator: an inbox of one of its windows, its session or its name."""
    address = inbox_address(target)
    return any((address in addresses_of(data)) if address else target == data.get("session") for data in live) or (
        bool(live) and sessions.same_name(target, coordinator_name(flags)))


def window_at(address, live):
    """The id of the live coordinator window with this inbox address, in the form tasks keep. None when the target
    is not an inbox or no listed window has it."""
    windows = [entry for data in live for entry in sessions.windows_of(data) if entry.get("address") == address]
    return sessions.window_id(windows[0]) if address and windows else None


def holds_messages(task, owners, window):
    """Whether an open task is a dialog that holds a coordinator's messages back: a question in any thread, or a
    permission prompt of its main thread. With a window, only a dialog of that window holds them, and a task that
    kept no window counts for every window."""
    kind = (task.get("source") or {}).get("type")
    owner = task.get("owner") or {}
    return (task.get("kind") == "question" and task.get("state") == "waiting_on_you"
            and owner.get("session") in owners and (window is None or owner.get("window") in (None, window))
            and (kind == "question" or (kind == "permission" and not task.get("opened_by"))))


def urgent_notice(hook_input, flags, answer):
    """After a main chat's urgent message to the live coordinator went through, while a dialog holds it back, show
    one Mac notification that names the chat. The message words never go into it."""
    tool_input = hook_input.get("tool_input")
    if not (flags.runs(URGENT_NOTICE) and flags.runs("task_list") and isinstance(tool_input, dict)):
        return
    message, target = tool_input.get("message"), tool_input.get("to")
    if not (isinstance(message, str) and isinstance(target, str) and urgent_words(message)):
        return
    response = hook_input.get("tool_response")
    if not (isinstance(response, dict) and response.get("success") is True):
        return
    live = sessions.live_coordinators()
    if not to_live_coordinator(target, flags, live):
        return
    if (sessions.record(hook_input.get("session_id")) or {}).get("coordinator"):
        return
    from hub import tasks
    owners = {data.get("session") for data in live}
    window = window_at(inbox_address(target), live)
    if not any(holds_messages(task, owners, window)
               for task in tasks.Store(files.state_path("task_list")).open_tasks()):
        return
    from hub.adapters import terminal
    answer.signal(URGENT_NOTICE, "noted")
    name = coordinator_name(flags)
    chat = sessions.name_of(hook_input, use_listing=False) or "A chat"
    terminal.notify(name, text(flags, "urgent_notice", chat=chat, name=name))


def typed_skill(prompt):
    return isinstance(prompt, str) and prompt.strip().split(" ", 1)[0] in ("/" + SKILL, "/hub:" + PART)


def handle(event, hook_input, flags, answer):
    if event == "PreToolUse":
        schedule_pick_guard(hook_input, answer)
        if answer.refusal is not None:
            return
        resume_first(hook_input, flags, answer)
        if answer.refusal is not None:
            return
    if hook_input.get("agent_id"):
        return
    session = hook_input.get("session_id")
    if event == "SessionEnd":
        sessions.note(event, hook_input)
        if sessions.record(session) is None:  # the record stays while another window of this chat runs
            drop_mark(session)
        return
    if event in ("SessionStart", "UserPromptSubmit"):
        if event == "SessionStart":
            prune_marks()
        earlier = sessions.record(session) or {}
        data = sessions.note(event, hook_input)
        if data is None:
            return
        coordinator = is_coordinator(hook_input, flags, use_listing=awake())
        values = {"coordinator": coordinator, "prompt_calls": 0}
        if event == "UserPromptSubmit" and prompts.from_user(hook_input):  # a notice or a chat's message keeps them
            values["verify_refused"] = False
            values["resume_first_passed"] = False
            values["timed_step"] = timed_steps.time_phrase(hook_input.get("prompt"))
            values["timed_step_time"] = clock.epoch()
        if event == "SessionStart":
            values["last_start"] = {"time": clock.epoch(), "source": hook_input.get("source") or "startup"}
            values["skill_loaded"] = hook_input.get("source") == "resume" and bool(earlier.get("skill_loaded"))
            values["subhub_loaded"] = hook_input.get("source") == "resume" and bool(earlier.get("subhub_loaded"))
        elif typed_skill(hook_input.get("prompt")):
            values["skill_loaded"] = True
        data = sessions.update(session, **values)
        if coordinator:
            set_mark(session, data or {})
        else:
            drop_mark(session)
        start_nudge(event, hook_input, flags, answer, data)
        if not coordinator:
            logged(SUBHUB, subhub_lines, event, flags, answer, data)
        if event == "SessionStart" and coordinator:
            if flags.runs(ROADMAP):
                logged(ROADMAP, forget_checks)
            schedule_start_line(flags, answer)
        if event == "UserPromptSubmit" and coordinator:
            answer_match(hook_input, flags, answer)
            came_back = user_came_back(hook_input, flags)
            task_sweep(session, flags, answer, came_back)
            old_copy_line(session, flags, answer, came_back)
            idle_sweep(event, hook_input, flags, answer)
            if flags.runs(ROADMAP):
                logged(ROADMAP, roadmap_lines, answer, came_back)
        return
    if not awake():  # asleep, as pre_check.sh is, since no chat with the coordinator's name runs
        return
    tool = hook_input.get("tool_name")
    if event == "PostToolUse":
        skill = (hook_input.get("tool_input") or {}).get("skill")
        if tool == "Skill" and skill in (SKILL, "hub:" + PART):
            sessions.update(session, skill_loaded=True)
        if tool == "Skill" and skill in SUBHUB_SKILLS:
            sessions.update(session, subhub_loaded=True)
        if tool == "SendMessage":
            broadcast(hook_input, flags, answer)
            logged(URGENT_NOTICE, urgent_notice, hook_input, flags, answer)
        if tool == "AskUserQuestion":
            logged(f"{PART}.task_sweep", note_dialog_closes, hook_input, flags)
            logged(ROADMAP, cleanup_closes, hook_input, flags)
            answer_after_return(hook_input, flags, answer)
        if tool == "Bash":
            logged(ROADMAP, roadmap_after, hook_input, flags)
        idle_sweep(event, hook_input, flags, answer)
        return
    if event == "PostToolUseFailure":
        if tool == "Bash":
            logged(ROADMAP, roadmap_after, hook_input, flags)
        return
    if event not in ("PreToolUse", "Stop"):
        return
    if event == "PreToolUse" and tool == "AskUserQuestion":
        question_guard(hook_input, flags, answer)
        answer.after_all(lambda final: logged(f"{PART}.task_sweep", note_dialog_opens, hook_input, flags, final))
        answer.after_all(lambda final: logged(ROADMAP, cleanup_opens, hook_input, flags, final))
    if event == "PreToolUse" and tool == "Bash":
        answer.after_all(lambda final: logged(ROADMAP, roadmap_before, hook_input, flags, final))
    verify_claims(event, hook_input, flags, answer)
    if event == "PreToolUse" and tool != "AskUserQuestion":
        delegate_nudge(hook_input, flags, answer)
    idle_sweep(event, hook_input, flags, answer)


def doctor(flags):
    """What the step's doctor says: who the coordinator is, and whether it runs now."""
    name = coordinator_name(flags)
    rows, problem = sessions.run_listing()
    guard_off = "" if flags.runs(f"{PART}.question_guard") else (
        " The question guard is off, so question dialogs in other chats open as usual.")
    if problem:
        return [("warning", f"the chat listing (claude agents --json) failed, {problem}, so hub can not tell "
                            f"whether {name} runs, and question dialogs in other chats open as usual.")] + \
            periodic_doctor(flags)
    running = "it runs now" if sessions.live_chats(name, rows) else f"no chat named {name} runs now"
    listing = f"the chat listing works. The coordinator is the chat named {name}, and {running}.{guard_off}"
    return [("note", listing)] + periodic_doctor(flags)


def periodic_doctor(flags):
    """How often the periodic check woke the coordinator in the last day, and a warning at its cap."""
    if not flags.runs(PERIODIC):
        return []
    state = board.read(files.state_path(PERIODIC_STATE))
    wakes = state.get("wakes") if isinstance(state, dict) and isinstance(state.get("wakes"), list) else []
    count = len([at for at in wakes if isinstance(at, (int, float)) and board.now() - at < 86400])
    times = "1 time" if count == 1 else f"{count} times"
    capped = [("warning", f"the periodic check reached its cap of {PERIODIC_WAKES_A_DAY} wakes in a day. It wakes "
                          "the coordinator again only once the oldest of those wakes is a day old.")]
    away_off = [("note", "away_guard is off, so hub can not tell whether the user is here, and the periodic check "
                         "wakes the coordinator only for a new question that holds up work.")]
    woke = [("note", f"the periodic check woke the coordinator {times} in the last day.")] if count else []
    return woke + (capped if count >= PERIODIC_WAKES_A_DAY else []) + ([] if flags.runs("away_guard") else away_off)

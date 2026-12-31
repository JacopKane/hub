#!/usr/bin/env python3
"""The one hook for every event.

    python3 -I dispatch.py <Claude Code event name>   reads the hook input on stdin

It reads resolved.json (resolving again first when a settings file or a
manifest changed), runs the handler of each part that runs for this event and
tool, in tree order with the gates last, and prints one joined answer in Claude Code's keys. It
imports a handler only when its part runs. The first refusal wins, then the first ask (Claude
Code asks the user before the call runs), context
is joined, a rewrite passes to the next handler, and signals are
logged. In auto mode, a SendMessage or Agent call that a part rewrote is
refused instead, unless another part already refused it. An event with no
running handler exits at once with no output, except for notices kept for the
chat (chat_notices). Those go at its next SessionStart or UserPromptSubmit,
whichever parts run. At a reply end it notes the chat's scheduled prompts, and
it marks such a prompt when it comes, so no part takes it for the user's words
(scheduled_prompts).

A second run of the same tool call (the same session, event and call id), as
when two copies of the plugin load, waits for the first, returns its stored
answer and logs nothing. When a part failed in the first, no answer is stored, so the
second asks the parts again. When the first still holds the call's lock after
CALL_LOCK_WAIT seconds, the second run ends in an error, as below. A run that was
stopped before it finished, as at Claude Code's time limit, leaves one line in
errors.log that names the part it ran (cut_calls). After the step's uninstall it does nothing at all. At
SessionStart it also does its own work, see session_start, and tells the user
once that hub updates itself, and after an update which flags are still off
because of a bug, see with_update_lines. An error goes to
errors.log in the state folder. When hub can not store an answer, that answer still counts. A part that
fails, or whose handler does not load, fails alone: its line in errors.log names it, its change to the input
is dropped, and every other part still answers, see fails_alone. A gate that fails refuses nothing, so the
call runs unless another part refuses it. After any other error the hook gives no answer, so every call runs
and a broken hub never stops work. A chat start on which any step fails, on a Python older than hub needs,
tells the user so (old_python.py).

In a chat marked private (private_chats.py) only the parts marked to run there answer, and hub keeps nothing of
the chat: no signal, no stored answer, no schedule and no words in errors.log. Each start of it gets a notice that
says so, see run_private.
"""
import contextlib
import copy
import hashlib
import importlib.util
import json
import os
import sys
import time

LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import chat_notices, cut_calls, files, private_chats, private_starts, prompts, resolve  # noqa: E402
from hub import signals, uninstall  # noqa: E402

CALLS = "calls"
CALL_AGE = 24 * 3600  # stored answers older than this are removed
CALL_LOCK_WAIT = 5  # seconds, so a lock that stays held ends in an error well inside the 15 s hook time
ERRORS_MAX = 1_000_000  # bytes of errors.log, after which only the newest ERRORS_KEPT stay
ERRORS_KEPT = 500_000
# In auto mode, a SendMessage or Agent call whose input a hook changed can get no verdict. So no part
# may change these calls in auto mode. If a part tries, hub refuses the call rather than pass it on changed.
KEPT_AS_WRITTEN = ("SendMessage", "Agent")
KEPT_AS_WRITTEN_TEXT = os.path.join(files.PARTS_DIR, "core", "text", "kept_as_written_refusal.md")
# The reason when that text cannot be read, so the call is still refused.
KEPT_AS_WRITTEN_FALLBACK = ("hub refused this call because its part {part} changed the input, "
                            "which auto mode may not judge.")
# What a private chat is told at each start, with its id, its Claude folder and hub's state folder filled in.
PRIVATE_CHAT_NOTICE = os.path.join(files.PARTS_DIR, "core", "text", "private_chat_notice.md")
# What the user sees when /clear in a private chat started a new chat, which is no longer private in hub.
PRIVATE_CHAT_CLEARED = os.path.join(files.PARTS_DIR, "core", "text", "private_chat_cleared.md")

failed = False  # whether a step of this hook logged an error
in_private_chat = False  # whether this hook runs for a chat marked private, so its errors keep none of its words


class Flags:
    """What a handler may ask about flags. Values are after the part's mode caps them."""

    def __init__(self, section, texts, tool, profile):
        self._flags = section["flags"]
        self._texts = texts
        self.tool = tool
        self.profile = profile
        self.state_dir = files.state_dir()

    def runs(self, flag_id):
        return bool(self._flags.get(flag_id, {}).get("runs"))

    def record(self, flag_id):
        """A flag's resolved record (value, set, by, scope) across every scope, or None."""
        return self._flags.get(flag_id)

    def value(self, flag_id):
        """The value of a flag that runs, or None."""
        record = self._flags.get(flag_id)
        return record["value"] if record and record["runs"] else None

    def text(self, flag_id):
        """The text file of an instruction flag that runs, or ""."""
        path = self._texts.get(flag_id)
        if not path or not self.runs(flag_id):
            return ""
        try:
            with open(path, encoding="utf-8") as handle:
                return files.fill_step(handle.read().strip())
        except OSError:
            return ""


class Answer:
    """What the handlers of one event say, before it is put in a tool's keys."""

    def __init__(self):
        self.started = time.monotonic()  # so a slow part can leave its lookups when the hook's time runs short
        self.refusal = None
        self.question = None
        self.contexts = []
        self.updated_input = None
        self.signals = []
        self.notices = []
        self.callbacks = []
        self.part = None  # the part that answers now

    def after_all(self, callback):
        """Run callback(answer) once every part has answered, so a part can see whether a later part refused."""
        self.callbacks.append((self.part, callback))

    def refuse(self, text):
        if self.refusal is None:
            self.refusal = text

    def ask(self, text):
        """Ask the user before the call runs. A refusal outranks it."""
        if self.question is None:
            self.question = text

    def add_context(self, text):
        if text:
            self.contexts.append(text)

    def rewrite(self, tool_input):
        self.updated_input = tool_input

    def signal(self, flag_id, name):
        self.signals.append((flag_id, name))

    def notify(self, text):
        """A line for the user, not the model. Claude Code shows it as a system message."""
        if text:
            self.notices.append(text)

    def as_dict(self):
        context = "\n\n".join(self.contexts)
        result = {}
        if self.refusal is not None:
            result["refusal"] = self.refusal
        elif self.question is not None:
            result["ask"] = self.question
        if context:
            result["context"] = context
        if self.updated_input is not None:
            result["updated_input"] = self.updated_input
        if self.notices:
            result["notice"] = "\n".join(self.notices)
        return result


def load_handler(part):
    path = os.path.join(files.PARTS_DIR, part, "handler.py")
    spec = importlib.util.spec_from_file_location(f"hub_part_{part}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def running_parts(section, event, tool_name, private=False):
    """The parts that run for this event and tool. In a private chat only the parts marked to run there do."""
    return [entry["part"] for entry in section["handlers"].get(event, [])
            if (not entry["tools"] or tool_name in entry["tools"])
            and (not private or entry.get("in_private_chat") == "runs")]


def call_key(event, hook_input):
    call = hook_input.get("tool_use_id")
    if not call:
        return None
    raw = "\0".join([event, str(hook_input.get("session_id", "")), str(call)])
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def prune_calls(folder):
    cutoff = time.time() - CALL_AGE
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        return
    for entry in entries:
        try:
            if entry.stat().st_mtime < cutoff:
                os.unlink(entry.path)
        except OSError:
            pass


def input_kept_as_written(event, hook_input):
    """Whether parts must leave this call's input as written, which holds for a send or agent call in auto mode."""
    return (event == "PreToolUse" and hook_input.get("tool_name") in KEPT_AS_WRITTEN
            and hook_input.get("permission_mode") == "auto")


def kept_as_written_refusal(part):
    """The reason hub gives when it refuses a send or agent call that the part changed in auto mode."""
    try:
        with open(KEPT_AS_WRITTEN_TEXT, encoding="utf-8") as handle:
            text = files.fill_step(handle.read().strip())
    except OSError:
        text = KEPT_AS_WRITTEN_FALLBACK
    return text.format(part=part)


@contextlib.contextmanager
def fails_alone(step, failed_steps=None):
    """Log an error of one step with the step's name and go on, so it never costs the answers of the others.
    A step that fails is added to failed_steps, when the caller gives that list."""
    try:
        yield
    except Exception:  # noqa: BLE001  whatever one part raises, the parts after it still run
        log_error(step)
        if failed_steps is not None:
            failed_steps.append(step)


def own_copy(hook_input):
    """A copy of the input for one part, or the input itself when the copy fails. JSON may nest deeper than a copy
    can go, and a gate must still see such a call."""
    try:
        return copy.deepcopy(hook_input)
    except Exception:  # noqa: BLE001  a copy that fails must never keep the call from a gate
        return hook_input


def handle_all(event, hook_input, parts, flags, private=False, before_part=lambda part: None):
    """Run each part in order. Returns the joined answer and the parts that failed. What a part said before it
    failed still counts, such as a refusal, but not its change to the input. Each part gets its own copy of the
    input, so only rewrite() reaches the parts after it. A private chat's signals are not logged. before_part gets
    the name of each part, and of each part's callback, before it runs."""
    answer = Answer()
    failed_parts = []
    current_input = hook_input
    changed_by = []
    for part in parts:
        before, finished = answer.updated_input, False
        answer.part = part
        before_part(part)
        with fails_alone(part, failed_parts):
            load_handler(part).handle(event, own_copy(current_input), flags, answer)
            finished = True
        if not finished:
            answer.updated_input = before
        if answer.updated_input is not before:
            changed_by.append(part)
        if answer.refusal is not None:
            break
        if answer.updated_input is not None:
            current_input = dict(current_input, tool_input=answer.updated_input)
    if changed_by and input_kept_as_written(event, hook_input):
        answer.updated_input = None
        if answer.refusal is None:  # another part's refusal stands, and its text is not read at all
            answer.refuse(kept_as_written_refusal(changed_by[0]))
    for part, callback in answer.callbacks:
        before_part(part)
        with fails_alone(part, failed_parts):
            callback(answer)
    with fails_alone("signals"):
        for flag_id, name in [] if private else answer.signals:
            signals.log(flag_id, event, name)
    return answer.as_dict(), failed_parts


def session_start(tool, session=None, private=False):
    """The dispatcher's own SessionStart work in Claude Code.

    A session that starts now watches ~/.claude/agents, so the doctor's note
    that hub made that folder goes, unless this same session start made it.
    A private chat leaves the note alone. When apply changed a skill link
    since the last session start, the answer asks Claude Code to load the
    skills again.
    """
    if tool != "claude_code":
        return {}
    from hub import links  # apply loads links anyway; this only keeps dispatch itself light
    note = None if private else files.read_state(links.AGENTS_FOLDER_MADE)
    if note is not None and (not session or note.get("session") != session):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(files.state_path(links.AGENTS_FOLDER_MADE))
    try:
        os.unlink(files.state_path(links.RELOAD_SKILLS))
    except FileNotFoundError:
        return {}
    return {"reload_skills": True}


def with_notices(result, notices):
    """The answer with the chat's kept notices first in its context."""
    if not notices:
        return result
    result = dict(result or {})
    result["context"] = "\n\n".join(part for part in (notices, result.get("context")) if part)
    return result


def with_step_now(notices):
    """The notices with the updated hub's step, when one was kept from before an update. On an error they stay as
    they are, so the chat still gets them."""
    if "hub_switch.py" in notices:
        with fails_alone("current step"):
            from hub import newest
            return newest.with_current_step(notices)
    return notices


def with_update_lines(result, hook_input):
    """The answer with hub's own lines for the user after the parts' lines: that hub updates itself (self_update.py),
    and what is still off because of a bug after an update (bug_reminder.py)."""
    from hub import bug_reminder, self_update  # only a chat start needs them, so dispatch itself stays light
    lines = []
    with fails_alone("self_update line"):
        lines.append(self_update.take_line())
    with fails_alone("bug_reminder line"):
        lines.append(bug_reminder.take_line(hook_input.get("session_id"), hook_input.get("cwd")))
    if not any(lines):
        return result
    result = dict(result or {})
    result["notice"] = "\n".join(part for part in (result.get("notice"), *lines) if part)
    return result


def with_handover(result, notices):
    """The answer with the chat's marked notices as the reason its reply end is blocked, after a part's own."""
    if not notices:
        return result
    result = dict(result or {})
    result["refusal"] = "\n\n".join(part for part in (result.get("refusal"), notices) if part)
    return result


def with_schedule(event, hook_input):
    """The hook input, with the mark of a scheduled prompt at UserPromptSubmit. At Stop the schedule is noted."""
    if event not in ("Stop", "UserPromptSubmit"):
        return hook_input
    from hub import scheduled_prompts  # only these two events need it, so dispatch itself stays light
    try:
        if event == "Stop":
            scheduled_prompts.note(hook_input)
            return hook_input
        return dict(hook_input, **{prompts.SCHEDULED: scheduled_prompts.arrives(hook_input)})
    except Exception:  # noqa: BLE001  the parts still answer, and the prompt counts as typed, as without a schedule
        log_error()
        return hook_input


def with_private_notice(result, session):
    """The answer with the private chat notice, for the user and for the model, after what the parts said."""
    with open(PRIVATE_CHAT_NOTICE, encoding="utf-8") as handle:
        text = handle.read().strip()
    record = private_chats.owning_record(session) or {}  # a background chat's Claude folder is in its root's record
    filled = {"{id}": session, "{claude_dir}": str(record.get("claude_dir") or ""), "{state_dir}": files.state_dir()}
    for placeholder, value in filled.items():
        text = text.replace(placeholder, value)
    result = dict(result or {})
    result["notice"] = "\n".join(part for part in (result.get("notice"), text) if part)
    result["context"] = "\n\n".join(part for part in (result.get("context"), text) if part)
    return result


def with_cleared_line(result, hook_input):
    """The answer with the clear line for the user, when /clear in a chat the launcher started gave a new chat. That
    chat has another id than the launcher's variable, so it is a normal chat."""
    private_id = os.environ.get(private_chats.VARIABLE)
    if hook_input.get("source") != "clear" or not private_id or private_id == hook_input.get("session_id"):
        return result
    with open(PRIVATE_CHAT_CLEARED, encoding="utf-8") as handle:
        line = handle.read().strip()
    result = dict(result or {})
    result["notice"] = "\n".join(part for part in (result.get("notice"), line) if part)
    return result


def run_private(event, hook_input, tool):
    """The answer in a chat marked private. Only the parts marked to run there answer. hub notes no schedule, takes
    no kept notice and adds no update line, and each start of the chat gets the private chat notice. A tool call of
    the chat or its subagents records the large outputs and the new plan file it names, whether or not a part
    runs, and the chat's own end deletes what it left (private_chats.delete). A Bash command that starts a
    background chat gets the private chat's marks (private_starts), so that chat is private too."""
    if event == "PostToolUse":
        with fails_alone("private record"):
            private_chats.record_outputs(hook_input)
    result = answer_for(event, hook_input, tool, private=True)
    if event == "PreToolUse":
        with fails_alone("private start"):
            result = private_starts.with_private_starts(result, hook_input, os.environ)
    if event == "SessionStart" and not hook_input.get("agent_id"):
        with fails_alone("private notice"):
            result = with_private_notice(result, hook_input.get("session_id"))
    if event == "SessionEnd" and not hook_input.get("agent_id"):
        with fails_alone("private delete"):
            private_chats.delete_at_session_end(hook_input.get("session_id"), hook_input.get("reason"))
    return result


def run(event, hook_input, tool="claude_code"):
    """The neutral answer for one event, or None when no handler runs or hub was uninstalled.

    Kept notices go out as context at a start or a prompt. At a reply end the
    marked ones go out as the reason the end is blocked, so a busy chat goes
    on to them in one more turn. A reply end that such a block caused
    (stop_hook_active) hands nothing over, so it never loops. A chat marked
    private gets run_private instead.
    """
    global in_private_chat
    if uninstall.is_out():
        return None
    session = hook_input.get("session_id")
    if event == "SessionStart" and tool == "claude_code" and os.environ.get(private_chats.VARIABLE):
        with fails_alone("private arm"):  # before the check below, which is true only for an armed record
            private_chats.arm(hook_input, os.environ)
    if event == "SessionStart" and tool == "claude_code" and not hook_input.get("agent_id"):
        with fails_alone("private sweep"):  # every chat's start, private or not, ends what crashed private chats left
            private_chats.sweep(session)
    in_private_chat = tool == "claude_code" and private_chats.is_private(session)
    if in_private_chat:
        return run_private(event, hook_input, tool)
    if event == "PostToolUse" and tool == "claude_code" and os.environ.get(private_chats.VARIABLE):
        with fails_alone("private child output"):  # a normal chat started from a private chat's shell
            private_chats.record_child_outputs(hook_input, os.environ)
    notices = marked = ""
    if tool == "claude_code" and not hook_input.get("agent_id"):
        hook_input = with_schedule(event, hook_input)
        if event in chat_notices.EVENTS:
            notices = with_step_now(chat_notices.take(session))
        elif event == "Stop" and not hook_input.get("stop_hook_active"):
            marked = with_step_now(chat_notices.take_marked(session, chat_notices.AT_STOP))
    try:
        result = answer_for(event, hook_input, tool)
        if event == "PreToolUse" and tool == "claude_code" and os.environ.get(private_chats.VARIABLE):
            with fails_alone("private start after clear"):  # the chat /clear made still starts private chats
                if private_chats.is_cleared_chat(session, os.environ):
                    result = private_starts.with_private_starts(result, hook_input, os.environ)
        if event == "SessionStart" and tool == "claude_code" and not hook_input.get("agent_id"):
            result = with_update_lines(result, hook_input)
            with fails_alone("private clear line"):
                result = with_cleared_line(result, hook_input)
        return with_handover(with_notices(result, notices), marked)
    except Exception:
        if notices:  # the error answer has no room for them, so they wait for the next hook
            chat_notices.leave(session, notices)
        if marked:
            chat_notices.leave(session, marked, mark=chat_notices.AT_STOP)
        raise


def answer_for(event, hook_input, tool, private=False):
    """The parts' answer. A private chat's id is not passed on to apply, and its call answers are not stored."""
    session = hook_input.get("session_id")
    data = resolve.current(hook_input.get("cwd"), None if private else session)
    # A subagent that compacts runs SessionStart too, and must not use up the main chat's skill reload.
    starts = event == "SessionStart" and not hook_input.get("agent_id")
    extra = session_start(tool, session, private) if starts else {}
    section = data["tools"][tool]
    parts = running_parts(section, event, hook_input.get("tool_name"), private)
    if not parts:
        return extra or None
    flags = Flags(section, data.get("texts", {}), tool, resolve.load_profile())
    key = None if private else call_key(event, hook_input)
    if key is None:
        result, _failed_parts = handle_all(event, hook_input, parts, flags, private)
        return dict(result, **extra)
    stored_path = files.state_path(os.path.join(CALLS, key + ".json"))
    with files.locked(os.path.join(CALLS, key + ".lock"), wait=CALL_LOCK_WAIT) as lock:
        cut_calls.report(lock)  # an earlier run of this call that was stopped left its part in the lock
        stored = files.read_json(stored_path)
        if stored is not None:
            return stored
        try:
            result, failed_parts = handle_all(event, hook_input, parts, flags,
                                              before_part=lambda part: cut_calls.running(lock, event, part))
        finally:
            cut_calls.ended(lock)
        if failed_parts:  # a second run of this call asks every part again, so a gate that failed once can still refuse
            return result
        try:
            files.write_json(stored_path, result)
        except Exception:  # noqa: BLE001  the parts' answer stands, so a refusal they made is never dropped
            log_error()
            return result
    if int.from_bytes(os.urandom(1), "big") < 8:  # about one run in 32
        prune_calls(os.path.dirname(stored_path))
    return result


def claude_output(event, result):
    """Put a neutral answer in Claude Code's keys. An empty answer prints nothing."""
    if not result:
        return None
    specific = {"hookEventName": event}
    output = {}
    if "refusal" in result:
        if event == "PreToolUse":
            specific.update(permissionDecision="deny", permissionDecisionReason=result["refusal"])
        else:
            output.update(decision="block", reason=result["refusal"])
    elif "ask" in result and event == "PreToolUse":
        specific.update(permissionDecision="ask", permissionDecisionReason=result["ask"])
    if "context" in result:
        specific["additionalContext"] = result["context"]
    if "updated_input" in result and event == "PreToolUse":
        specific["updatedInput"] = result["updated_input"]
    if result.get("reload_skills") and event == "SessionStart":
        specific["reloadSkills"] = True
    if len(specific) > 1:
        output["hookSpecificOutput"] = specific
    if "notice" in result:
        output["systemMessage"] = result["notice"]
    return output or None


def cut_errors(path):
    """Keep only the newest lines of an errors.log that grew too long, as when a part fails on every call."""
    if not os.path.exists(path) or os.path.getsize(path) <= ERRORS_MAX:
        return
    with open(path, "rb") as handle:
        handle.seek(-ERRORS_KEPT, os.SEEK_END)
        kept = handle.read().partition(b"\n")[2]
    files.write_text(path, kept.decode("utf-8", "replace"))


def log_error(step=""):
    global failed
    failed = True
    try:
        cut_errors(files.state_path("errors.log"))
        entry = private_chats.error_entry(f"{resolve.now()} {f'dispatch {step}'.strip()}", in_private_chat)
        files.append_text(files.state_path("errors.log"), entry)
    except OSError:
        pass


def with_old_python_line(output):
    """The output of a chat start on which a step failed, with a line for the user when Python is older than hub needs."""
    from hub import old_python  # only a failed start needs it
    line = old_python.line()
    if not line:
        return output
    message = (output or {}).get("systemMessage")
    return dict(output or {}, systemMessage=f"{message}\n{line}" if message else line)


def main(argv):
    if len(argv) != 1:
        print("usage: dispatch.py <event>", file=sys.stderr)
        return 2
    event = argv[0]
    try:
        output = claude_output(event, run(event, json.loads(sys.stdin.read())))
    except Exception:  # a broken hub logs the error and gives no answer, so the call runs
        log_error()
        output = None
    if failed and event == "SessionStart":
        output = with_old_python_line(output)
    if output:
        # In plain ASCII, since UTF-8 has no form for half an emoji, so one part's text could cost every answer.
        sys.stdout.write(json.dumps(output) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

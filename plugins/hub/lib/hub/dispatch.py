#!/usr/bin/env python3
"""The one hook for every event.

    python3 -I dispatch.py <Claude Code event name>   reads the hook input on stdin

It reads resolved.json (resolving again first when a settings file or a
manifest changed), runs the handler of each part that runs for this event and
tool, in tree order with the gates last, and prints one joined answer in Claude Code's keys. It
imports a handler only when its part runs. The first refusal wins, then the first ask (Claude
Code asks the user before the call runs), warnings
and context are joined, a rewrite passes to the next handler, and signals are
logged. In auto mode, a SendMessage or Agent call that a part rewrote is
refused instead, unless another part already refused it. An event with no
running handler exits at once with no output, except for notices kept for the
chat (chat_notices). Those go at its next SessionStart or UserPromptSubmit,
whichever parts run. At a reply end it notes the chat's scheduled prompts, and
it marks such a prompt when it comes, so no part takes it for the user's words
(scheduled_prompts).

A second run of the same tool call (the same session, event and call id), as
when two copies of the plugin load, waits for the first, returns its stored
answer and logs nothing. When the first still holds the call's lock after
CALL_LOCK_WAIT seconds, the second run ends in an error, as below. After the step's uninstall it does nothing at all. At
SessionStart it also does its own work, see session_start, and tells the user
once that hub updates itself, and after an update which flags are still off
because of a bug, see with_update_lines. An error goes to
errors.log in the state folder. When hub can not store an answer, that answer still counts. After any other
error the hook gives no answer, so every call runs and a broken hub never stops work.
"""
import contextlib
import hashlib
import importlib.util
import json
import os
import sys
import time
import traceback

LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import chat_notices, files, prompts, resolve, signals, uninstall  # noqa: E402

CALLS = "calls"
CALL_AGE = 24 * 3600  # stored answers older than this are removed
CALL_LOCK_WAIT = 5  # seconds, so a lock that stays held ends in an error well inside the 15 s hook time
# In auto mode, a SendMessage or Agent call whose input a hook changed can get no verdict. So no part
# may change these calls in auto mode. If a part tries, hub refuses the call rather than pass it on changed.
KEPT_AS_WRITTEN = ("SendMessage", "Agent")
KEPT_AS_WRITTEN_TEXT = os.path.join(files.PARTS_DIR, "core", "text", "kept_as_written_refusal.md")
# The reason when that text cannot be read, so the call is still refused.
KEPT_AS_WRITTEN_FALLBACK = ("hub refused this call because its part {part} changed the input, "
                            "which auto mode may not judge.")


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
        self.warnings = []
        self.contexts = []
        self.updated_input = None
        self.signals = []
        self.notices = []
        self.callbacks = []

    def after_all(self, callback):
        """Run callback(answer) once every part has answered, so a part can see whether a later part refused."""
        self.callbacks.append(callback)

    def refuse(self, text):
        if self.refusal is None:
            self.refusal = text

    def ask(self, text):
        """Ask the user before the call runs. A refusal outranks it."""
        if self.question is None:
            self.question = text

    def warn(self, flag_id, finding, hint=""):
        self.warnings.append(f"{finding} ({flag_id})" + (f"\n{hint}" if hint else ""))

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
        context = "\n\n".join(self.warnings + self.contexts)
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


def running_parts(section, event, tool_name):
    return [entry["part"] for entry in section["handlers"].get(event, [])
            if not entry["tools"] or tool_name in entry["tools"]]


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


def handle_all(event, hook_input, parts, flags):
    answer = Answer()
    current_input = hook_input
    changed_by = []
    for part in parts:
        before = answer.updated_input
        load_handler(part).handle(event, current_input, flags, answer)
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
    for callback in answer.callbacks:
        callback(answer)
    for flag_id, name in answer.signals:
        signals.log(flag_id, event, name)
    return answer.as_dict()


def session_start(tool, session=None):
    """The dispatcher's own SessionStart work in Claude Code.

    A session that starts now watches ~/.claude/agents, so the doctor's note
    that hub made that folder goes, unless this same session start made it.
    When apply changed a skill link since the last session start, the answer
    asks Claude Code to load the skills again.
    """
    if tool != "claude_code":
        return {}
    from hub import links  # apply loads links anyway; this only keeps dispatch itself light
    note = files.read_json(files.state_path(links.AGENTS_FOLDER_MADE))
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


def with_update_lines(result, hook_input):
    """The answer with hub's own lines for the user after the parts' lines: that hub updates itself (self_update.py),
    and what is still off because of a bug after an update (bug_reminder.py)."""
    from hub import bug_reminder, self_update  # only a chat start needs them, so dispatch itself stays light
    lines = [self_update.take_line()]
    try:
        lines.append(bug_reminder.take_line(hook_input.get("session_id"), hook_input.get("cwd")))
    except Exception:  # noqa: BLE001  a reminder never costs the chat the answers of the parts
        log_error()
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


def run(event, hook_input, tool="claude_code"):
    """The neutral answer for one event, or None when no handler runs or hub was uninstalled.

    Kept notices go out as context at a start or a prompt. At a reply end the
    marked ones go out as the reason the end is blocked, so a busy chat goes
    on to them in one more turn. A reply end that such a block caused
    (stop_hook_active) hands nothing over, so it never loops.
    """
    if uninstall.is_out():
        return None
    session = hook_input.get("session_id")
    notices = marked = ""
    if tool == "claude_code" and not hook_input.get("agent_id"):
        hook_input = with_schedule(event, hook_input)
        if event in chat_notices.EVENTS:
            notices = chat_notices.take(session)
        elif event == "Stop" and not hook_input.get("stop_hook_active"):
            marked = chat_notices.take_marked(session, chat_notices.AT_STOP)
    try:
        result = answer_for(event, hook_input, tool)
        if event == "SessionStart" and tool == "claude_code" and not hook_input.get("agent_id"):
            result = with_update_lines(result, hook_input)
        return with_handover(with_notices(result, notices), marked)
    except Exception:
        if notices:  # the error answer has no room for them, so they wait for the next hook
            chat_notices.leave(session, notices)
        if marked:
            chat_notices.leave(session, marked, mark=chat_notices.AT_STOP)
        raise


def answer_for(event, hook_input, tool):
    session = hook_input.get("session_id")
    data = resolve.current(hook_input.get("cwd"), session)
    # A subagent that compacts runs SessionStart too, and must not use up the main chat's skill reload.
    extra = session_start(tool, session) if event == "SessionStart" and not hook_input.get("agent_id") else {}
    section = data["tools"][tool]
    parts = running_parts(section, event, hook_input.get("tool_name"))
    if not parts:
        return extra or None
    flags = Flags(section, data.get("texts", {}), tool, resolve.load_profile())
    key = call_key(event, hook_input)
    if key is None:
        return dict(handle_all(event, hook_input, parts, flags), **extra)
    stored_path = files.state_path(os.path.join(CALLS, key + ".json"))
    with files.locked(os.path.join(CALLS, key + ".lock"), wait=CALL_LOCK_WAIT):
        stored = files.read_json(stored_path)
        if stored is not None:
            return stored
        result = handle_all(event, hook_input, parts, flags)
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


def log_error():
    try:
        files.append_text(files.state_path("errors.log"),
                          f"{resolve.now()} dispatch\n{traceback.format_exc()}\n")
    except OSError:
        pass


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
    if output:
        sys.stdout.write(json.dumps(output, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

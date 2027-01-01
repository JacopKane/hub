#!/usr/bin/env python3
"""Restart the running chats, each in its own terminal, and the calling chat last.

    restart.py plan [--only A,B] [--skip C] [--upgrade | --no-upgrade] [--auto] [--caller S] [--leave-caller]
                    [--json] [--no-gap-steps] [--model NAME|keep] [--effort LEVEL] [--autocompact TOKENS]
    restart.py plan --shutdown [the same, without --upgrade, --no-upgrade, --auto and --no-gap-steps]
    restart.py run  [the plan's options] [--wait MINUTES] [--due]
    restart.py shutdown [the same, without --upgrade, --no-upgrade and --auto]
    restart.py ready [--for restart|shutdown] [--jobs-may-stop] [--session S]
    restart.py hold <why> [--session S]
    restart.py reload [--only A,B] [--caller S]

plan reads only. It lists every chat with what will happen to it and why,
sorted by name with the calling chat last. run always detaches, so it
outlives the chat that started it, prints where its log and report go, and
writes <state>/restart/<time>-<pid>/: restart.log, report.md, stopped.json
(the chats stopped and not yet back, with the command that resumes each),
<name>-screen.txt (a chat's screen before its stop) and, last,
result.json. The run that the due work check starts takes --due. Its
folder ends in -due, and it is removed at the end when the run stopped
no chat and hit no error. ready and hold are a chat's answer to "may I restart you?" or
"may I shut you down?". reload types /reload-plugins into each chat it may
type into, stops none, and writes the outcome and the installed version to
the chat's record for the due work check, which starts it
(due_restart.py). It shares the lock of run and shutdown.
When the chat listing fails, or a name given to --only or --skip fits no chat,
plan, run and shutdown stop with an error before any answer is used up.
The answers are kept in <state>/restart/answers/, count for 15 minutes, and are
used up when a run starts. A run with --only uses up only the answers of the
chats it picks. A ready counts only for the kind it names with
--for, or for a restart when it names none. A hold counts for both.
A chat answers only for itself. Inside a chat, --session must be that chat's
own session. A ready from outside every chat is refused, but a hold from
outside a chat still takes any --session. When auto mode refused a chat's own
ready, that counts as a no for that kind of run. It counts however old it is,
and also with restart.ask_first off. The no stands until the user types in
the chat or a ready of its own goes through after it. After the user typed
there, the chat is asked again, and it is still not stopped until it answers
ready (lib/hub/restart_answers.py). When auto mode refused the coordinator's
dispose of a chat, a shutdown leaves that chat, even after its ready, until
the user types in it.

The safety rules: with restart.ask_first on, a chat is stopped only when it
answered ready. restart.idle_without_answer can skip the question for an idle
chat with nothing to lose. "always" is the default, "restart" skips it only
in a restart, and "never" asks every chat. why_ask still asks a chat that
runs in the background, is a coordinator chat other than the caller, runs an
older hub, has a refused ready or a refused
tool call waiting, answered hold in the last 12 hours, has an open task, a
timer or anything on its screen, or used an outside tool (MCP). The last
shows in the chat's log, so a chat that never gave hub its log path is asked
too. Text in the input box is not a reason to ask, since it may be a grey
suggestion that nobody typed. The run tells the two apart before the stop.
A chat that was not asked is checked again before its stop. If one of
these came up after the plan, or the user typed or a message came, it is
held at once. A chat is stopped only when it is idle with nothing to
lose: no open question or dialog, no text in its input box, no background
work it did not release, and the same process and tab the plan saw. A
background chat has no box of its own, so hub reads each window that shows
background chats (held_open). The chat a window shows is held when text is
typed there. An agents window holds every other background chat too, since a
closed peek keeps its draft out of sight, and so does a window hub can not
read or whose chat it can not name. The calling chat is not. /exit
is typed without Return first, and Return comes only when the box holds
exactly /exit; anything else is taken back. The listing says busy for a chat
whose own shell still runs, also after its turn. Such a chat in a terminal is
stopped only when it released that work and its screen shows that the turn is
over (turn_over). Each stopped chat comes back in
its own pane or tab, or in the background, under its own name and flags.
A chat that comes back under another name gets /rename, but only at an
idle prompt, since Return in a dialog would pick its default. Every other chat is held untouched, and the report names it with its
reason. A chat whose saved file is missing is always held, the calling chat
too, since --resume could not bring it back (not_saved). A chat with a
dialog open, or with text that changes in its box, is held at once instead
of waited on. While restart.upgrade is on, as it is by
default, a restart upgrades Claude Code once, between the last stop and
the first resume, and --no-upgrade skips that for one run. With --only or
--skip, some chats stay up on the old version, so the run upgrades only
with --upgrade. --upgrade is refused while restart.upgrade is off. While the run waits, it
looks at the chats it stopped: a closed tab, or a chat that exited by hand,
gets its resume command in the log and report.md at once, and a chat already
resumed by hand is left alone.

With --auto, every chat comes back with --permission-mode auto, in place of
any permission mode or skip-permissions flag it had. It never gives a chat
bypassPermissions or dontAsk.

With --model, --effort or --autocompact, a switch, every chat the run brings
back comes back with those values in place of the ones it had. They are the
only flags a switch can set. Each value is checked before anything else runs:
a plain model name, an effort level Claude Code knows, or a compaction window
of auto or at least 100000 tokens. --model keep resumes a chat with no
--model, so it stays on the model its session is on. A chat that is left or
held keeps its flags, and the calling chat is left out unless --only names it.

A background chat is resumed without flags, so Claude Code wakes the same
session with the options it saved for it. Only when --auto or a switch asks
for something else does it get flags, its saved ones with the new values in
place. Claude Code then starts a copy with a new session id, and the report
says so.

shutdown stops the chats the same safe way, the calling chat last, and
resumes none. It never upgrades, so --upgrade, --no-upgrade and --auto are refused before
anything is typed. Its run folder ends in -shutdown. After a chat exits on
the run's own /exit, its pane or tab is closed, but only while it is still
the one the plan saw and only a shell is in front in it, which is waited on
for up to HUB_RESTART_CLOSE_WAIT seconds. When the closed tab was in view,
the view goes back to the one coordinator chat (coordinator.return_focus).
A held chat, one that exited by
hand, one still running after /exit and a background chat keep their tabs,
and a restart never closes one. A chat that began in the background can
leave a dead background row in the chat listing. When the chat exited on the
run's own stop, the shutdown takes that row out with `claude rm`. That also
deletes the chat's job folder and worktree, so the row stays when either
could hold work, and the report says why. When one of a chat's rows has to
stay, every row of it stays. Before the removal, the options
Claude Code saved for the chat are kept in restart/kept-options/<session>.json
in the state folder, which only the user can read, so chats resume brings the
chat back with its tool limits. A row that saved no options adds no limit, so
the copy holds what the chat's other rows saved. When that copy can not be
written, or two of the chat's rows saved different options, the rows stay. A
copy is deleted when chats resume brings the chat back. Copies older than the
days a closed chat counts (coordinator.resume_first.days) are deleted when hub
writes a copy or chats resume brings a chat back.

The calling chat is checked each time one of its turns ends. While the run
waits for it, restart/pending/<session>.json in the state folder asks hub's
Stop hook check to write restart/pending/<session>.turn_end. After a turn
end, the chat must stay safe to stop for HUB_RESTART_SETTLE seconds, since a
hook can wake it at once. Busy, a dialog or typed text means not now, and it
is tried again at its next turn end. Background work of its own holds it at
once. Until its first turn end it is checked every poll, with the same
seconds of quiet before a stop, and after that also when no turn has ended
for HUB_RESTART_RECHECK seconds. When any step failed, the calling chat is
held, so it stays up to deal with the failure; if it exited by hand, it is
resumed in its tab all the same.

So a caller that can not go quiet is not deferred forever, the wait escalates.
Up to restart.force_after_minutes it waits the full settle hold. After that it
stops at the first clean turn boundary without the hold, which loses no work
since the boundary is a finished turn. After restart.hard_interrupt_after_minutes,
when the only thing left holding it is its own streaming turn, it presses Esc
to end that turn so it can stop, which discards the in-flight turn and fires
the restart.alert notification. A wait that would end at that point runs on
for HARD_MARGIN, so the hard interrupt is reached. Every other reason to wait,
a dialog, text in the box, an unsent draft or unreleased background work,
still holds it at every rung. A caller that exited by hand but whose own tab
is gone is resumed in the background with its kept flags, rather than left
not back, unless the chat already runs again somewhere, in which case it is
left where it runs.

Extras. Lines on a chat's screen that look like a pop-up or a side note
(POPUP) are saved to popups.txt in the run folder before the stop, and the
report names that file. With restart.alert on, a calling chat that ends NOT
BACK gets a notification with a sound on macOS, and, when only a shell is in
front in its tab, a no-op `: '<line>'` typed there that names the report. A
calling chat that ends HELD gets the notification only, since it still runs.
restart.progress_file, an absolute path, gets a progress record at each
stage, written only while the file is missing or already holds one.
restart.leftovers_command runs once at the end, without a shell, and only
when permissions.allow in Claude Code's settings.json holds exactly
Bash(<command>); the final report lists its output. That allow check is
the one in gap_steps.py, loaded by its path.

Gap steps. With restart.gap_steps on, a restart that brings the calling
chat back first runs the gap steps armed for it in gap_steps.py, while it
is down. A caller that exited by hand still gets its gap, one resumed by
hand does not, and none runs after an earlier step failed. The plan names
the steps and the wait, which is their time limits plus the runner's SLACK,
never more than its CAP seconds, and each step that would be refused, with
the reason. --no-gap-steps or the switch off skips them, and
the plan and the report say so. While they run, the caller's tab shows a
line with the time it comes back, when only a shell is in front there.
After the wait, gap_steps.py sweep kills what is left. The report and the
resume prompt carry a line per step. When a process is left, the calling
chat is not resumed: the report says NOT BACK with the groups and its
resume command, and the NOT BACK alert runs. An error in the gap itself
ends the same way. An armed step with a malformed file is skipped and
logged, as gap_steps.py says, so it never runs.

The tmux server comes from HUB_TMUX_SERVER (default: the user's own).
Timings, in seconds: HUB_RESTART_POLL, HUB_RESTART_EXIT_WAIT,
HUB_RESTART_RESUME_WAIT, HUB_RESTART_STILL, HUB_RESTART_CALLER_WAIT,
HUB_RESTART_RENAME_WAIT, HUB_RESTART_SETTLE, HUB_RESTART_WATCH,
HUB_RESTART_RECHECK, HUB_RESTART_CLOSE_WAIT, HUB_RESTART_LISTING_WAIT.
"""
import argparse
import fcntl
import functools
import glob
import importlib.util
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import (chat_notices, closed_chats, files, idle_chats, links, mail, newest, private_chats,  # noqa: E402
                 resolve, restart_answers, scheduled_prompts, sessions, tasks)
from hub import schedule as cron_schedule  # noqa: E402 - many functions here take a schedule string by that name
from hub.adapters import terminal  # noqa: E402

PART = "restart"
RETURN_FOCUS = "coordinator.return_focus"
AT_STOP_FLAG = "mail.at_stop"  # a held notice is also sent when the chat's reply ends, as mail's notices are
HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = "restart"
GAP_RUNNER = os.path.join(HERE, "gap_steps.py")
DUE_RESTART = os.path.join(HERE, "due_restart.py")


def load_gap_runner():
    """gap_steps.py, beside this file, by its path. Its allow check is the one copy the leftovers command uses too."""
    spec = importlib.util.spec_from_file_location("hub_part_restart_gap_steps", GAP_RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GAP = load_gap_runner()


def load_release_watch():
    """release_watch.py, beside this file, by its path. Its install_of is the one copy apply uses too."""
    spec = importlib.util.spec_from_file_location("hub_part_restart_release_watch",
                                                  os.path.join(HERE, "release_watch.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_due_restart():
    """due_restart.py, beside this file, by its path, for the outcome names a reload writes. python -I keeps this
    folder off sys.path, and only a reload needs it, so plan and run never load it."""
    spec = importlib.util.spec_from_file_location("hub_part_restart_due_restart", DUE_RESTART)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ANSWERS = restart_answers.FOLDER
PENDING = os.path.join(FOLDER, "pending")  # the calling chat a run waits for, and when its turn last ended
WAITING = os.path.join(FOLDER, "waiting")  # the runs that let their lock go and still wait for their calling chat
KEPT_OPTIONS = os.path.join(FOLDER, "kept-options")  # the options saved for each chat whose entry a shutdown removed


def timing(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


POLL = timing("HUB_RESTART_POLL", 2)
EXIT_WAIT = timing("HUB_RESTART_EXIT_WAIT", 60)
FIRST_TRY = timing("HUB_RESTART_FIRST_TRY", 60)  # a chat not ready by then is tried again after the others
RESUME_WAIT = timing("HUB_RESTART_RESUME_WAIT", 90)
LISTING_WAIT = timing("HUB_RESTART_LISTING_WAIT", 10)  # how long a failed chat listing is asked again, at the start and before a resume
RETURN_WAIT = 10  # how long a Return that failed may still arrive, since a stalled terminal keeps it in its queue
STILL = timing("HUB_RESTART_STILL", 30)  # typed text that stays this long is not being typed
CALLER_WAIT = timing("HUB_RESTART_CALLER_WAIT", 600)
RENAME_WAIT = timing("HUB_RESTART_RENAME_WAIT", 10)  # how long a chat that came back may take to reach its prompt
SETTLE = timing("HUB_RESTART_SETTLE", 15)  # how long the calling chat must stay safe after a turn end
WATCH = timing("HUB_RESTART_WATCH", 10)  # how often a wait looks at the chats it stopped
RECHECK = timing("HUB_RESTART_RECHECK", 60)  # the calling chat is checked this often even with no turn end
CLOSE_WAIT = timing("HUB_RESTART_CLOSE_WAIT", 5)  # after a shutdown stop, how long a tab may take to show only its shell
RESUME_IDLE_WAIT = timing("HUB_RESTART_RESUME_IDLE_WAIT", 10)  # how long a tab may take to reach an idle shell prompt before the resume is typed
RELOAD_LOOK = timing("HUB_RESTART_RELOAD_LOOK", 5)  # how long a reload waits for the line under its echo
CLOSE_SETTLE = timing("HUB_RESTART_CLOSE_SETTLE", 3)  # a failed resume's tab must stay a bare shell this long, with nothing launching, before it is closed
HARD_MARGIN = SETTLE * 2  # how long the caller's wait runs past the hard-interrupt point: Esc, the lag after it, a stop
ANSWER_SECONDS = 15 * 60  # an answer counts this long, so one from a round that never ran can not stop a chat


class ByHand(str):
    """A reason no later run can get past, so the chat needs a restart by hand."""


class UntilPrompt(str):
    """A reason the chat's next prompt can clear, such as text or a command left in its input box, so no run tries
    again before that prompt."""


TYPED = UntilPrompt("text is typed in its input box")
TYPING = UntilPrompt("text is being typed in its input box")
KEPT = UntilPrompt("its input box still holds the text that was there at the last try")
NO_LISTING = "the chat listing (claude agents --json) failed, so it could not be checked"
DIALOG_OPEN = "a question dialog is open"
DIALOG_SCREEN = "a dialog is open"
JOBS_RUN = "background work is running and the chat did not say it may stop"
NOT_TYPABLE = ByHand("its terminal is not an iTerm tab or tmux pane, so it can not be restarted in place")
NO_RECORD = "hub has no record of its terminal, because it started before hub ran"
NOT_SHELL = ByHand("it was not started from a shell, so /exit would close its tab")
NOT_SAVED = UntilPrompt("this chat's saved file is not there, so a resume could not bring it back, and hub leaves the "
                        "chat running")
NO_SAVED_PATH = "hub does not know where this chat's saved file is, so it leaves the chat running"
# Why plan() leaves the calling chat when the caller chose that itself, so a round it was not ordered to run
# leaves it no held notice. A --skip that names the calling chat gives it NOT_SELECTED, as it gives any chat.
CALLER_NOT_SELECTED = "the calling chat, not selected"
CALLER_OUT_OF_SWITCH = "the calling chat, left out of a model switch unless --only names it"
NOT_SELECTED = "not selected"
OTHER_RUN_WAITS = "another restart waits to stop it at the end of its turn"
CALLER_CHOSE = (CALLER_NOT_SELECTED, CALLER_OUT_OF_SWITCH, NOT_SELECTED)
TAB_GONE = "nothing was typed because its tab is gone"
UNREAD_TAB = "nothing was typed because the programs in its tab could not be read"
TAB_MOVED = "nothing was typed because its tab changed since the plan, or it could not be found again"
NO_CTRL_C = "nothing was typed because the Ctrl-C did not reach its tab"
TAB_NOT_FOUND = "its tab could not be found at the last look"  # a failed lookup too, so it is looked for again
LOOK_NOT_ANSWERED = ("its terminal did not answer when hub looked for its iTerm tab or tmux pane, so it is looked for "
                     "again")
NO_ANSWER = ("its tab did not answer when the resume line was typed, so the line may not have reached it. Check that "
             "it is not running first")
NOT_STARTED = ("the chat listing (claude agents --json) failed, so hub could not tell whether it already runs again, and "
               "started nothing. Check that it is not running first")
WINDOW_UNREAD = ("a window that can show any background chat is open, and hub can not read all of it, so a stop "
                 "could lose text typed there")
WINDOW_UNNAMED = "a window shows a background chat with text typed there, and hub can not tell which chat"
WINDOW_TEXT = "a window shows it with text typed there, and a stop would lose that text"
PROCESSES_UNREAD = ("hub could not list the running processes, so it can not tell whether a window shows it, and "
                    "holds every background chat")
# Reasons that end a wait at once, because waiting longer can not make them go.
FOLDER_GONE = "its folder {} is gone, so it could not come back"
FINAL = ("its process changed", "its tab changed", "its folder ", NOT_SHELL)
USER_TYPED = "the user typed in it again, so it is still in use"
REFUSED = ("auto mode refused its ready, which counts as a no until the user types in it or a ready of its own "
           "goes through")
ASKED_AGAIN = "it is asked again, since the user typed in it after its ready was refused"
CLOSE_REFUSED = "auto mode refused the coordinator's close of it, so it stays open until the user types in it"
# Reasons that hold a chat other than the caller at once: a person is at it, or it said no, so waiting would keep
# the others down.
ASKED = "it is asked first"
NOT_ANSWERED = "it did not answer ready"
UNASKED = "it is idle with nothing to lose, so it is not asked"
CHANGED = "it was to stop without a question, but "  # held at once, as it was never asked
REFUSED_CALL = "a tool call that auto mode refused waits for the user"
COORDINATOR = "it is a coordinator chat, where the user may be at work"
HOLD_COUNTS = 12 * 3600  # a chat that answered hold this recently is asked again, never stopped without a question
TIME_OF_DAY = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")  # what a chat writes after hold --until, such as 18:00
JOB_KINDS = ("job", "agent")  # the task list's shells, monitors and agents
SCREEN_REASONS = {"busy": "it is at work on its screen", "dialog": DIALOG_SCREEN, "exit-dialog": DIALOG_SCREEN,
                  "draft": "it has an unsent feedback draft", "jobs": "background work runs on its screen"}
OUTSIDE_TOOL = re.compile(rb'"name":\s*"mcp__')  # a tool call's name in a chat's log, as Claude Code writes it
LOGS_READ = {}  # {log path: (offset, found)}: how far why_ask read each log, and whether it found an outside tool
RELAY = None  # the permission relay's store, once loaded
AT_ONCE = (DIALOG_OPEN, DIALOG_SCREEN, TYPING, WINDOW_UNREAD, WINDOW_UNNAMED, WINDOW_TEXT, PROCESSES_UNREAD,
           USER_TYPED, REFUSED, ASKED_AGAIN, CLOSE_REFUSED)
ANSWERED_HOLD = "it answered hold: "
# Reasons that end a check's wait for its caller at once, since waiting longer can not make them go.
CALLER_AT_ONCE = (USER_TYPED, REFUSED, ASKED_AGAIN)

# The flags of `claude --help` in 2.1.346, with the -file forms its text names, by how many words each takes. They
# come back with the chat.
VALUE_FLAGS = {"--model", "--effort", "--permission-mode", "--agent", "--agents", "--settings", "--setting-sources",
               "--autocompact", "--fallback-model", "--system-prompt", "--system-prompt-file",
               "--append-system-prompt", "--append-system-prompt-file", "--system-prompt-snapshot", "--plugin-dir",
               "--plugin-url", "--debug-file", "--remote-control-session-name-prefix"}
MANY_VALUE_FLAGS = {"--add-dir", "--mcp-config", "--allowedTools", "--allowed-tools", "--disallowedTools",
                    "--disallowed-tools", "--tools", "--betas"}  # every word up to the next flag
OPTIONAL_VALUE_FLAGS = {"--debug", "-d", "--remote-control", "--prompt-suggestions"}
BOOL_FLAGS = {"--chrome", "--no-chrome", "--dangerously-skip-permissions",
              "--allow-dangerously-skip-permissions", "--brief", "--strict-mcp-config", "--restricted", "--safe-mode",
              "--bare", "--disable-slash-commands", "--ide", "--verbose", "--ax-screen-reader",
              "--exclude-dynamic-system-prompt-sections"}
# These never come back, by their count of words too. They say which session to open or where, and the resume does
# that itself, or they act once at the start, or they work only with --print.
START_VALUE_FLAGS = {"--session-id", "-n", "--name", "--environment", "--input-format", "--output-format",
                     "--json-schema", "--max-budget-usd", "--permission-prompts"}
START_MANY_VALUE_FLAGS = {"--file"}
START_OPTIONAL_VALUE_FLAGS = {"--resume", "-r", "--from-pr", "--teleport", "--cloud", "--worktree", "-w"}
START_BOOL_FLAGS = {"--print", "-p", "--continue", "-c", "--fork-session", "--bg", "--background", "--desktop",
                    "--tmux", "--allow-account-switch", "--no-session-persistence", "--include-hook-events",
                    "--include-partial-messages", "--forward-subagent-text", "--replay-user-messages"}
START_FLAGS = START_VALUE_FLAGS | START_MANY_VALUE_FLAGS | START_OPTIONAL_VALUE_FLAGS | START_BOOL_FLAGS
KNOWN_FLAGS = VALUE_FLAGS | MANY_VALUE_FLAGS | OPTIONAL_VALUE_FLAGS | BOOL_FLAGS | START_FLAGS
# A word in the name of a flag hub does not know that says the flag limits what the chat may do.
LIMIT_WORD = re.compile(r"(?:^|-)(?:no|not|deny|denied|disallow\w*|disable\w*|block\w*|forbid\w*|prevent\w*|"
                        r"restrict\w*|strict|read|readonly|only|safe|sandbox\w*|limit\w*|max|without|exclude\w*|"
                        r"isolat\w*|lock\w*|require\w*|allow\w*|managed|permission\w*)(?=-|$)", re.I)
TYPED_MOST = 8000  # a longer line of flags may not fit in one tmux command
SHELLS = sessions.SHELLS | {"tcsh", "csh"}
# Shells that read a typed line in raw mode with their own line editor, so a long resume line reaches them whole.
# A shell without one, such as dash or Debian's sh, reads through the terminal's own line buffer, which cuts a line
# past MAX_CANON: 1,024 bytes on macOS (measured with dash) and 4,096 on Linux.
LINE_EDITORS = {"bash", "zsh", "fish", "sh"}
ANSI_QUOTES = {"bash", "zsh", "ksh"}  # shells that read $'\n' as a line break
MAC_SH = "/var/select/sh"  # on macOS, /bin/sh runs the shell this link names
CUT_LINE = 1000 if sys.platform == "darwin" else 4000  # the longest resume line typed into such a shell
COMMAND_OPTION = re.compile(r"-[a-zA-Z]*c[a-zA-Z]*")  # -c, also joined with other options, as in -lc or -euxc
# A shell option that takes the next word as its value, such as -o pipefail or --rcfile x
VALUE_OPTION = r"(?:[-+][a-zA-Z]*[oO]|--rcfile|--init-file)"
SHELL_PATH = r"(?:[^\s;&|]*/)?(?:" + "|".join(sorted(SHELLS)) + ")"
# A command that ends by starting a shell, such as `claude; exec zsh`, `claude; "${SHELL:-zsh}" -l`,
# `claude; exec env zsh` or `claude; bash --rcfile x`
ENDS_IN_SHELL = re.compile(r"(?:;|&&)\s*(?:exec\s+)?(?:(?:/\S*/)?env\s+(?:(?:-i|-|\w+=[^\s;&|]*)\s+)*)?"
                           r"(?:\"?\$(?:SHELL|\{SHELL(?::?-" + SHELL_PATH + r")?\})\"?|" + SHELL_PATH + ")"
                           r"(?:\s+(?:" + VALUE_OPTION + r"\s+[^\s;&|]+|-\S+))*\s*;?\s*$")
JSON_VALUE = re.compile(r"^(--[\w-]+=)?\s*[{\[].*", re.S)  # a flag's value, alone or after --flag=
COPY_NOTE = re.compile(r"started a copy as ([\w-]+)")  # what claude --bg --resume prints when it was given flags
AUTO = ["--permission-mode", "auto"]
# The flags --auto replaces. It never gives a chat bypassPermissions, dontAsk or a skip-permissions flag.
MODE_FLAGS = {"--permission-mode", "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions"}
# A switch may set these three flags and nothing else, so it can never widen what a chat may do.
SWITCH = ("model", "effort", "autocompact")
# opus[1m] asks for the 1M window. Bedrock and Vertex ids also hold :, / and @, as in us.anthropic.<model>-v1:0.
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,199}(\[1m\])?")
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultracode")
COMPACT = re.compile(r"([0-9]{1,7})([kKmM]?)")
COMPACT_FLOOR = 100000  # Claude Code takes auto or a window of at least this many tokens
TO_DO = ("restart", "stop")  # the plan actions that stop a chat: restart in a run, stop in a shutdown
RULE_START = "─"
PROMPT = "❯"
# The marks of a window on background chats, as Claude Code 2.1.355 draws them (window_view).
PEEK_TOP, PEEK_BOTTOM, PEEK_REPLY, PEEK_PLACEHOLDER = "╭", "╰", "│ " + PROMPT, "reply"
PEEK_EMPTY = "space to close"  # the footer of a peek with nothing typed in its reply input
PEEK_SELECTED = re.compile(PROMPT + r" \S (\S.*?)(?:\s{2,}|$)")  # the list's selected line: mark, status, name
LIST_ENDS = ("? for shortcuts", "enter to resume it")  # the list's footer, also once the chat it showed exited
WINDOW_NAME = re.compile(r"─+ (.+?) ─$")  # the chat's name at the right end of the rule above its box
RELOAD = "/reload-plugins"
RELOAD_ECHO = f"{PROMPT} {RELOAD}"  # the line Claude Code draws for a sent /reload-plugins, below the done line
RELOADED_LINE = "Reloaded:"  # how the line under that echo starts when the reload worked
# The whole lower-case footer of Claude Code 2.1.358 is matched, so a slash menu hint does not read as a dialog.
DIALOG = re.compile(r"Enter to (select|confirm)|Esc to (?!interrupt)\w+|↑/↓ to navigate"
                    r"|(?i:enter to confirm · esc to cancel)")
DRAFT = re.compile(r"\bfeedback drafts?\b")
EXIT_DIALOG = "Background work is running"
# The exit dialog of Claude Code 2.1.358, from its header down to its footer, which is matched in any case.
EXIT_HEADER = [EXIT_DIALOG, "The following will stop when you exit:"]
EXIT_OPTION_WORDS = ["Exit and stop tasks", "Move to background and exit", "Stay"]
EXIT_OPTIONS = [f"{PROMPT} 1. {EXIT_OPTION_WORDS[0]}", f"2. {EXIT_OPTION_WORDS[1]}", f"3. {EXIT_OPTION_WORDS[2]}"]
EXIT_OPTION_MARKS = re.compile(rf"^(?:{PROMPT}\s*)?\d+\.\s+")
EXIT_FOOTER = "enter to confirm · esc to cancel"
EXIT_ROW_SPLIT = " · "  # a row is kind · when · words, and only the words may hold the mark again
EXIT_UNREAD = "the exit dialog could not be read"
OTHER_DIALOG = "a dialog opened after /exit"
# A count after the arrow, such as "← 2 agents", is of other background chats waiting on the user, not this chat's work.
JOBS = re.compile(r"(?<!← )\b\d+ (background )?(shells?|agents?|tasks?|monitors?|jobs?)\b|still running")
# The marks that open a message, a reply, a tool call or the line about the turn. A quote of one in a reply is indented.
# Claude Code opens replies and tool calls with ⏺ on macOS and with ● elsewhere.
MARK = re.compile(r"[❯›∷⏺●·✢✳✶✻✽*]\s")
# The title row of hub's band, which sits right above the input box, such as "1 hub ── ● WEB 1/3".
# The rows under it list the board, and a busy task there starts with ● too.
BAND_TITLE = re.compile(r"\d+ hub ──")
BAND_BUSY = "●"
# Claude Code's line once a turn is over while its own work goes on, such as
# "✻ Cooked for 2m 5s · done 19:54 · 1 shell still running".
TURN_DONE = re.compile(r"[·✢✳✶✻✽*] \S+ for .+ · done .+ still running$")
FOOTER_END = "↓ to manage"  # comes after the place of "esc to interrupt" in the footer of a chat with work of its own
JOB_FILES = {"state.json", "timeline.jsonl"}  # Claude Code's own files in a background chat's job folder
WORKTREES = "/.claude/worktrees/"
ENTRY_ID = re.compile(r"[0-9a-f]{8}")  # never a name, which claude rm takes too
VERSION = re.compile(r"\d+(?:\.\d+)+")
POPUP = re.compile(r"Heads up|side agent|You should know", re.I)  # pop-up and side-note lines kept before a stop
PROGRESS_TITLE = "Claude restart"  # a progress file holding a record with another title is never written over
ALERT_TITLE = "hub restart"


def log(text):
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def call(args, timeout=60, **options):
    """Run a program and return (exit code, output). A missing program or a timeout is exit 127 or 124."""
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                              **options)
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, ""
    return done.returncode, done.stdout + done.stderr


def call_watching(args, watch, timeout=60, **options):
    """call(), but watch() runs about every POLL seconds while the program runs. A failed watch() is only logged,
    so the program always runs to its end."""
    with tempfile.TemporaryFile("w+") as output:
        try:
            process = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT, text=True,
                                       stdin=subprocess.DEVNULL, **options)
        except FileNotFoundError:
            return 127, ""
        end = time.time() + timeout
        while True:
            try:
                code = process.wait(timeout=POLL)
                break
            except subprocess.TimeoutExpired:
                if time.time() >= end:
                    process.kill()
                    process.wait()
                    return 124, ""
            try:
                watch()
            except Exception as error:
                log(f"error while the program ran: {error!r}")
        output.seek(0)
        return code, output.read()


# flags and answers

CHILDREN = ("ask_first", "idle_without_answer", "upgrade", "terminal", "wait_minutes", "force_after_minutes",
            "hard_interrupt_after_minutes", "alert", "progress_file", "leftovers_command", "gap_steps", "release_watch")


def flag_values(cwd=None):
    """{flag id: value or None} for the restart part, its children, coordinator.return_focus and mail.at_stop,
    None when a flag does not run."""
    section = resolve.current(cwd)["tools"]["claude_code"]["flags"]
    found = {}
    for flag_id in (PART, *(f"{PART}.{child}" for child in CHILDREN), RETURN_FOCUS, AT_STOP_FLAG):
        record = section.get(flag_id) or {}
        found[flag_id] = record.get("value") if record.get("runs") else None
    return found


def counts_for(data, kind):
    """Whether an answer counts for a run of this kind. ready counts only for the kind it was given for,
    a restart when it names none, and hold counts for both, as it only ever keeps a chat up."""
    return data.get("answer") == "hold" or data.get("for", "restart") == kind


def answers(kind="restart"):
    """{session: answer} of the answers given in this round for this kind of run. An older one belongs to a
    round that never ran."""
    return {session: data for session, data in restart_answers.stored().items()
            if still_counts(data) and counts_for(data, kind)}


def answered_hold(answer):
    """Why a chat that answered hold is left."""
    return ANSWERED_HOLD + (answer.get("why") or "no reason given")


def still_counts(data):
    """A hold with --until counts until its time. Every other answer counts for ANSWER_SECONDS."""
    until = restart_answers.number(data.get("until"))
    if data.get("answer") == "hold" and until is not None:
        return time.time() < until
    return fresh(data.get("time"))


def next_time_of_day(text, now):
    """The next moment after now, in seconds, at a local time of day such as 18:00, or None when text is not one."""
    match = TIME_OF_DAY.fullmatch(text.strip())
    if not match:
        return None
    day = time.localtime(now)
    moment = (day.tm_year, day.tm_mon, day.tm_mday, int(match[1]), int(match[2]), 0, 0, 0, -1)
    today = time.mktime(moment)
    return int(today if today > now else time.mktime(moment[:2] + (moment[2] + 1,) + moment[3:]))


def fresh(answered_at):
    try:
        age = time.time() - float(answered_at)
    except (TypeError, ValueError):
        return False
    return 0 <= age <= ANSWER_SECONDS


def clear_answers(picked=None, started=None):
    """Use up the answers: every one, or with picked only the answers of those sessions. With started, the time the
    run began, an answer given after it stays, since the run did not use it, such as a hold given while it waited.
    The answer of a calling chat that another run still waits to stop stays too."""
    folder = files.state_path(ANSWERS)
    os.makedirs(folder, exist_ok=True)
    for name in os.listdir(folder):
        if picked is not None and name.removesuffix(".json") not in picked:
            continue
        if restart_answers.waits_to_stop(name.removesuffix(".json")):
            continue  # another run still waits to stop this calling chat, and goes by its answer
        if started is not None and given_after(os.path.join(folder, name), started):
            continue
        try:
            os.unlink(os.path.join(folder, name))
        except OSError:
            pass


def use_up_readies_taken_in(rows):
    """A ready the run took in while it waited, and then stopped the chat by, is used up like one the plan counted.
    One the chat gave after that stays."""
    for row in rows:
        path = restart_answers.path_for(row["session"]) if row.get("ready_taken_in") else None
        answer = restart_answers.read_if_good(path) if path else None
        if isinstance(answer, dict) and answer.get("time") == row["ready_taken_in"]:
            try:
                os.unlink(path)
            except OSError:
                pass


def given_after(path, moment):
    """Whether the answer in this file was given after the moment. An answer that can not be read was not."""
    answer = restart_answers.read_if_good(path)
    given = restart_answers.number(answer.get("time")) if isinstance(answer, dict) else None
    return given is not None and given > moment


def picked_sessions(options, rows):
    """The sessions a run with --only picks, whose answers it uses up, or None for a run that covers every chat.

    A shutdown that closes one chat leaves the other chats' answers alone, so a hold or a ready given for
    another round still counts."""
    only = names(options.only)
    return {row["session"] for row in rows if selected(row["name"], only)} if only else None


def own_session():
    """The session of the chat this process runs in: the record whose pid is one of its parents."""
    by_pid = {data.get("pid"): data for data in sessions.records() if sessions.is_alive(data)}
    pid = os.getppid()
    for _ in range(12):
        if pid in by_pid:
            return by_pid[pid]["session"]
        info = sessions.process_info(pid)
        if not info or info["ppid"] <= 1:
            return None
        pid = info["ppid"]
    return None


# a chat's screen

def tail(screen, count=40):
    """The screen's last count rows that are not blank, right-stripped, or all of them when count is None."""
    lines = [line.rstrip() for line in (screen or "").splitlines() if line.strip()]
    return lines if count is None else lines[-count:]


def is_rule(line):
    return line.lstrip().startswith(RULE_START)


def box_start(lines):
    """The index of the rule above the input box, or None. A dialog takes the box's place while it is open."""
    for index in range(len(lines) - 1, 0, -1):
        if lines[index].startswith(PROMPT) and is_rule(lines[index - 1]):
            return index - 1
    return None


def exit_dialog_items(screen):
    """The rows of the exit dialog at the bottom of the screen, as (kind, when, words) in screen order, or None when
    the screen does not end in an exit dialog read in full: its footer, the three options with the cursor on the
    first, one or more rows of three parts, its two header lines."""
    lines = [line.strip() for line in tail(screen, None)]
    if len(lines) < 7 or lines[-1].lower() != EXIT_FOOTER or lines[-4:-1] != EXIT_OPTIONS:
        return None
    items = []
    for index in range(len(lines) - 5, 0, -1):
        if lines[index - 1:index + 1] == EXIT_HEADER:
            return items[::-1] or None
        parts = tuple(part.strip() for part in lines[index].split(EXIT_ROW_SPLIT, 2))
        if len(parts) != 3 or not all(parts):
            return None
        items.append(parts)
    return None


def exit_options_above_footer(lines):
    """Whether the three rows above the footer are the exit dialog's options, with the cursor mark and the numbers
    taken off, so the dialog can only be the exit dialog even when its other rows can not be read."""
    lines = [line.strip() for line in lines if line.strip()]
    if len(lines) < 4 or lines[-1].lower() != EXIT_FOOTER:
        return False
    return [EXIT_OPTION_MARKS.sub("", line) for line in lines[-4:-1]] == EXIT_OPTION_WORDS


def exit_dialog_shown(screen):
    """Whether the screen may show the exit dialog: its header in the live rows, or its options above the footer."""
    return screen_state(screen) == "exit-dialog" or exit_options_above_footer(tail(screen, None))


def named_rows(rows):
    """The dialog rows as exit_meets.md lists them, such as: the scheduled task "frost check" (runs once in 7h)."""
    return listed([f'the {kind} "{words}" ({when})' for kind, when, words in rows])


def listed(words):
    """The words as one list in a sentence, such as: a, b and c."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def caller_exit_answer(screen, session, jobs_may_stop):
    """(key, why, stopped_timers) for the calling chat's screen after /exit. key is "enter", "esc" or None.
    Return when every row is a timer of the chat's note, or when jobs may stop. Esc when a row is not, or when the
    dialog can not be read but can only be the exit dialog. No key for any other dialog: why is then None when the
    reader did not start, so today's dialog check goes on, else OTHER_DIALOG."""
    if not exit_dialog_shown(screen):
        return None, None, []
    items = exit_dialog_items(screen)
    if items is None:
        if not exit_options_above_footer(tail(screen, None)):
            return None, OTHER_DIALOG, []
        return ("enter", None, EXIT_UNREAD) if jobs_may_stop else ("esc", EXIT_UNREAD, [])
    found = scheduled_prompts.matches(session, items)
    if found is not None:
        return "enter", None, [{"id": note_id, "once": once, "schedule": schedule, "when": when, "words": words}
                               for (note_id, once, schedule), (_kind, when, words) in zip(found, items)]
    if jobs_may_stop:
        return "enter", None, [{"kind": kind, "when": when, "words": words} for kind, when, words in items]
    # The rows that fail alone, or every row when each passes alone, such as two rows that take one entry.
    failing = [row for row in items if scheduled_prompts.matches(session, [row]) is None] or items
    return "esc", text("exit_meets.md", items=named_rows(failing)), []


def input_text(screen):
    """The text in the chat's input box, which a stop would lose."""
    lines = tail(screen)
    start = box_start(lines)
    return "" if start is None else box_text(lines, start)


def box_text(lines, start):
    """The text in the input box whose rule is lines[start]."""
    text = [lines[start + 1][len(PROMPT):].strip()]
    for line in lines[start + 2:]:
        if is_rule(line):
            break
        text.append(line.strip())
    return " ".join(part for part in text if part)


def screen_state(screen):
    """idle, busy, dialog, exit-dialog, draft, typed-text or jobs."""
    lines = tail(screen, 14)
    bottom = "\n".join(lines)
    start = box_start(lines)  # with the box on screen, dialog text above it is old
    live = "\n".join(lines[start:]) if start is not None else bottom
    footer = "\n".join(lines[-3:])
    if EXIT_DIALOG in live:
        return "exit-dialog"
    if DIALOG.search(live):
        return "dialog"
    if "esc to interrupt" in bottom:
        return "busy"
    if DRAFT.search(footer):
        return "draft"
    if input_text(screen):
        return "typed-text"
    if JOBS.search(footer):
        return "jobs"
    return "idle"


def turn_over(screen, command="/exit"):
    """Whether the screen proves that the turn is over and only the chat's own work goes on.

    Two signs must agree. The last mark above the input box is the done line,
    which Claude Code draws after the Stop hooks and which names the work. The
    footer counts the work and shows FOOTER_END, so a narrow terminal did not
    cut "esc to interrupt" off it. Once the command is in the box, the done line
    decides alone, since /exit covers the footer with its menu. A band title
    with another kind of mark under it is an old one, and a ● line under that is
    a reply. The echo of an earlier /reload-plugins sits below the done line
    and is no mark.
    """
    lines = tail(screen, 200)
    start = box_start(lines)
    if start is None:
        return False
    above = lines[:start]
    is_mark = lambda line: bool(MARK.match(line)) and line != RELOAD_ECHO  # noqa: E731
    band = max((index for index, line in enumerate(above) if BAND_TITLE.match(line)), default=start)
    if any(is_mark(line) and not line.startswith(BAND_BUSY) for line in above[band + 1:]):
        band = start
    marks = [line for index, line in enumerate(above)
             if is_mark(line) and not (index > band and line.startswith(BAND_BUSY))]
    if not marks or not TURN_DONE.match(marks[-1]):
        return False
    if input_text(screen) == command:
        return True
    footer = "\n".join(lines[-3:])
    return bool(JOBS.search(footer)) and FOOTER_END in footer and "esc to interrupt" not in footer


def footer_jobs(screen):
    """How much background work the footer counts, such as 3 for "2 shells · 1 monitor", and 0 when it counts none."""
    footer = [line for line in tail(screen, 3) if JOBS.search(line)]
    return sum(int(number) for found in JOBS.finditer(footer[-1]) for number in re.findall(r"\d+", found[0])) \
        if footer else 0


def own_footer_jobs(session):
    """What the footer of the chat this runs in counts now, or None when its screen can not be read, such as for a
    background chat or a terminal hub can not look into."""
    try:
        kinds = kinds_for(flag_values(os.getcwd()).get(f"{PART}.terminal"))
        screen = terminal.screen(terminal.locate(sessions.record(session), os.environ.get("HUB_TMUX_SERVER") or None,
                                                 kinds))
    except Exception:  # noqa: BLE001 - a screen that can not be read must not stop the answer
        return None
    return footer_jobs(screen) if (screen or "").strip() else None


def jobs_named(screen):
    """The footer's words about the background work, such as "2 shells still running"."""
    parts = [part.strip() for line in tail(screen, 3) for part in line.split("·")]
    return next((part for part in reversed(parts) if JOBS.search(part)), "")


# the calling chat's turn ends

def pending_path(session, suffix):
    return files.state_path(os.path.join(PENDING, sessions.SAFE_ID.sub("", str(session)) + suffix))


def turn_end_time(session):
    """When the chat's turn last ended, as hub's Stop hook check marked it, or None."""
    try:
        return os.path.getmtime(pending_path(session, ".turn_end"))
    except OSError:
        return None


def remove(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def kept_path(session):
    return files.state_path(os.path.join(KEPT_OPTIONS, sessions.SAFE_ID.sub("", str(session)) + ".json"))


def keep_options(session, state):
    """Keep the options Claude Code saved for the chat in state.json, for chats resume, in a file only the user can
    read, since a value can hold a key. Raises OSError when the copy can not be written."""
    path = kept_path(session)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    prune_kept_options()
    remove(path)  # a link there would take the copy elsewhere, and an older file would give it its own mode
    files.write_json(path, {"respawnFlags": state.get("respawnFlags")} if isinstance(state, dict) else state)
    os.chmod(path, 0o600)


def kept_flags(session):
    """What split_flags says about the options kept for the chat, or None when hub kept none."""
    path = kept_path(session)
    return flags_saved_in(path) if os.path.lexists(path) else None


def drop_kept_options(session):
    """Delete the chat's copy once it is back, and every copy older than the days a closed chat counts."""
    remove(kept_path(session))
    prune_kept_options()


def prune_kept_options():
    """Delete every copy older than the days chats find offers a closed chat (coordinator.resume_first.days)."""
    folder = files.state_path(KEPT_OPTIONS)
    days = closed_chats.days_set(resolve.current(os.getcwd())["tools"]["claude_code"]["flags"])
    oldest = time.time() - days * 86400
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        path = os.path.join(folder, name)
        try:
            if os.lstat(path).st_mtime < oldest:
                os.unlink(path)
        except OSError:
            pass


def mark_pending(session, started):
    """Ask the Stop hook check to mark this chat's turn ends, after clearing marks no live run uses."""
    folder = files.state_path(PENDING)
    os.makedirs(folder, exist_ok=True)
    for name in os.listdir(folder):
        data = files.read_json(os.path.join(folder, name)) if name.endswith(".json") else None
        if name.endswith(".json") and not (isinstance(data, dict) and same_run(data.get("pid"), data.get("start"))):
            remove(os.path.join(folder, name))
            remove(os.path.join(folder, name[:-5] + ".turn_end"))
    remove(pending_path(session, ".turn_end"))
    files.write_json(pending_path(session, ".json"),
                     {"pid": os.getpid(), "start": own_start(), "session": session, "started": started})


def clear_pending(session):
    remove(pending_path(session, ".json"))
    remove(pending_path(session, ".turn_end"))


# the plan

def split_flags(args):
    """(the flags a chat comes back with, with their values, and the names of the flags hub does not know).

    The words are read as Claude Code reads them. --flag=value takes that one value and no word after it. A flag
    with one value takes the next word, whatever it is. One with many values takes every word up to the next flag.
    Words that belong to no flag are the prompt the chat was started with, as is everything after --, and a
    prompt is never sent again.
    """
    words, keep, unknown, index = list(args or []), [], [], 1
    while index < len(words) and words[index] != "--":
        word, start = words[index], index
        index += 1
        if len(word) < 2 or not word.startswith("-"):
            continue
        name = word.partition("=")[0]
        index = past_values(words, index, word)
        if name not in KNOWN_FLAGS:
            unknown.append(name)
        elif name not in START_FLAGS:
            keep += words[start:index]
    return keep, unknown


def past_values(words, index, flag):
    """The index of the first word after the values of flag, whose values start at index, read as Claude Code
    reads them. A flag hub does not know takes no value."""
    name, joined, _ = flag.partition("=")
    if joined:
        return index
    if name in VALUE_FLAGS | START_VALUE_FLAGS:
        return index + 1
    if name in MANY_VALUE_FLAGS | START_MANY_VALUE_FLAGS:
        return next((place for place in range(index + 1, len(words)) if is_flag(words[place])), len(words))
    if name in OPTIONAL_VALUE_FLAGS | START_OPTIONAL_VALUE_FLAGS:
        return index + (index < len(words) and not is_flag(words[index]))
    return index


def command_word(args):
    """The first word of a command line, the program left out, that belongs to no flag, such as "agents" in
    `claude --model x agents`, or None when there is none before --."""
    index = 0
    while index < len(args) and args[index] != "--":
        word = args[index]
        if not is_flag(word):
            return word
        index = past_values(args, index + 1, word)
    return None


def is_flag(word):
    return len(word) > 1 and word.startswith("-")


def flags_problem(flags, unknown):
    """Why a chat with these flags can not come back as it was, so it is left running, or None."""
    if unknown is None:
        return "the options Claude Code saved for it could not be read, and with new flags it would lose them"
    limits = [name for name in unknown if LIMIT_WORD.search(name.lstrip("-"))]
    if limits:
        return f"it was started with {', '.join(limits)}, a limit hub does not know and would lose in a restart"
    # A terminal reads character 127 as backspace, which can take away the quote that holds the value together.
    if any((ord(character) < 32 and character != "\n") or ord(character) == 127
           for word in flags for character in word):
        return "a value of one of its flags holds a tab or another control key, which can not be typed in its tab"
    if len(shlex.join(flags).encode()) > TYPED_MOST:
        return "its flags are too long to type in its tab"
    return None


def without_json(flags):
    """The flags with {...} in place of each value in JSON, because such a value can hold a key."""
    return [JSON_VALUE.sub(r"\1{...}", word) for word in flags]


def shown_flags(flags):
    """The flags for the plan, each value on one line and none in JSON."""
    return " ".join(shlex.quote(" ".join(word.split())[:200]) for word in without_json(flags))


def saved_flags(background_id):
    """What split_flags says about the options Claude Code saved for this background chat.

    When they are missing or can not be read, the unknown flags are None, since a limit may be among them."""
    return flags_saved_in(os.path.join(links.claude_dir(), "jobs", background_id, "state.json"))


def flags_saved_in(path):
    """saved_flags for the state.json at path, or a copy of its options that keep_options wrote."""
    try:
        state = files.read_json(path)
    except (OSError, ValueError):
        return [], None
    saved = state.get("respawnFlags") or [] if isinstance(state, dict) else None
    if not isinstance(saved, list) or not all(isinstance(word, str) for word in saved):
        return [], None
    return split_flags(["claude", *saved])


def background_flags(saved, auto, switch):
    """The flags a background chat is resumed with, or none when the run asks for nothing it does not have.

    Without flags Claude Code wakes the same session with the options it saved for it. With any flag it starts
    a copy with a new session id, which has only the flags on the line, so that line carries the saved ones too.
    """
    flags = auto_flags(saved) if auto else saved
    asked = {key: value for key, value in (switch or {}).items() if value != "keep"}
    return [] if sorted(set_flags(flags, asked)) == sorted(saved) else set_flags(flags, switch or {})


def auto_flags(flags):
    """The flags with any permission mode or skip-permissions flag swapped for --permission-mode auto."""
    return without_mode(flags) + AUTO


def without_mode(flags):
    """The flags without any permission mode or skip-permissions flag."""
    words, keep, index = list(flags), [], 0
    while index < len(words):
        if words[index] == "--permission-mode":
            index += 2
            continue
        if words[index].split("=", 1)[0] not in MODE_FLAGS:
            keep.append(words[index])
        index += 1
    return keep


def switch_of(options):
    """{"model", "effort", "autocompact": value or None} from the run's options, or None when none is given."""
    switch = {key: getattr(options, key, None) for key in SWITCH}
    return switch if any(value is not None for value in switch.values()) else None


def check_switch(options):
    """The refusal for a switch value that is not safe to put on a resume line, else None.

    Every value must be one plain word of a known shape, so none can carry a
    second flag or a shell command into the line typed in a chat's tab.
    """
    switch = switch_of(options)
    if not switch:
        return None
    if options.shutdown:
        return "A shutdown resumes no chat, so it takes no --model, --effort or --autocompact. Nothing was done."
    model, effort, compact = switch["model"], switch["effort"], switch["autocompact"]
    if model is not None and model != "keep" and not MODEL_NAME.fullmatch(model):
        return (f"--model takes keep or one plain model name, such as fable or claude-opus-5-5, and {model!r} is "
                "not one. Nothing was done.")
    if effort is not None and effort not in EFFORTS:
        return f"--effort takes one of {', '.join(EFFORTS)}, and {effort!r} is not one. Nothing was done."
    if compact is not None and compact != "auto" and (compact_tokens(compact) or 0) < COMPACT_FLOOR:
        return (f"--autocompact takes auto or a window of at least {COMPACT_FLOOR} tokens, written such as "
                f"200000, 500k, 1M or 200, and {compact!r} is not one. Nothing was done.")
    return None


def compact_tokens(value):
    """The tokens a compaction window stands for, read as Claude Code reads it, or None when it is not one.
    500k is 500000, 1M is 1000000, and a bare 100 to 1000 counts in thousands."""
    found = COMPACT.fullmatch(value)
    if not found:
        return None
    number, unit = int(found.group(1)), found.group(2).lower()
    if unit:
        return number * (1000 if unit == "k" else 1000000)
    return number * 1000 if 100 <= number <= 1000 else number


def set_flags(flags, switch):
    """The flags with the switch's --model, --effort and --autocompact in place of the ones the chat had.

    Only a flag the switch sets is dropped, in either spelling. --model keep
    drops --model and adds none, so a resume brings back the model the
    session is on, such as one changed with /model inside the chat.
    """
    dropped = {f"--{key}" for key, value in switch.items() if value is not None}
    words, keep, index = list(flags), [], 0
    while index < len(words):
        if words[index] in dropped:
            index += 2
            continue
        if words[index].split("=", 1)[0] not in dropped:
            keep.append(words[index])
        index += 1
    return keep + [word for key, value in switch.items() if value not in (None, "keep") for word in (f"--{key}", value)]


def switch_line(switch):
    """The one line that says which switch was asked, for the plan, the log and the report."""
    asked = ", ".join(f"{key} {value}" for key, value in switch.items() if value is not None)
    line = (f"Switch asked: {asked}. Only the chats this run brings back get it, and a chat it leaves or holds "
            "keeps what it had.")
    if switch.get("effort") == "ultracode":
        line += " hub can not read back --effort ultracode, so check it in each chat."
    return line


def is_shell(info):
    return os.path.basename(info["name"]).lstrip("-") in SHELLS


def shell_target(words):
    """What a shell's command line gives it to run in place of its prompt: ("command", option) for -c, ("script",
    word) for the first word that is not an option, or None for a shell that waits at its prompt."""
    rest = iter(words[1:])
    for word in rest:
        if COMMAND_OPTION.fullmatch(word):
            return ("command", word)
        if word == "--":
            script = next(rest, None)
            return ("script", script) if script else None
        if re.fullmatch(VALUE_OPTION, word):
            next(rest, None)
        elif not word.startswith(("-", "+")):
            return ("script", word)
    return None


def runs_one_command(info):
    """Whether a shell was started with -c for one command that leaves no shell behind when it ends."""
    target = shell_target(info["args"])
    return bool(target) and target[0] == "command" and not ENDS_IN_SHELL.search(" ".join(info["args"]))


def shell_name(words):
    return os.path.basename(words[0]).lstrip("-")


def at_prompt(words):
    """Whether a command line is a shell waiting at its prompt, not one that runs a script or a -c command."""
    return shell_name(words) in SHELLS and not shell_target(words)


def program_name(words):
    """The name a report gives a program in front: the script a shell runs, else the program itself."""
    target = shell_target(words) if shell_name(words) in SHELLS else None
    if target and target[0] == "script":
        return os.path.basename(target[1])
    return shell_name(words) if target else os.path.basename(words[0])


def another_program(words):
    """The reason nothing was typed into a tab where the program with this command line runs."""
    return f"nothing was typed because another program runs in its tab ({program_name(words)})"


def real_shell(words):
    """The name of the shell with this command line. sh counts by what it really is, such as dash on Debian, or on
    macOS the shell that /var/select/sh names."""
    name = shell_name(words)
    if name != "sh":
        return name
    path = words[0].lstrip("-")
    path = os.path.realpath(path if os.path.isabs(path) else shutil.which("sh") or "/bin/sh")
    if path == "/bin/sh" and os.path.islink(MAC_SH):
        path = os.path.realpath(MAC_SH)
    return os.path.basename(path)


def line_editor(words):
    """Whether a shell at its prompt reads a typed line with its own line editor. A sh that is dash has none."""
    return real_shell(words) in LINE_EDITORS


def one_line(command, words):
    """The resume line with each line break typed as '$'\\n'', for a shell that reads $'...', so the shell gets a
    single line. Typed right after the Ctrl-C, a line with a raw line break lost part of its text in bash in 10 to 30
    percent of tries, and bash stayed at its "> " prompt. shlex.quote puts every line break of a resume line inside
    single quotes, which this needs."""
    return command.replace("\n", "'$'\\n''") if words and real_shell(words) in ANSI_QUOTES else command


def started_from_shell(pid):
    """Whether a shell started the chat and a shell is left in its tab once the chat exits.

    A shell that runs one command is gone by then, unless that command ends by starting a shell. tmux starts a
    new window's command through such a shell, and some shells, such as dash, stay as the chat's parent until it
    exits. A wrapper script still counts as a shell that stays.
    """
    info = sessions.process_info(pid)
    above = sessions.process_info(info["ppid"]) if info else None
    if not above or not is_shell(above):
        return False
    while above and above["tty"] == info["tty"]:
        if is_shell(above) and not runs_one_command(above):
            return True
        above = sessions.process_info(above["ppid"])
    return False


def kinds_for(choice):
    return {"tmux": ("tmux",), "iterm": ("iterm",), "plain": ()}.get(choice, ("tmux", "iterm"))


def names(text):
    return [name.strip() for name in (text or "").split(",") if name.strip()]


def selected(name, wanted):
    return any(sessions.same_name(name, other) for other in wanted)


in_terminal = sessions.in_terminal
one_row_per_chat = sessions.one_row_per_chat


def fresh_listing():
    """The chat listing, asked again for up to LISTING_WAIT seconds while it fails. None when it kept failing."""
    end = time.time() + LISTING_WAIT
    while (rows := sessions.listing(max_age=0)) is None and time.time() < end:
        time.sleep(POLL)
    return rows


def may_skip_question(values, run_kind):
    """Whether restart.idle_without_answer lets this kind of run stop an idle chat without a question. A value
    that does not run counts as never."""
    value = values.get(f"{PART}.idle_without_answer")
    return value == "always" or (value == "restart" and run_kind == "restart")


def load_relay_store():
    """The permission relay's record store, by its path beside this part, loaded once."""
    global RELAY
    if RELAY is None:
        path = os.path.join(os.path.dirname(HERE), "permission_relay", "relay_store.py")
        spec = importlib.util.spec_from_file_location("hub_part_permission_relay_store", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        RELAY = module
    return RELAY


def relay_waits(session):
    """Why the chat waits for the user in the permission relay, or None: a permission prompt, or a tool call that
    auto mode refused and its thread did not go on from. A call with no verdict does not wait."""
    store = load_relay_store()
    if not os.path.isdir(store.waiting_folder()):
        return None
    with store.store():
        records = store.all_records(store.key(), check_chats=True)
    for record in records:
        if record.get("session") != session:
            continue
        if record.get("kind") == store.PROMPT:
            return "a permission prompt in it waits for the user"
        if "refusals" not in record or store.open_refusal(record):
            return REFUSED_CALL
    return None


def open_task_sessions():
    """The sessions with an open task, none while the task list is off. A task file that can not be read raises
    OSError or ValueError, as it may hide an open task."""
    return idle_chats.busy_sessions(listed_tasks())


def running_jobs(session):
    """The ids of the shells, monitors and agents the chat runs now, from the task list. None while it is off, so
    a ready given then names no jobs and is not read as one given while the chat ran none."""
    if not task_list_runs():
        return None
    return sorted(task["id"] for task in listed_tasks()
                  if task.get("kind") in JOB_KINDS and task.get("state") == "running" and isinstance(task.get("id"), str)
                  and isinstance(task.get("owner"), dict) and task["owner"].get("session") == session)


def task_list_runs():
    return bool((resolve.current()["tools"]["claude_code"]["flags"].get("task_list") or {}).get("runs"))


def listed_tasks():
    """Every task on the task list, none while it is off. A task file that can not be read raises OSError or
    ValueError."""
    if not task_list_runs():
        return []
    folder = tasks.Store(files.state_path("task_list")).tasks_dir
    try:
        names = sorted(os.listdir(folder))
    except FileNotFoundError:
        return []
    found = []
    for name in (name for name in names if name.endswith(".json")):
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                task = json.load(handle)
        except FileNotFoundError:
            continue  # the task went from the list after the folder was read
        if not isinstance(task, dict):
            raise ValueError(f"the task file {name} holds no task")
        found.append(task)
    return found


def has_timer(session):
    """Whether a prompt on the chat's own schedule has not come yet. A schedule file that is there but can not be
    read raises OSError or ValueError, as it may hide a timer."""
    path = scheduled_prompts.path_for(session)
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            noted = json.load(handle)
        if not isinstance(noted, dict) or not all(isinstance(entry, dict) and scheduled_prompts.FIELDS <= set(entry)
                                                  for entry in noted.values()):
            raise ValueError("the schedule file holds an entry hub can not read")
    return any(entry["left"] is None and not entry.get("came") for entry in scheduled_prompts.noted_for(session))


def timer_words(once, schedule, prompt=None):
    kind = "a one-time timer" if once else "a repeating timer"
    words = f"{kind} on the schedule `{schedule}`" if schedule else f"{kind} whose schedule hub did not keep"
    return words + (f' with the prompt "{prompt}"' if prompt is not None else "")


SAVED_CALL = re.compile(
    rb'"name":\s*"(?:CronCreate|mcp__[^"]*__(?:(?:un)?watch|publish_version|publish_files|edit_version))"')
WATCH_CALL = re.compile(r"(mcp__.+__)(un)?watch")
PUBLISH_CALL = re.compile(r"(mcp__.+__)(?:publish_version|publish_files|edit_version)")
SLUG = re.compile(r"slug\W{1,8}([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.IGNORECASE)


def own_calls(log_path):
    """The tool calls the chat made itself, from its log, oldest first, as (name, input). Only CronCreate and an
    MCP server's watch and unwatch count, and a publish or edit of an artifact, which watches it too, so it counts
    as a watch call of its server with the artifact's slug. None when hub knows no log for the chat. An OSError
    goes to the caller."""
    if not isinstance(log_path, str) or not log_path:
        return None
    with open(log_path, "rb") as handle:
        lines = [read_line(line) for line in handle
                 if SAVED_CALL.search(line) or (b'"tool_result"' in line and b"slug" in line)]
    parts = [part for line in lines if isinstance(line, dict)
             for part in ((line.get("message") or {}).get("content") or []) if isinstance(part, dict)]
    # a publish of a new artifact gets its slug only in the answer
    answered = {part.get("tool_use_id"): found[1] for part in parts if part.get("type") == "tool_result"
                and (found := SLUG.search(result_text(part.get("content"))))}
    calls = [watch_of(part["name"], part["input"], answered.get(part.get("id"))) for part in parts
             if part.get("type") == "tool_use" and isinstance(part.get("input"), dict)]
    return [call for call in calls if call]


def result_text(content):
    """The text of a tool's answer in a log, which is one string or a list of parts."""
    if isinstance(content, str):
        return content
    return "\n".join(part["text"] for part in content if isinstance(part, dict) and isinstance(part.get("text"), str)) \
        if isinstance(content, list) else ""


def watch_of(name, tool_input, answered_slug):
    """(name, input) of a call, where a publish or edit of an artifact reads as its server's watch of the slug. A
    publish whose slug neither its input nor its answer holds is None."""
    found = PUBLISH_CALL.fullmatch(name)
    if not found:
        return name, tool_input
    slug = tool_input.get("slug") if isinstance(tool_input.get("slug"), str) and tool_input["slug"] else answered_slug
    return (found[1] + "watch", {"slug": slug}) if slug else None


def read_line(line):
    """One line of a log, or None for a line that is no JSON, such as the last one while Claude Code writes it."""
    try:
        return json.loads(line)
    except ValueError:
        return None


def timer_prompts(calls):
    """The prompts the chat's CronCreate calls set, oldest first."""
    return [tool_input["prompt"] for name, tool_input in calls
            if name == "CronCreate" and isinstance(tool_input.get("prompt"), str)]


def live_watches(calls):
    """(tool name, input) of each watch call that no later unwatch call of the same server with the same input
    undid, in the order the chat set them."""
    def step(watches, call):
        found = WATCH_CALL.fullmatch(call[0])
        if not found:
            return watches
        key = (found[1], json.dumps(call[1], sort_keys=True))
        rest = {each: value for each, value in watches.items() if each != key}
        return rest if found[2] else {**rest, key: call}
    return list(functools.reduce(step, calls, {}).values())


def watches_line(calls):
    """The sentence of the resume prompt that names the chat's watches, or "" when it has none."""
    watches = [f"`{name}` with the input `{json.dumps(tool_input, ensure_ascii=False)}`"
               for name, tool_input in live_watches(calls)]
    return text("resume_watches.md", watches=listed(watches)) if watches else ""


def calls_of(session, log_path):
    """own_calls, or [] when they can not be read, which the run's log names. A resume then names each timer without
    its prompt, and no watch. The path comes from the plan, since a chat's record goes when it exits."""
    try:
        return own_calls(log_path) or []
    except OSError as error:
        log(f"the log of {session} could not be read for its timers and watches: {error}")
        return []


def timers_line(session, log_path=None):
    """The sentences of the resume prompt that name the chat's timers, each with its whole prompt when its log holds
    the call that set it, and its watches, since a restart does not bring them back. It starts with a space, and is
    "" when the chat has none. It never raises, so a resume never fails on it."""
    try:
        calls = calls_of(session, log_path)
        prompts = scheduled_prompts.prompts_of(session, timer_prompts(calls))
        words = [timer_words(once, schedule, prompts.get(key))
                 for key, once, schedule in scheduled_prompts.live_timers(session)]
        sentences = ([text("resume_timers.md", timers=listed(words))] if words else []) + \
            [line for line in [watches_line(calls)] if line]
        return " " + " ".join(sentences) if sentences else ""
    except Exception as error:  # noqa: BLE001 - the chat still comes back, only without the timers sentence
        log(f"the timers of {session} could not be read: {error}")
        return ""


ONCE_IN = re.compile(r"runs once in (\d+)([smhd])")
UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
TIME_NOT_READ = "time not read"


def due_time(once, schedule, when, after):
    """When a one-time timer comes due, in epoch seconds: the first slot of its schedule after `after`, else `after`
    plus the dialog's "runs once in" time, which the dialog rounds down. None for a repeating timer or one with
    neither, and TIME_NOT_READ when the one it has can not be read."""
    if not once:
        return None
    if schedule:
        try:
            return cron_schedule.next_slots(cron_schedule.parse_cron(schedule), after, 1)[0]
        except ValueError:
            return TIME_NOT_READ
    if when is None:
        return None
    found = ONCE_IN.fullmatch(when.strip())
    return after + int(found[1]) * UNIT_SECONDS[found[2]] if found else TIME_NOT_READ


def caller_timer_words(note_id, once, schedule, shown, due, prompt=None):
    """One timer as the calling chat's resume names it, such as: a one-time timer on the schedule `10 20 25 12 *`,
    id 5eed0001, whose words start "frost check". With the whole prompt from the chat's log, that prompt takes the
    place of the words the dialog showed. Else the id lets the chat find the whole prompt it set."""
    words = f"{timer_words(once, schedule, prompt)}, id {note_id}"
    words += f', whose words start "{shown["words"]}"' if shown and prompt is None else ""
    return words + (f", {TIME_NOT_READ}" if due == TIME_NOT_READ else "")


def resume_timers(session, stopped, dialog_time, now, log_path=None):
    """The calling chat's resume sentences about its timers. Each live timer of its note is named, with its note id,
    and with the words the exit dialog showed when a row matched it. A one-time timer that came due while the chat was
    down gets a resume_timer_passed.md sentence of its own, and the rest go in resume_timers.md, followed by the rows
    the dialog showed that are no timer of the note. When the dialog could not be read, a last sentence says so and
    asks the chat to check its timers. Its watches come last. A timer whose call is in the chat's log is named with
    its whole prompt. It starts with a space, is "" when there is nothing to name, and never raises, so a resume never
    fails on it."""
    try:
        rows = stopped if isinstance(stopped, list) else []  # a dialog that could not be read matched no timer
        shown = {row["id"]: row for row in rows if "id" in row}
        calls = calls_of(session, log_path)
        prompts = scheduled_prompts.prompts_of(session, timer_prompts(calls))
        named = [(caller_timer_words(note_id, once, schedule, shown.get(note_id), due, prompts.get(note_id)), due)
                 for note_id, once, schedule in scheduled_prompts.live_timers(session)
                 for due in [due_time(once, schedule, (shown.get(note_id) or {}).get("when"), dialog_time)]]
        came_due = lambda due: isinstance(due, (int, float)) and due <= now  # noqa: E731
        passed = [words for words, due in named if came_due(due)]
        waiting = [words for words, due in named if not came_due(due)]
        unknown = [(row["kind"], row["when"], row["words"]) for row in rows if "kind" in row]
        listing = waiting + ([named_rows(unknown)] if unknown else [])
        sentences = ([text("resume_timers.md", timers=listed(listing))] if listing else []) + \
            [text("resume_timer_passed.md", words=words) for words in passed] + \
            ([text("resume_timers_unread.md")] if stopped == EXIT_UNREAD else []) + \
            [line for line in [watches_line(calls)] if line]
        return " " + " ".join(sentences) if sentences else ""
    except Exception as error:  # noqa: BLE001 - the chat still comes back, only without the timers sentences
        log(f"the timers of {session} could not be named: {error}")
        return ""


def used_outside_tool(log_path):
    """Whether the chat's log, or a log of one of its agents, holds a call of a tool from outside Claude Code (MCP).
    Only a tool call's name counts, not a list of tools the chat was shown. A log that is not there holds none.
    Each log is read from where the last look stopped, so a wait that asks again reads only what is new. An OSError
    other than a missing file goes to the caller."""
    agents = glob.glob(os.path.join(glob.escape(log_path.removesuffix(".jsonl")), "subagents", "*.jsonl"))
    for path in (log_path, *sorted(agents)):
        offset, found = LOGS_READ.get(path, (0, False))
        if not found:
            try:
                with open(path, "rb") as handle:
                    if os.fstat(handle.fileno()).st_size < offset:
                        offset = 0  # the log was written anew
                    handle.seek(offset)
                    while not found and (chunk := handle.read(1 << 20)):
                        found = bool(OUTSIDE_TOOL.search(chunk))
                        # A name cut in two at the end of a chunk is found by the next read, which starts a bit earlier.
                        offset = handle.tell() if found else max(0, handle.tell() - 64)
                        if not found and len(chunk) == 1 << 20:
                            handle.seek(offset)
            except FileNotFoundError:
                continue
            LOGS_READ[path] = (offset, found)
        if found:
            return True
    return False


def why_ask(entry, since=None, look=True):
    """The first reason why a chat that gave no answer must still be asked, or None when it is idle with nothing to
    lose. since is when the plan was made, and a prompt after it counts. With look, its screen is read too."""
    session = entry["session"]
    if entry["kind"] == "background":
        return "it is a background chat, whose screen hub can not read"
    data = sessions.record(session)
    if not data or data.get("pid") != entry["pid"]:
        return "hub has no record of it"
    if data.get("coordinator") and not entry.get("caller"):
        return COORDINATOR
    if not entry.get("location"):
        return "hub can not find its tab"
    if not data.get("marks_refusals"):
        return "it runs an older hub, which does not mark a refused ready"
    if isinstance(data.get("ready_refused"), dict) and data["ready_refused"]:
        return "a ready of it was refused"
    held_at, held_until = (restart_answers.number(data.get(field)) for field in ("held_at", "held_until"))
    if held_until is not None:  # a hold with --until counts until its time, not for 12 hours
        if time.time() < held_until:
            return f"it answered hold until {time.strftime('%H:%M', time.localtime(held_until))}"
    elif held_at is not None and time.time() - held_at < HOLD_COUNTS:
        return "it answered hold in the last 12 hours"
    if since is not None:
        if (restart_answers.number(data.get("user_prompted")) or 0) > since:
            return "the user typed in it after the plan"
        if (restart_answers.number(data.get("prompted")) or 0) > since:
            return "a message came to it after the plan"
    if entry.get("status") != "idle":
        return f"the chat listing shows it {entry.get('status') or 'with no state'}"
    # The relay lets a refusal go an hour after the chat stopped, but this mark stays until a prompt comes.
    refused_call = restart_answers.number(data.get("refused_call_at"))
    if refused_call is not None and refused_call >= (restart_answers.number(data.get("prompted")) or 0):
        return REFUSED_CALL
    try:
        waiting = relay_waits(session)
    except Exception:  # noqa: BLE001 - a relay that can not be read may hide a wait
        waiting = "the permission relay could not be read"
    if waiting:
        return waiting
    try:
        busy = session in open_task_sessions()
    except Exception:  # noqa: BLE001 - a task list that can not be read may hide an open task
        return "the task list could not be read"
    if busy:
        return "it has an open task"
    try:
        timer = has_timer(session)
    except Exception:  # noqa: BLE001 - a schedule file that can not be read may hide a timer
        return "its schedule could not be read"
    if timer:
        return "a prompt on its schedule has not come yet"
    if look:
        screen = terminal.screen(entry["location"])
        if not (screen or "").strip():
            return "its screen could not be read"
        state = screen_state(screen)
        if state == "typed-text" and JOBS.search("\n".join(tail(screen, 3))):
            state = "jobs"  # text in the box must not hide a running shell
        # Text in the box may be a grey suggestion that nobody typed, and one look can not tell the two apart, so it
        # is no reason to ask. The run checks before the stop. Text that changes holds the chat at once. Text that
        # stays gets /exit typed after it, which replaces only a suggestion (Run.type_exit).
        if state not in ("idle", "typed-text"):
            return SCREEN_REASONS.get(state, f"its screen shows {state}")
    log_path = data.get("transcript_path")
    if not isinstance(log_path, str) or not log_path:
        return "hub does not know where its log is"
    if not os.path.lexists(log_path):  # plan leaves such a chat; this catches a file that went after the plan
        return NOT_SAVED
    try:
        outside = used_outside_tool(log_path)
    except OSError:
        return "its log could not be read"
    if outside:
        return "it used an outside tool (MCP), whose state a restart could lose"
    return None


def not_saved(data):
    """Whether the chat's record names a saved file that is not there. --resume brings a chat back from that file.
    A new chat has none until its first prompt, and a chat just after /clear has none either. Such a chat is held
    too, although stopping it would lose nothing."""
    path = (data or {}).get("transcript_path")
    return isinstance(path, str) and bool(path) and not os.path.lexists(path)


def plan(options, values, rows):
    """Every chat of the listing's rows with what a restart does to it and why."""
    planned_at = time.time()
    rows = one_row_per_chat(rows)
    only, skip = names(options.only), names(options.skip)
    caller = options.caller or own_session()
    shutdown, auto = getattr(options, "shutdown", False), getattr(options, "auto", False)
    due = getattr(options, "due", False)
    run_kind = "shutdown" if shutdown else "restart"
    given = answers(run_kind)
    kinds = kinds_for(values.get(f"{PART}.terminal"))
    server = os.environ.get("HUB_TMUX_SERVER") or None
    ask_first = values.get(f"{PART}.ask_first") == "on"
    without_question = may_skip_question(values, run_kind)
    switch = switch_of(options)
    plan_rows = []
    for row in rows:
        session = row["sessionId"]
        kind = "background" if row.get("kind") == "background" else "interactive"
        data = sessions.record(session)
        if data and data.get("pid") != row.get("pid"):
            data = None  # a record of an earlier process of this session
        entry = {"name": row.get("name") or (data or {}).get("title") or session[:8], "session": session,
                 "pid": row.get("pid"), "kind": kind, "status": row.get("status"), "caller": session == caller,
                 # The folder the chat started in, not the one its shell last moved to. Then its record's and
                 # its listing row's folder. Never one inside the projects folder.
                 "cwd": closed_chats.resume_folder(session, (data or {}).get("cwd"), row.get("cwd")),
                 "log": (data or {}).get("transcript_path"), "flags": [],
                 "terminal": "background", "location": None, "background_id": row.get("id") or session[:8]}
        terminal_answered = True  # whether every terminal answered the look for the chat's tab or pane
        if kind == "interactive":
            # An older hub kept the words of ps in the record, so the process itself is asked first.
            process = sessions.process_info(entry["pid"]) if data else None
            entry["flags"], entry["flags_dropped"] = split_flags((process or data or {}).get("args"))
            entry["tty"] = (data or {}).get("tty", "")
            entry["coordinator"] = bool((data or {}).get("coordinator"))
            entry["location"], terminal_answered = terminal.find(data, server, kinds) if data else (None, True)
            entry["terminal"] = entry["location"]["kind"] if entry["location"] else "plain"
            entry["shell"] = started_from_shell(entry["pid"])
            if auto:
                entry["flags"] = auto_flags(entry["flags"])
        elif not shutdown:
            saved, unknown = saved_flags(entry["background_id"])
            entry["flags"] = background_flags(saved, auto, switch)
            entry["flags_dropped"] = unknown if entry["flags"] else []  # a chat resumed without flags loses none
        answered = given.get(session)
        if restart_answers.beaten(data, run_kind, answered):
            answered = None  # a refusal of a later ready of this kind took it back
        # A check's run (--due) that selects its caller treats it like any chat. A refusal holds it, and only a
        # ready of its own lets the run stop it.
        exempt = entry["caller"] and not due
        refused = not exempt and restart_answers.refused_at(data, run_kind, answered) is not None
        entry["jobs_may_stop"] = bool(answered and answered.get("jobs_may_stop"))
        entry["answered_at"] = answered.get("time") if answered else None
        entry["answered_jobs"] = answered.get("jobs") if answered else None
        entry["footer_jobs"] = restart_answers.number(answered.get("footer_jobs")) if answered else None
        entry["planned_at"] = planned_at
        asking = ask_first and not entry["caller"] and not answered
        # Why the chat is asked: "" when it is not looked for, as idle_without_answer does not let the chat go without
        # a question, and None when the chat is idle with nothing to lose. It is looked for only when the rows above
        # keep the chat, so a chat that is not selected never gets its screen read.
        reason = ""
        if entry["caller"] and (options.leave_caller or (only and not selected(entry["name"], only))):
            entry["action"], entry["why"] = "leave", CALLER_NOT_SELECTED
        elif entry["caller"] and switch and not only:
            entry["action"], entry["why"] = "leave", CALLER_OUT_OF_SWITCH
        elif selected(entry["name"], skip) or (only and not selected(entry["name"], only)):
            entry["action"], entry["why"] = "leave", NOT_SELECTED
        elif restart_answers.waits_to_stop(session):  # the plan runs before this run leaves its own mark
            entry["action"], entry["why"] = "leave", OTHER_RUN_WAITS
        elif kind == "background" and not entry["pid"]:
            entry["action"], entry["why"] = "leave", "it has already ended"
        elif not_saved(data):  # restart or shutdown, asked or not, calling chat included
            entry["action"], entry["why"] = "leave", NOT_SAVED
        elif data and not asking and not (isinstance(data.get("transcript_path"), str) and data["transcript_path"]):
            entry["action"], entry["why"] = "leave", NO_SAVED_PATH
        elif answered and answered["answer"] == "hold":
            entry["action"], entry["why"] = "leave", answered_hold(answered)
        elif refused:
            entry["action"], entry["why"] = "leave", REFUSED
        elif shutdown and not entry["caller"] and restart_answers.close_refused_at(data) is not None:
            entry["action"], entry["why"] = "leave", CLOSE_REFUSED
        elif not exempt and not answered and restart_answers.asked_again(data, run_kind, answered):
            # The user typed in it after the refusal. It is asked again, and only its own ready may stop it.
            entry["action"], entry["why"] = "leave", ASKED_AGAIN
        elif entry["caller"] and due and not answered:
            entry["action"], entry["why"] = "leave", NOT_ANSWERED
        elif asking and (reason := why_ask(entry) if without_question else "") is not None \
                and (given or options.verb in ("run", "shutdown")):
            # A plan before any answer shows who will be asked; a run never stops a chat that did not answer, unless
            # it is idle with nothing to lose.
            entry["action"], entry["why"] = "leave", NOT_ANSWERED + (f", and it is asked because {reason}" if reason
                                                                     else "")
            if reason:
                entry["ask_reason"] = reason  # chats dispose names it to the coordinator
        elif kind == "interactive" and data is None:
            entry["action"], entry["why"] = "leave", NO_RECORD
        elif kind == "interactive" and entry["location"] is None:
            entry["action"], entry["why"] = "leave", NOT_TYPABLE if terminal_answered else LOOK_NOT_ANSWERED
        elif not shutdown and not os.path.isdir(entry["cwd"]):
            entry["action"], entry["why"] = "leave", ByHand(FOLDER_GONE.format(entry["cwd"]))
        elif not shutdown and (problem := flags_problem(entry["flags"] if kind == "interactive" else [],
                                                        entry.get("flags_dropped", []))):
            entry["action"], entry["why"] = "leave", ByHand(problem)
        else:
            entry["action"] = "stop" if shutdown else "restart"
            if asking and reason is None:
                entry["unasked"], entry["why"] = True, UNASKED
            else:
                entry["why"] = (ASKED + (f", because {reason}" if reason else "")) if asking else ""
        if entry["caller"] and entry["action"] == "restart":
            entry["gap_steps"] = armed_for(entry["name"], entry["session"])
            entry["gap_on"] = gap_on(values, options)
        if kind == "background" and entry["action"] != "restart":
            entry["flags"] = []
        elif kind == "interactive" and switch and entry["action"] == "restart":  # a chat that is left keeps its flags
            entry["flags"] = set_flags(entry["flags"], switch)
        plan_rows.append(entry)
    plan_rows.sort(key=lambda entry: (entry["caller"], entry["name"].lower()))
    return plan_rows


def print_plan(rows, options):
    if getattr(options, "shutdown", False):
        log("shutdown plan: the chats are stopped and none is resumed, with no upgrade")
    else:
        log(f"plan, {'with' if options.upgrade else 'no'} Claude Code upgrade"
            f"{': some chats stay up; pass --upgrade to force' if getattr(options, 'upgrade_skipped', False) else ''}"
            f"{', every chat back in auto mode' if getattr(options, 'auto', False) else ''}")
        if switch_of(options):
            log("  " + switch_line(switch_of(options)).replace("Switch", "switch", 1))
    for row in rows:
        flags = f", flags {shown_flags(row['flags'])}" if row["flags"] else ""
        if row.get("flags_dropped"):
            flags += f", does not come back with {', '.join(row['flags_dropped'])}, which hub does not know"
        if row["kind"] == "background" and row["flags"]:
            flags += ", comes back as a copy with a new session id"
        last = ", the calling chat (last)" if row["caller"] else ""
        why = f" ({row['why']})" if row.get("why") else ""
        log(f"  {row['name']}: {row['action']}, {row['terminal']}, now {row['status']}{last}{flags}{why}")
        if row.get("gap_steps"):
            log("  " + gap_plan_line(row))


# the run

resume_command = sessions.resume_command


def text(file_name, **values):
    with open(os.path.join(HERE, "text", file_name), encoding="utf-8") as handle:
        return " ".join(handle.read().split()).format(**values)


def popup_lines(screen):
    """The lines of a saved screen that look like a pop-up or a side note, stripped."""
    return [line.strip() for line in (screen or "").splitlines() if POPUP.search(line)]


def popups_text(popups):
    """popups.txt: a "## <name>" heading and its lines for each chat, in the order they were saved."""
    return "".join(f"## {name}\n" + "\n".join(lines) + "\n" for name, lines in popups.items())


def progress_record(status, note, done, total, now):
    """The progress record a status band reads: running, done or failed, with the chats done of the total."""
    return {"title": PROGRESS_TITLE, "status": status, "note": note,
            "phases": [{"label": "chats", "done": done, "total": total}],
            "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))}


def is_progress_record(text):
    """Whether a file's text is a restart progress record, so a run may write over it."""
    try:
        data = json.loads(text)
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("title") == PROGRESS_TITLE


def progress_path(value):
    """The progress file for an option value: an absolute path, ~ allowed, else None."""
    path = os.path.expanduser((value or "").strip())
    return path if os.path.isabs(path) else None


def command_words(command):
    """The command split as a shell would, with a leading ~ expanded, or None when its quotes do not close."""
    try:
        return [os.path.expanduser(word) if word.startswith("~") else word for word in shlex.split(command)]
    except ValueError:
        return None


def leftover_lines(command, allowed, ran):
    """The report lines for the leftovers command. ran is its (exit code, output), or None when it did not run."""
    if not allowed:
        return [text("leftovers_skipped.md", command=command)]
    code, output = ran
    if code != 0:
        return [text("leftovers_failed.md", code=code, command=command)]
    listed = [line.rstrip() for line in output.splitlines() if line.strip()]
    return [text("leftovers_heading.md"), *listed] if listed else []


def armed_for(name, session=None):
    """The gap steps armed for a chat, oldest arm first, as gap_steps.py list gives them.

    [] when none can be read, for any reason, so no step runs and the plan still works.
    """
    try:
        return [GAP.listed(record, step, name, session) for record, step in GAP.armed(name, on_skip=log, session=session)]
    except Exception as error:  # noqa: BLE001  a step that can not be read never runs
        log(f"gap steps for {name} could not be read ({error})")
        return []


def gap_on(values, options):
    """Whether gap steps run: the restart.gap_steps switch is on and the run did not say --no-gap-steps."""
    return values.get(f"{PART}.gap_steps") == "on" and not getattr(options, "no_gap_steps", False)


def gap_wait(budget):
    """How long a gap waits for its steps: their time limits plus SLACK, never more than CAP."""
    return min(budget + GAP.SLACK, GAP.CAP)


def gap_budget(steps):
    """The sum of the steps' time limits. A refused step, or a limit that is not a positive whole number, adds 0."""
    return sum(step["limit_seconds"] for step in steps
               if GAP.limit_ok(step.get("limit_seconds")) and not step.get("refused"))


def gap_plan_line(row):
    """The plan's line for the calling chat's armed gap steps: when they run and which would be refused, or that
    they are skipped."""
    steps = row["gap_steps"]
    if not row["gap_on"]:
        return text("gap_skipped.md", ids=", ".join(step["id"] for step in steps), name=row["name"])
    ids = ", ".join(step["id"] + ("" if step["once"] else " (runs at every restart)")
                    for step in steps if not step["refused"])
    planned = [text("gap_plan.md", name=row["name"], ids=ids, seconds=int(gap_wait(gap_budget(steps))))] if ids else []
    return " ".join([*planned, *(text("gap_refused.md", id=step["id"], why=step["refused"])
                                 for step in steps if step["refused"])])


def gap_result_line(step_id, result):
    """One step's report line from its record in gap-result.json. A record of None means the gap ended first."""
    if result is None:
        return text("gap_failed.md", id=step_id, why="cut off, the gap ended before it finished")
    if result.get("status") == "ok":
        return text("gap_ok.md", id=step_id)
    reason = result.get("reason") or "no reason given"
    return text("gap_failed.md", id=step_id, why=f"refused because {reason}" if result.get("status") == "refused"
                else reason)


def gap_result_lines(armed_ids, result):
    """A line per armed step, in arm order, from gap-result.json as read (None when missing), then any step it adds."""
    steps = result.get("steps") if isinstance(result, dict) else None
    by_id = {step["id"]: step for step in steps or [] if isinstance(step, dict) and isinstance(step.get("id"), str)}
    ids = [*armed_ids, *(step_id for step_id in by_id if step_id not in armed_ids)]
    return [gap_result_line(step_id, by_id.get(step_id)) for step_id in ids]


def gap_note(note, lines):
    """The resume note with the gap lines after it. The resume text adds the last full stop itself."""
    if not lines:
        return note
    joined = " ".join(lines)
    return note + ". " + (joined[:-1] if joined.endswith(".") else joined)


def left_groups(code, output):
    """The process groups a sweep left alive, from its exit code and output. Anything but a clean exit counts."""
    if code == 0:
        return []
    found = re.search(r"^left: (.+)$", output or "", re.M)
    return [found.group(1).strip() if found else f"unknown, the sweep exited {code}"]


def runs_claude(words):
    """Whether a command line is Claude Code: the program, or the script node or python runs, is named claude."""
    return any(os.path.basename(word) == "claude" for word in words[:2])


def front_of_tab(row):
    """The command lines in front in the chat's tab, the chat left out, or None when they could not be read.

    Only the tab's foreground process group counts. login, and jobs left in
    the background such as MCP servers that outlived the chat, are always
    on the tty and do not mean the user runs something there. A tab that is
    open always has its shell there, so an empty listing means ps failed.
    A shell that only waits for a program it started is left out, since that
    program is the one in front. A program that dash starts for a -c command
    stays in dash's process group, so dash is in front too. The waiting shell
    stays listed when its program is a shell at its prompt.
    """
    listed = terminal.processes_on(row.get("tty"), foreground=True, parents=True)
    waiting = {parent for _pid, parent, words in listed if not at_prompt(words)}
    return [words for pid, _parent, words in listed
            if pid != row["pid"] and not (pid in waiting and shell_name(words) in SHELLS)] if listed else None


def program_in_front(row):
    """The command line of a program in front in the chat's tab other than a shell at its prompt, or None.
    A shell that runs a script, such as one waiting for an answer, counts as a program."""
    return next((words for words in front_of_tab(row) or [] if not at_prompt(words)), None)


def shell_job_in_tab(row):
    """The command line of a job a shell in the chat's tab started and that still runs, or None.

    A job such as `npm run dev &` started before the chat sits in the
    background, so program_in_front does not see it, and closing the tab
    would end it. The chat itself, and shells started from a shell, do not count.
    """
    listed = terminal.processes_on(row.get("tty"), parents=True)
    shells = {pid for pid, _parent, words in listed if os.path.basename(words[0]).lstrip("-") in SHELLS}
    return next((words for pid, parent, words in listed
                 if parent in shells and pid != row["pid"]
                 and os.path.basename(words[0]).lstrip("-") not in SHELLS), None)


def lasting_shell_job(row):
    """The command line of a job that shell_job_in_tab still finds after a short wait, or None.

    A shell's prompt runs short commands of its own, such as hostname or git. So a job that is seen is looked
    for again, and None comes only once no job was seen for a whole second, or half of a shorter CLOSE_WAIT.
    A job that starts one short command after another is never gone that long. The first look counts too,
    since it can fall between two commands of such a job.
    """
    job, start = shell_job_in_tab(row), time.time()
    quiet, end = (None if job else start), start + CLOSE_WAIT
    while True:
        time.sleep(min(0.2, POLL))
        seen, now = shell_job_in_tab(row), time.time()
        if seen:
            job, quiet = seen, None
        else:
            quiet = quiet or now
            if now - quiet >= min(1, CLOSE_WAIT / 2):
                return None
        if now >= end:
            return job


def other_chat_in_tab(row):
    """Another live chat on the same tty, or None: one hub recorded, or any Claude program ps shows there."""
    for data in sessions.records():
        if data.get("pid") != row["pid"] and terminal.same_tty(data.get("tty"), row.get("tty")) and \
                sessions.is_alive(data):
            return data
    for pid, words in terminal.processes_on(row.get("tty")):
        if pid != row["pid"] and runs_claude(words):
            return {"pid": pid, "title": f"pid {pid}", "session": ""}
    return None


def background_why(now, jobs_may_stop):
    """None when the listing row shows a background chat safe to stop, else the reason.

    A background row has a status (busy, waiting or idle) while its process
    lives, and a state: working, blocked, done, failed or stopped. working
    means it drives work of its own, such as a loop or a wait on CI, so it
    stops only when it said that work may stop. A row that lacks either
    field can not show the work is safe, so the chat is held. An idle chat
    that is blocked has a question in its reply or a wait that no open prompt
    shows, so it is safe too. A live prompt shows in the status, as waiting.
    """
    status, state = now.get("status"), now.get("state")
    if status is None:
        return "the chat listing gives no status for it, so its work could not be checked"
    if status != "idle":
        return f"the chat listing shows it {status}"
    if state in ("done", "failed", "stopped", "blocked"):
        return None
    if state == "working":
        return None if jobs_may_stop else "it is still working, and it did not say its work may stop"
    if state is None:
        return "the chat listing gives no state for it, so its work could not be checked"
    return f"the chat listing shows the state {state}, which a restart does not know"


def claude_words(words):
    """The words after the program in a command line that runs_claude accepts, such as ["agents"]."""
    return words[1:] if os.path.basename(words[0]) == "claude" else words[2:]


def agents_windows():
    """The pids of the `claude agents` and `claude attach` windows on the machine, or None when the process listing
    failed. Each is found by its first word that belongs to no flag. `claude agents --json` is a listing, not a
    window."""
    processes = terminal.machine_processes()
    return None if processes is None else \
        [pid for pid, words in processes if runs_claude(words)
         and command_word(claude_words(words)) in ("agents", "attach") and "--json" not in words]


def windows_on_background_chats():
    """(target, pid) of each open window: the chat it was started for with `claude attach <id|name>`, or "" for a
    window that can show any chat, and its process.

    Claude Code 2.1.355 keeps a file in daemon/attach-journal, in its config folder, while a window shows a
    background chat. It names the window's process and when the chat was opened, but not the chat. The folder is
    not documented, so when it is missing or its files look different, no window is found there. A window that was
    killed leaves its file behind, and another program may get its pid, so a program that is not Claude Code, or
    that started over a minute after the chat was opened, does not count. The minute allows for a corrected clock.
    The list of `claude agents` and its peek keep no such file, so the agents and attach windows the process
    listing shows count too, each pid once, as windows that can show any chat. None when that listing failed.
    """
    folder = os.path.join(links.claude_dir(), "daemon", "attach-journal")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        names = []
    found = []
    for name in names:
        try:
            opened = files.read_json(os.path.join(folder, name))
            process, opened_at = sessions.process_info(opened["pid"]), opened["startedAtEpochMs"] / 1000
        except (OSError, ValueError, TypeError, KeyError):
            continue
        words = process["args"] if process else []
        started = sessions.start_epoch(process["start"]) if process else None
        if runs_claude(words) and started is not None and started <= opened_at + 60:
            words = claude_words(words)
            attached = opened.get("surface") == "bg_cli" and words[:1] == ["attach"]
            target = " ".join(word for word in words[1:] if not word.startswith("-")) if attached else ""
            found.append((target, opened["pid"]))
    listed, known = agents_windows(), {pid for _target, pid in found}
    return None if listed is None else found + [("", pid) for pid in dict.fromkeys(listed) if pid not in known]


def window_screen(pid, kinds, server):
    """The text the window of process pid shows, or None when its terminal is not one of kinds or can not be read."""
    tty = (sessions.process_info(pid) or {}).get("tty")
    location = terminal.locate({"tty": tty}, server, kinds) if tty else None
    return terminal.screen(location) if location else None


def shown_session(name, rows):
    """The session of the one listed chat named name (case ignored) or whose id or session starts with it, or None
    when no chat or more than one fits."""
    def is_it(chat):
        ids = (str(chat.get("id") or ""), str(chat.get("sessionId") or ""))
        return str(chat.get("name") or "").casefold() == name.casefold() or \
            any(known.startswith(name) for known in ids if known)

    found = {chat.get("sessionId") for chat in rows if isinstance(chat, dict) and is_it(chat)}
    return next(iter(found)) if len(found) == 1 else None


def peek_view(lines, rows):
    """("peek", session, text, True) for a peek drawn over the list, or None when its chat can not be named.

    The peek shows no name, so the one line above it that starts with the prompt mark, the list's selected line,
    names it. That line can be a group header such as `❯ Completed`, which names no chat. The grey placeholder
    `reply` in an empty reply input is not text. The screen shows no colour, so the footer tells it from the typed
    word, since only an empty peek offers space to close.
    """
    top = max((index for index, line in enumerate(lines[:-2]) if line.startswith(PEEK_TOP)), default=None)
    if top is None:
        return None
    selected = [line for line in lines[:top] if line.startswith(PROMPT + " ")]
    found = PEEK_SELECTED.match(selected[0]) if len(selected) == 1 else None
    reply = next((index for index in range(top + 1, len(lines) - 2) if lines[index].startswith(PEEK_REPLY)), None)
    if found is None or reply is None:
        return None
    parts = [lines[reply][len(PEEK_REPLY):], *lines[reply + 1:len(lines) - 2]]
    text = " ".join(part for part in (part.strip().strip("│").strip() for part in parts) if part)
    empty = text == PEEK_PLACEHOLDER and PEEK_EMPTY in lines[-1]
    return "peek", shown_session(found.group(1), rows), "" if empty else text, True


def chat_view(lines, rows):
    """("chat", session, text, named) for a chat with its input box, or None when a dialog is open or no box is
    drawn. The chat's name sits at the right end of the rule above the box."""
    start = box_start(lines)
    if start is None or any(DIALOG.search(line) or EXIT_DIALOG in line for line in lines[start:]):
        return None
    found = WINDOW_NAME.match(lines[start].strip())
    return "chat", shown_session(found.group(1), rows) if found else None, box_text(lines, start), found is not None


def window_view(screen, rows):
    """(view, session, text, named) for the screen of a window on background chats, or None when hub can not tell
    what it shows.

    view is "list", "peek" or "chat". session is the chat the screen names, or None. text is what is typed in the
    peek's reply input or the chat's box. named says whether the screen shows a name at all. Each view is told
    apart only by a mark in a fixed spot. The peek comes first, since it is drawn over the list, and its mark is
    its bottom frame just above the footer. Then the list, by its footer hint, and then a chat, by a drawn input
    box with no dialog under it.
    """
    lines = tail(screen, 200)
    if len(lines) < 2:
        return None
    if lines[-2].startswith(PEEK_BOTTOM):
        return peek_view(lines, rows)
    if lines[-1].endswith(LIST_ENDS):
        return "list", None, "", False
    return chat_view(lines, rows)


def window_reason(row, own, view):
    """Why one window holds this background chat, or None.

    own lists the chats an attach window fits, and is empty for a window that can show any chat. An attach window
    that shows one of its own chats by name holds only that chat, and only for text typed there. When it fits
    more than one chat, it holds each of them, and the one it shows for its text. Any other window can show any
    chat, and so can an attach window, since it can go back to the list. A closed peek keeps its draft out of
    sight on its row, so such a window holds every chat but the one it shows, and that one for its text. A screen
    hub can not read, or one that names no chat, holds every chat.
    """
    if view is None:
        return WINDOW_UNREAD
    kind, session, text, _named = view
    if own and kind == "chat" and session in own:
        if text and row["session"] == session:
            return WINDOW_TEXT
        return WINDOW_UNREAD if len(set(own)) > 1 and row["session"] in own else None
    if kind == "list" or (session is not None and session != row["session"]):
        return WINDOW_UNREAD
    if session is None:
        return WINDOW_UNNAMED if text else WINDOW_UNREAD
    return WINDOW_TEXT if text else None


def held_open(row, listed, kinds, server):
    """The reason a window that shows background chats holds this one, or None.

    Each window's screen is read fresh in the terminals of kinds, since the user can switch chats there.
    `claude attach <id|name>` takes a chat's id or a part of its name, and fits takes its session id too. An attach
    that fits no chat, since a chat can get another name while it is open, is read as a window that can show any
    chat. With several windows, the reason that names the chat most closely wins. When the process listing
    failed, hub can not tell which windows are open, so every chat is held.
    """
    def fits(chat, target):
        ids = (str(chat.get("id") or ""), str(chat.get("sessionId") or ""))
        return any(known.startswith(target) for known in ids) or \
            target.casefold() in str(chat.get("name") or "").casefold()

    background = [chat for chat in listed if isinstance(chat, dict) and chat.get("kind") == "background"]

    def reason(target, pid):
        own = [chat["sessionId"] for chat in background if chat.get("sessionId") and fits(chat, target)] \
            if target else []
        return window_reason(row, own, window_view(window_screen(pid, kinds, server), listed))

    windows = windows_on_background_chats()
    if windows is None:
        return PROCESSES_UNREAD
    found = {reason(target, pid) for target, pid in windows}
    return next((why for why in (WINDOW_TEXT, WINDOW_UNNAMED, WINDOW_UNREAD) if why in found), None)


def runs(pid):
    """Whether pid still runs. A zombie has exited, though no parent has reaped it yet."""
    return sessions.pid_runs(pid) and not sessions.is_zombie(pid)


def runs_after_stop(row):
    """runs() for a chat that got /exit. When HUB_PROBE_LOG names a file, as tests set it, each answer is also
    written there with the time and the state ps shows. A failing test can then show where the exit wait went."""
    running = runs(row["pid"])
    timings = os.environ.get("HUB_PROBE_LOG")
    if timings:
        try:
            with open(timings, "a") as handle:
                handle.write(f"{time.time():.3f} hub {row['name']} poll: running={running} "
                             f"ps stat={sessions._ps('stat', row['pid'])!r}\n")
        except OSError:
            pass  # a bad path never stops a shutdown
    return running


def holds_files(folder):
    """Whether a job folder holds anything but Claude Code's own status files and empty folders. A missing folder
    holds nothing. Raises OSError when the folder, or one inside it, can not be read or is no plain folder."""
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            raise NotADirectoryError(folder)
    except FileNotFoundError:
        return False

    def unreadable(error):
        raise error

    for path, folders, names in os.walk(folder, onerror=unreadable):
        own = JOB_FILES if path == folder else set()
        modes = [os.lstat(os.path.join(path, name)).st_mode for name in folders + names]
        if set(names) - own or not all(stat.S_ISDIR(mode) or stat.S_ISREG(mode) for mode in modes):
            return True  # a link or a special file counts too
    return False


def names_worktree(value):
    """Whether a value from state.json has a worktree field that is set, or a folder inside .claude/worktrees."""
    if isinstance(value, dict):
        return any(("worktree" in key.lower() and field) or names_worktree(field) for key, field in value.items())
    if isinstance(value, list):
        return any(map(names_worktree, value))
    return isinstance(value, str) and WORKTREES in value + "/"


class Run:
    def __init__(self, options, folder, values=None):
        self.options = options
        self.folder = folder
        self.values = values or {}
        self.popups = {}  # chat name: its pop-up lines from the last save
        self.progress_file = self.progress_target()
        self.progress_kept = None  # a progress file that holds something else, left as it was
        self.leftovers = None  # the leftovers command's report lines, once it has run
        self.gap_lines = []  # the gap steps' report lines, once the gap has run or was skipped
        self.todo = []
        self.shutdown = getattr(options, "shutdown", False)
        self.reload = getattr(options, "verb", None) == "reload"  # types /reload-plugins and stops no chat
        self.verb = "stopped" if self.shutdown else "restarted"  # for the HELD lines
        self.results = {}
        self.stopped = {}
        self.lock = None  # the run's lock, which run() hands it
        self.problems = []
        self.upgrade_line = ""
        self.upgraded_from = ""  # the version before this run's upgrade, once there was a newer one
        self.server = os.environ.get("HUB_TMUX_SERVER") or None
        self.rows = []
        self.listing_failed = False
        self.started = time.time()
        self.watched = time.time()

    def path(self, name):
        return os.path.join(self.folder, name)

    def journal(self):
        files.write_json(self.path("stopped.json"),
                         {self.key(row): resume_command(row) for row in self.stopped.values()})

    def key(self, row):
        """The chat's name in the results, the saved files and the report. Two chats can have the same name, so each
        of them gets the start of its session id too."""
        twice = len([other for other in self.rows if other["name"] == row["name"]]) > 1
        return f"{row['name']}-{row['session'][:8]}" if twice else row["name"]

    def row_now(self, row):
        """The chat's row in the listing now, with its terminal row first. A chat planned in its terminal is
        found only by a terminal row. Its background row stays listed after it exits and must not look like the
        chat coming back. A chat that came back as a copy is found by the id Claude Code gave the copy."""
        rows = sessions.listing(max_age=0)
        self.listing_failed = rows is None  # then no row does not mean that the chat is gone
        rows = rows or []
        if row.get("copy"):
            return sessions.copy_row(rows, row["copy"])
        return sessions.row_for([other for other in rows if row["kind"] == "background" or in_terminal(other)],
                                row["session"], prefer=in_terminal)

    def running_again(self, row):
        """The chat's row when it runs under a new process, else None. A background chat that ended keeps a row with
        no pid, and that is not the chat coming back."""
        now = self.row_now(row)
        return now if now and now.get("pid") and now["pid"] != row["pid"] else None

    def where_now(self, row):
        """The chat's location found again by its tty, so a closed or reused tab shows."""
        return terminal.locate({"tty": row.get("tty")}, self.server, (row["location"]["kind"],))

    def tab_closed(self, row):
        """Whether the chat's tab is gone. A new tab can get a closed one's tty, so what runs on that tty then says
        nothing about this chat. The terminal must answer that it has no such tab. No answer leaves the tab open."""
        return terminal.gone(row["location"])

    def needs_its_shell(self, row):
        """True when a restart has to hold the chat, because it has no shell around it to come back in.

        A restart types the resume line into the shell that /exit leaves behind. A shutdown types nothing after
        /exit, so the tab may go with the chat. A reload stops nothing.
        """
        return not self.shutdown and not self.reload and not row.get("shell")

    def newest_answer(self, row):
        """Take in a ready or hold the chat gave after the one the plan counted, so its newest answer counts while
        the run waits on it. Returns why a newer hold keeps the chat, else None."""
        answer = restart_answers.stored(restart_answers.read_if_good).get(row["session"]) or {}
        given = restart_answers.number(answer.get("time"))
        kind = "shutdown" if self.shutdown else "restart"
        if given is None or given <= (row.get("answered_at") or row.get("planned_at") or self.started) or not still_counts(answer) \
                or not counts_for(answer, kind):
            return None
        if answer["answer"] == "hold":
            return answered_hold(answer)
        row.update(jobs_may_stop=bool(answer.get("jobs_may_stop")), answered_at=given,
                   answered_jobs=answer.get("jobs"), footer_jobs=restart_answers.number(answer.get("footer_jobs")),
                   ready_taken_in=given)
        log(f"{row['name']}: it answered ready again" + (", and its jobs may stop" if row["jobs_may_stop"] else ""))
        return None

    def check_release(self, row):
        """A ready with --jobs-may-stop covers the jobs the chat had then. When it names them, only a job started
        after it takes the release back, since a chat gets replies of other chats all the time. A ready that names
        no jobs, from an older hub or while the task list was off or could not be read, is taken back by any prompt
        after it, as that prompt can have started a job. The calling chat gets replies of other chats while the run
        goes on, so for that one only the user's own prompt counts."""
        if not row["jobs_may_stop"] or not row.get("answered_at"):
            return
        try:
            running = running_jobs(row["session"]) if isinstance(row.get("answered_jobs"), list) else None
        except Exception:  # noqa: BLE001 - a task list that can not be read may hide a new job, so a prompt counts
            running = None
        if running is not None:
            newer = [job for job in running if job not in row["answered_jobs"]]
            if newer:
                row["jobs_may_stop"] = False
                log(f"{row['name']}: it started {', '.join(newer)} after its ready, so a job that runs now may not "
                    f"stop")
            return
        prompted = (sessions.record(row["session"]) or {}).get("user_prompted" if row["caller"] else "prompted")
        if prompted and prompted > row["answered_at"]:
            row["jobs_may_stop"] = False
            log(f"{row['name']}: it got a new prompt after its ready, so a job that runs now may not stop")

    def user_came_back(self, row):
        """Whether the user typed in a chat after its ready, or after the plan when it gave none. A shutdown would
        not bring it back. The calling chat is the one the user asked for the shutdown in."""
        if not self.shutdown or row["caller"]:
            return False
        typed_at = (sessions.record(row["session"]) or {}).get("user_prompted") or 0
        return typed_at > (row["answered_at"] or row["planned_at"])

    def refused_since(self, row):
        """REFUSED when auto mode refused the chat's ready for this kind of run after the ready the plan counted.
        CLOSE_REFUSED in a shutdown when auto mode refused the coordinator's close of it, even after the plan.
        ASKED_AGAIN when the user typed in the chat after that refusal. Else None. Each holds the chat. A check's
        run (--due) holds its caller for these too."""
        if row["caller"] and not self.due():
            return None
        kind = "shutdown" if self.shutdown else "restart"
        answered = {"answer": "ready", "for": kind, "time": row.get("answered_at")} \
            if row.get("answered_at") else None
        record = sessions.record(row["session"])
        if self.shutdown and restart_answers.close_refused_at(record) is not None:
            return CLOSE_REFUSED
        if restart_answers.refused_at(record, kind, answered) is not None:
            return REFUSED
        return ASKED_AGAIN if restart_answers.asked_again(record, kind, answered) else None

    def why_not_safe(self, row):
        """None when the chat may be stopped now, else the reason.

        A reload stops nothing, so it skips what only a stop could lose: a gone folder, a missing shell and running
        work. A refusal still holds it, so a reload never gets a refused restart done another way."""
        held = self.newest_answer(row)
        if held:
            return held
        self.check_release(row)
        now = self.row_now(row)
        if not now:
            return NO_LISTING if self.listing_failed else "gone"
        if now.get("pid") != row["pid"]:
            return "its process changed since the plan"
        if self.user_came_back(row):
            return USER_TYPED
        refusal = self.refused_since(row)
        if refusal:
            return refusal
        if row.get("unasked"):
            # It was never asked, so anything that would have made it asked holds it now.
            reason = why_ask(dict(row, status=now.get("status")), since=row["planned_at"], look=False)
            if reason:
                return CHANGED + reason
        if not self.shutdown and not self.reload and row.get("cwd") and not os.path.isdir(row["cwd"]):
            return ByHand(FOLDER_GONE.format(row["cwd"]))
        status = now.get("status")
        if status == "waiting":
            return DIALOG_OPEN
        if status == "busy" and not (turn_over(terminal.screen(row["location"]), RELOAD) if self.reload
                                     else self.only_released_work(row)):
            return "busy"
        if row["kind"] == "background":
            rows = [] if row["caller"] else sessions.listing(max_age=0)
            return background_why(now, row["jobs_may_stop"]) or (NO_LISTING if rows is None else None) or \
                (None if row["caller"] else
                 held_open(row, rows, kinds_for(self.values.get(f"{PART}.terminal")), self.server))
        if self.needs_its_shell(row):
            return NOT_SHELL
        found = self.where_now(row)
        if found is None:
            return TAB_NOT_FOUND
        if found != row["location"]:
            return "its tab changed since the plan"
        screen = terminal.screen(row["location"])
        if not (screen or "").strip():
            return "its screen could not be read"
        state = screen_state(screen)
        released = row["jobs_may_stop"] and not self.unknown_work(row, screen)
        if state == "typed-text" and not self.reload and not released and \
                JOBS.search("\n".join(tail(screen, 3))):
            return JOBS_RUN  # typed or grey suggestion text must not hide a running shell
        if state != "typed-text":
            row.pop("box_text", None)  # so a change is text that differs between two looks in a row
        if state in ("dialog", "exit-dialog"):
            return DIALOG_SCREEN
        if row.get("unasked") and state in ("busy", "jobs", "draft"):
            return CHANGED + (JOBS_RUN if state == "jobs" else SCREEN_REASONS[state])
        if state == "busy":
            return "busy"
        if state == "typed-text":
            # Text that changes is being typed. Text that stays is left to the /exit check in stop_chat.
            typed, seen = input_text(screen), row.get("box_text")
            if not seen or seen[0] != typed:
                row["box_text"] = [typed, time.time()]
                return TYPING if seen else TYPED
            if time.time() - seen[1] >= STILL:
                return None
            return TYPED
        if state == "draft":
            return "it has an unsent feedback draft, and /exit would ask to send or discard it"
        if state == "jobs" and not self.reload and not released:
            return JOBS_RUN
        return None

    @staticmethod
    def unknown_work(row, screen):
        """Whether the footer counts more background work than it did when the chat answered ready. The ready
        released all the work it had then, timers and watches too, so only more is work started after it. A ready
        that kept no count, such as one from an older hub, counts from the run's first look after it."""
        shown = footer_jobs(screen)
        if row.get("footer_jobs") is None:
            row["footer_jobs"] = shown
            return False
        return shown > row["footer_jobs"]

    @staticmethod
    def only_released_work(row):
        """Whether a chat listed busy is so only for work it said may stop. A background chat has no screen that
        could prove it."""
        return row["kind"] == "interactive" and row["jobs_may_stop"] and \
            turn_over(terminal.screen(row["location"]))

    def wait_safe(self, row, end):
        """None when a chat other than the caller may be stopped now, else why not, once waiting can not help."""
        last = None
        while True:
            why = self.why_not_safe(row)
            if why is None or why == "gone" or self.final(why):
                return why
            if why != last:
                log(f"{row['name']}: waiting, {why}")
                last = why
            if time.time() >= end:
                return why
            self.watch_stopped()
            time.sleep(POLL)

    def save(self, row):
        """Keep the chat's screen, or a background chat's recent output, before the stop."""
        if row["kind"] == "background":
            _code, saved = call(["claude", "logs", row["background_id"]])
        else:
            saved = terminal.screen(row["location"]) or ""
        row["screen_file"] = self.path(f"{self.key(row)}-screen.txt")
        files.write_text(row["screen_file"], saved)
        found = popup_lines(saved)
        if found:
            self.popups[self.key(row)] = found
            files.write_text(self.path("popups.txt"), popups_text(self.popups))

    def progress_target(self):
        """The progress file to write, or None when the option is empty or not an absolute path."""
        value = (self.values.get(f"{PART}.progress_file") or "").strip()
        if not value:
            return None
        path = progress_path(value)
        if path is None:
            log(f"progress file {value} is not an absolute path, so no progress is written")
        return path

    def progress(self, status, note):
        """Write the progress record, unless the file holds something else. A failed write never stops the run."""
        if not self.progress_file or self.progress_kept:
            return
        done = len([row for row in self.todo if self.key(row) in self.results])
        try:
            existing = None if os.path.isdir(self.progress_file) else files.read_text(self.progress_file)
            if os.path.isdir(self.progress_file) or (existing is not None and not is_progress_record(existing)):
                self.progress_kept = self.progress_file
                log(f"progress file {self.progress_file} holds something else, so it is left as it was")
                return
            files.write_json(self.progress_file, progress_record(status, note, done, len(self.todo), time.time()))
            log(f"progress: {status}, {note}")
        except OSError as error:
            log(f"progress file {self.progress_file} could not be written ({error}), so no more progress is written")
            self.progress_file = None

    def progress_end(self):
        """The last progress record: done when every chat is back or stopped, else failed with the names to look at."""
        needs_look = [name for name, result in self.results.items()
                      if result.startswith("HELD") or "NOT BACK" in result or "NOT RESUMED" in result]
        needs_look += [problem for problem in self.problems if problem not in needs_look]
        if needs_look:
            self.progress("failed", "done, needs a look: " + ", ".join(needs_look))
        else:
            self.progress("done", "all chats stopped" if self.shutdown else "all chats back")

    def run_leftovers(self):
        """Run the leftovers command once, only behind its exact allow rule, and keep its report lines."""
        command = (self.values.get(f"{PART}.leftovers_command") or "").strip()
        if not command or self.leftovers is not None:
            return
        allowed = GAP.command_allowed(command)
        ran = None
        if allowed:
            words = command_words(command)
            if not words:
                log(f"leftovers: the quotes in {command} do not close, so it did not run")
            ran = call(words, timeout=60) if words else (127, "")
        log(f"leftovers: {'exit ' + str(ran[0]) if ran else 'skipped, no exact allow rule'}")
        self.leftovers = leftover_lines(command, allowed, ran)

    def alert_not_back(self, row):
        """The calling chat is not back: the report first, then a notification and a line in its tab.

        Nobody reads the report while the calling chat is down, so this is how
        the user finds out. The line is the no-op `:` with the text quoted, and
        it is typed only when a lone shell is in front in the tab.
        """
        self.report(self.rows)
        if self.values.get(f"{PART}.alert") != "on":
            return
        if terminal.notify(ALERT_TITLE, text("not_back_alert.md", name=row["name"])):
            log(f"{row['name']}: NOT BACK alert shown")
        if row.get("tab_gone") or row.get("line_unsure"):
            # Notification only. Whatever now sits where its tab was does not belong to the chat, and a tab that
            # did not answer may still hold the resume line, which this line would then be added to.
            return
        if self.tab_line(row, text("not_back_tab.md", name=row["name"], report=self.path("report.md"))):
            log(f"{row['name']}: NOT BACK line typed in its tab")

    @staticmethod
    def tab_line(row, line):
        """Type the no-op `: '<line>'` in the chat's tab, only when a lone shell is in front there. True when typed."""
        if row["kind"] != "interactive" or other_chat_in_tab(row) or program_in_front(row):
            return False
        return terminal.type_into(row["location"], ": " + shlex.quote(line))

    def gap(self, row):
        """Run the gap steps armed for the calling chat while it is down. Never raises.

        Returns (lines, left): the report lines, which the resume note also
        carries, and the process groups still alive after the sweep. A chat
        with groups left must not come back, since a step may still change
        its files. Any error keeps the chat down the same way, with the error
        in place of the groups, because then nothing proves that no step still runs.
        """
        try:
            return self.run_gap(row)
        except Exception as error:  # noqa: BLE001  the caller must still get its NOT BACK line and alert
            log(f"{row.get('name')}: gap error {error!r}, so it is not resumed")
            return self.gap_lines, [f"unknown, the gap failed ({type(error).__name__}: {error})"]

    def run_gap(self, row):
        """The gap itself, as gap() describes it. gap() turns an error here into a chat kept down."""
        name = row["name"]
        steps = armed_for(name, row["session"])
        ids = [step["id"] for step in steps]
        if not ids:
            return [], []
        if not gap_on(self.values, self.options):
            self.gap_lines = [text("gap_skipped.md", ids=", ".join(ids), name=name)]
            log(f"{name}: {self.gap_lines[0]}")
            return self.gap_lines, []
        wait = gap_wait(gap_budget(steps))
        since = time.time()
        runner = None
        log(f"{name}: gap steps {', '.join(ids)}, waiting up to {wait:.0f} s")
        try:
            self.progress("running", f"gap steps while {name} is down")
            until = time.strftime("%H:%M", time.localtime(since + wait + 60))
            if self.tab_line(row, text("gap_tab.md", name=name, time=until)):
                log(f"{name}: gap line typed in its tab")
            with open(self.path("gap-run.out"), "w") as output:
                runner = subprocess.Popen([sys.executable, "-I", GAP_RUNNER, "run", "--stopped", name,
                                           "--session", row["session"], "--out", self.folder],
                                          stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                          start_new_session=True)
            try:
                runner.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                log(f"{name}: the gap ended after {wait:.0f} s with a step still running")
        except Exception as error:  # the sweep and the resume must still happen
            log(f"{name}: gap error {error!r}")
        left = self.sweep_gap(since, runner)
        self.gap_lines = gap_result_lines(ids, GAP.read_json(self.path("gap-result.json")))
        log(f"{name}: " + " ".join(self.gap_lines) + (f" Groups left: {', '.join(left)}" if left else ""))
        return self.gap_lines, left

    def sweep_gap(self, since, runner):
        """Kill what is left of the runner and of every step group it recorded. Returns the groups still alive.

        No runner means no step started, so there is nothing to sweep.
        """
        if runner is None:
            return []
        code, output = call([sys.executable, "-I", GAP_RUNNER, "sweep", "--out", self.folder,
                             "--since", f"{since:.3f}", "--runner", str(runner.pid)], timeout=90)
        try:
            runner.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        log(f"gap sweep: {output.strip() or 'exit ' + str(code)}")
        return left_groups(code, output)

    def box(self, row, wanted, seconds=3):
        """The input box text, read until it equals wanted or the seconds pass, since a terminal may draw late."""
        end = time.time() + seconds
        while True:
            time.sleep(min(0.5, POLL))
            found = input_text(terminal.screen(row["location"]))
            if found == wanted or time.time() >= end:
                return found

    @staticmethod
    def box_drawn(row):
        """Whether the chat's screen can be read and shows its input box."""
        return box_start(tail(terminal.screen(row["location"]))) is not None

    def stop_chat(self, row, seconds=None):
        """None when the chat exited, else why it was held. It waits up to seconds, or the full wait, and sets
        row["timed_out"] when the time ran out on a reason that waiting could still end."""
        end = time.time() + min(float("inf") if seconds is None else seconds, self.options.wait * 60)
        while True:
            why = self.wait_safe(row, end)
            if why == "gone":
                return self.exited_by_hand(row)
            if why:
                row["timed_out"] = time.time() >= end and not self.final(why)
                return why
            why = self.save_and_check(row)
            if why is None:
                break
            if time.time() >= end:
                row["timed_out"] = not self.final(why)
                return why
        return self.stop_now(row)

    @staticmethod
    def final(why):
        """Whether waiting longer can not end this reason to hold a chat."""
        return why.startswith((*FINAL, CHANGED, ANSWERED_HOLD)) or why in AT_ONCE

    def save_and_check(self, row):
        self.save(row)
        return self.why_not_safe(row)  # saving takes a moment, and the chat may have woken up

    def stop_now(self, row):
        """Stop a chat that was just found safe. None when it exited, else why it was held."""
        log(f"{row['name']}: stopping")
        # Its record is gone once it exits, and remove_entry needs the folder its shell was last in.
        record = sessions.record(row["session"]) or {}
        row["last_folder"] = record.get("cwd")
        self.stopped[row["session"]] = row
        self.journal()
        if row["kind"] == "background":
            row["sent"] = True
            call(["claude", "stop", row["background_id"]])
        else:
            held = self.type_exit(row)
            if held:
                return held
        held = self.wait_exit(row)
        if held is None and not self.shutdown:
            self.mark_down(row, record)
        return held

    def mark_down(self, row, record):
        """Mark the chat down until it starts again, so a message sent to it meanwhile is noted for it."""
        path = files.state_path(os.path.join(FOLDER, "down", row["session"] + ".json"))
        mark = {"session": row["session"], "name": row["name"], "address": record.get("address"),
                "pid": row.get("pid"), "start": record.get("start"), "at": time.time()}
        try:
            files.write_json(path, mark)
        except OSError as error:
            log(f"{row['name']}: the down mark was not written, {error!r}")

    def type_exit(self, row):
        return self.type_command(row, "/exit")

    def type_command(self, row, command):
        """Type the command without Return, and press Return only when the box holds exactly that. None once Return
        was pressed, else why the chat was held. A command found after kept text is taken back."""
        location = row["location"]
        if not terminal.type_into(location, command, enter=False):
            self.forget(row)
            return UntilPrompt(f"its tab did not answer when {command} was typed; {command} may be in its input box, "
                               "check it by hand")
        box = self.box(row, command)
        try:
            again = self.why_not_safe(row) if box == command else None
        except Exception as error:  # noqa: BLE001 - a check that fails holds the chat, and the command is taken back
            again = f"hub could not check it again ({type(error).__name__})"
        if box == command and (not again or again in (TYPED, TYPING)):
            row["sent"] = True
            pressed = terminal.press(location, "enter")
            if command == "/exit":
                return None if pressed else self.return_failed(row)
            return None  # a Return that failed may still arrive, so the look after it decides
        self.forget(row)
        why = again or f"its input box shows {box!r}"
        if screen_state(terminal.screen(location)) in ("dialog", "exit-dialog") or not box:
            # Backspaces would go into a dialog, and an empty box shows nothing to take back.
            return UntilPrompt(f"it changed just before the stop ({why}); {command} may still be in its input box, "
                               "check it by hand")
        left = self.take_back(row, command, box)
        if left and left == (row.get("box_text") or [None])[0]:
            row["kept_text"] = left
            return TYPED if command == RELOAD else \
                UntilPrompt(f"{TYPED}; /exit was typed after it to check for a grey suggestion, and taken back")
        if left:
            return UntilPrompt(f"it changed just before the stop ({why}); its input box still holds {left!r}, "
                               "check it by hand")
        if not self.box_drawn(row):  # a screen that can not be read shows no text either
            return UntilPrompt(f"it changed just before the stop ({why}); {command} may still be in its input box, "
                               "check it by hand")
        return f"it changed just before the stop ({why}); {command} was taken back"

    def take_back(self, row, command, box):
        """Press one backspace for each character of the command at the end of the box, and return the box after.
        A narrow box wraps the command over lines, which input_text joins with a space."""
        found = next((match for length in range(len(command), 0, -1)
                      if (match := re.search(r" ?".join(map(re.escape, command[:length])) + "$", box))), None)
        if found is None:
            return box
        typed = len(found.group(0).replace(" ", ""))
        for _ in range(typed):
            terminal.press(row["location"], "backspace")
        return self.box(row, box[:found.start()].rstrip())

    @staticmethod
    def echoes(screen):
        """The /reload-plugins echoes above the input box, from the top."""
        lines = tail(screen, 200)
        start = box_start(lines)
        above = lines[:start] if start is not None else []
        return [index for index, line in enumerate(above) if line == RELOAD_ECHO], above

    def look(self, row, before):
        """The line under a new echo, once one comes, or None when none came in RELOAD_LOOK seconds."""
        end = time.time() + RELOAD_LOOK
        while True:
            found, above = self.echoes(terminal.screen(row["location"]))
            if len(found) > before:
                under = [line.replace("⎿", "").strip() for line in above[found[-1] + 1:]]
                said = next((line for line in under if line), None)
                if said is not None:
                    return said
            if time.time() >= end:
                return None
            time.sleep(min(0.5, POLL))

    def reload_chat(self, row, due):
        """(outcome, why) for one chat: typed with /reload-plugins and Return when it is safe, else held."""
        if row["record"] is None:
            return due.NO_RECORD_OUTCOME, NO_RECORD
        if row["location"] is None:
            return (due.NOT_TYPABLE_OUTCOME, NOT_TYPABLE) if row.get("terminal_answered", True) else \
                (due.HELD, LOOK_NOT_ANSWERED)
        why = self.wait_safe(row, time.time() + STILL + 1)
        if why in (REFUSED, ASKED_AGAIN):
            return due.REFUSED_OUTCOME, why
        if why:
            return due.HELD, why
        before = len(self.echoes(terminal.screen(row["location"]))[0])
        held = self.type_command(row, RELOAD)
        if held:
            return due.HELD, held
        said = self.look(row, before)
        if said is not None and said.startswith(RELOADED_LINE):
            return due.RELOADED, ""
        if said is None and input_text(terminal.screen(row["location"])) == RELOAD:
            self.take_back(row, RELOAD, RELOAD)  # the Return never came, so the box gets its old state back
        return due.FAILED_OUTCOME, (f"{RELOAD} drew {said!r}" if said else f"no line came under {RELOAD}")

    def return_failed(self, row):
        """The Return after /exit failed, so it may still arrive or never. None when only the wait for the exit can
        tell, else why the chat was held, with /exit out of its box again."""
        if self.box(row, "") == "/exit":
            for _ in "/exit":
                terminal.press(row["location"], "backspace")
            # A late Return empties the box too, and the chat then exits a moment later. Only a chat that still runs
            # with its box drawn after a while did not get it.
            end = time.time() + min(RETURN_WAIT, EXIT_WAIT)
            while (stays := runs(row["pid"]) and self.box_drawn(row)) and time.time() < end:
                time.sleep(min(1, POLL))
            if stays and not self.box(row, "").startswith("/") and runs(row["pid"]) and self.box_drawn(row):
                row.pop("sent")
                self.forget(row)
                return "its tab did not take the Return after /exit; /exit was taken back"
        row["exit_in_box"] = True
        return None

    def by_hand(self, row):
        """The command that resumes the chat by hand, for the log and the reports.

        A flag's value in JSON can hold a key. The command of such a chat is only in stopped.json, which only the
        user can read, and the text names that file."""
        if without_json(row["flags"]) == row["flags"]:
            return resume_command(row)
        if row["session"] not in self.stopped:
            self.stopped[row["session"]] = row
            self.journal()
        return f"the command under {self.key(row)} in {self.path('stopped.json')}"

    def forget(self, row):
        self.stopped.pop(row["session"], None)
        self.journal()

    def exited_by_hand(self, row):
        """A chat that left while the run waited on it. Nothing is typed; its command goes to the log and report."""
        if runs(row["pid"]):
            return "it left the chat listing before the restart"
        row["by_hand"] = True
        self.stopped[row["session"]] = row
        self.journal()
        self.results[self.key(row)] = (f"it exited by hand before its stop, so nothing was typed{self.kept_tab(row)}. "
                                       f"Resume it with: {self.by_hand(row)}")
        log(f"{row['name']}: exited by hand. Resume it with: {self.by_hand(row)}")
        self.report(self.rows)
        return self.results[self.key(row)]

    def missed_switch(self, result):
        """The result of a chat that came back without this run's resume line, so on its old flags. With a
        switch asked, it says the chat missed it."""
        return result + (", without the switch" if switch_of(self.options) else "")

    def watch_stopped(self):
        """About every WATCH seconds, look at each chat that is down: a closed tab, or a chat back by hand, shows now."""
        if self.shutdown or time.time() < self.watched + WATCH:
            return  # in a shutdown a chat stays down, and its tab may be closed on purpose
        self.watched = time.time()
        down = [row for row in self.stopped.values() if row["kind"] == "interactive" and not row["caller"]
                and not row.get("resume_failed") and not runs(row["pid"])]
        changed = False
        for row in down:
            if self.running_again(row):
                self.forget(row)
                self.results[self.key(row)] = self.missed_switch("back, resumed by hand")
                log(f"{row['name']}: back, resumed by hand")
                changed = True
            elif self.where_now(row) is None:
                # a failed lookup (osascript error or timeout) looks like a closed tab, so only note it
                log(f"{row['name']}: its tab was not found this time. Resume by hand if needed: {self.by_hand(row)}")
                self.results[self.key(row)] = f"its tab was not found at the last look. Resume it by hand if it stays down: {self.by_hand(row)}"
                changed = True
        if changed:
            self.report(self.rows)

    def kept_tab(self, row):
        """Shutdown only: the note for a chat whose tab hub leaves alone. With no shell around it, its tab went too."""
        if not self.shutdown:
            return ""
        return ", not resumed, and its tab was left open" if row.get("shell") else ", not resumed"

    def close_and_return(self, row):
        """Close the chat's tab while it still holds its tty. Returns whether it closed.

        When the closed tab was the one the user saw, the view goes back to the
        coordinator, but only while coordinator.return_focus is on, exactly one
        coordinator runs and the closed tab did not belong to a coordinator. Two
        coordinators leave no way to tell which one the user wants, and when a
        coordinator's tab closes, the terminal decides what shows next. A
        calling chat that is not a coordinator still sends the view back.
        """
        location = row["location"]
        coordinators = sessions.live_coordinators() if self.values.get(RETURN_FOCUS) == "on" else []
        coordinator = coordinators[0] if len(coordinators) == 1 else None
        was_in_front = bool(coordinator) and coordinator["session"] != row["session"] \
            and not row.get("coordinator") and terminal.in_front(location)
        if not terminal.close(location, row.get("tty")):
            return False
        if was_in_front:
            back = terminal.locate(coordinator, self.server)
            focused = terminal.focus(back)
            log(f"{row['name']}: the view went back to the coordinator" if focused
                else f"{row['name']}: the view could not go back to the coordinator")
        return True

    def close_tab(self, row):
        """Shutdown only: close the tab of a chat that exited on the run's own /exit. Returns the report's note.

        The tab is closed only while it is still the one the plan saw, and only
        once a shell alone is in front in it. Anything else leaves it open. A
        chat with no shell around it takes its tab with it, and that can happen
        in the middle of these checks.
        """
        if row["kind"] != "interactive":
            return ""
        end = time.time() + CLOSE_WAIT
        busy = program_in_front(row)
        while busy and time.time() < end:
            time.sleep(min(0.5, POLL))
            busy = program_in_front(row)
        closed_itself = "its tab closed with it, or could not be found again"  # no answer looks like a closed tab
        if busy:
            note = f"its tab was left open, because {program_name(busy)} runs in front in it"
        elif job := lasting_shell_job(row):
            note = ("its tab was left open, because a job started from its shell still runs there "
                    f"({os.path.basename(job[0])})")
        elif not (found := self.where_now(row)) and not row.get("shell"):
            note = closed_itself
        elif found != row["location"]:
            note = "its tab was left open, because its tab changed since the plan, or it could not be found again"
        elif self.close_and_return(row):
            note = "its tab was closed"
        elif not row.get("shell") and not self.where_now(row):
            note = closed_itself
        else:
            note = "its tab was left open, because it changed or did not answer the close"
        log(f"{row['name']}: {note}")
        return "; " + note

    def close_down(self, row):
        """Shutdown only: close the tab of a chat this run stopped and remove its dead entry. Returns the note."""
        return self.close_tab(row) + self.remove_entry(row)

    def remove_entry(self, row):
        """Shutdown only: take the dead background row of a chat this run stopped out of Claude Code's list.

        Returns the report's note, which is empty when no such row is left. It never raises, so a failed
        removal never ends the run.
        """
        if not row.get("sent"):
            return ""
        try:
            why = self.entry_kept(row)
            if not why:
                return ""
            note = f"its entry stayed in the chat list, because {why}"
        except Exception as error:  # noqa: BLE001  the other chats must still be stopped
            note = f"hub could not check whether its entry is still in the chat list ({error})"
        log(f"{row['name']}: {note}")
        return "; " + note

    def entry_kept(self, row):
        """Remove the chat's dead background rows. None when none is left, else why one stayed.

        The listing is read again before every removal, because the background service can start a dead chat
        again at any time. A row that is still listed after `claude rm` was not removed, whatever it printed.
        """
        refusals = {}  # entry id: why Claude Code kept it, when it said so
        kept = None  # the saved options this removal kept, from an entry it may have removed since
        while True:
            listed = self.rows_listed(row)
            entries = [entry for entry in listed if entry.get("kind") == "background"]
            if not entries:
                if refusals:
                    log(f"{row['name']}: its dead entry was taken out of the chat list")
                return None
            if any(entry.get("pid") for entry in listed):
                return "a process of this chat still runs"  # claude rm would end it
            for entry in entries:
                if entry.get("id") in refusals:
                    return "Claude Code did not remove it" + refusals[entry["id"]]
            # Every entry is checked before the first removal, so either all go or none does. The copy of the options
            # alone can not bring the chat back, since resume wakes an entry that is left with its own options.
            why = next(filter(None, (self.entry_not_safe(row, entry) for entry in entries)), None)
            if not why:
                why, kept = self.options_not_kept(row, entries, kept)
            if why:
                return why
            code, output = call(["claude", "rm", entries[0]["id"]])
            # Only the first line. The lines after it name flags that force the removal.
            said = next(iter(output.strip().splitlines()), "") if code != 0 else ""
            refusals[entries[0]["id"]] = f' ("{said[:200]}")' if said and "--" not in said else ""

    @staticmethod
    def rows_listed(row):
        """Every row of the chat's session in a fresh listing. Raises when the listing fails."""
        rows = sessions.listing(max_age=0)
        if rows is None:
            raise RuntimeError("the chat listing failed")
        return [other for other in rows if isinstance(other, dict) and other.get("sessionId") == row["session"]]

    @staticmethod
    def entry_not_safe(row, entry):
        """None when `claude rm` can delete nothing of worth with this entry, else why it stays.

        `claude rm` deletes jobs/<id> in Claude Code's config folder with everything in it, and the chat's
        worktree. Anything that can not be checked keeps the entry.
        """
        if not isinstance(entry.get("id"), str) or not ENTRY_ID.fullmatch(entry["id"]):
            return "the list gives no usable id for it"
        folder = os.path.join(links.claude_dir(), "jobs", entry["id"])
        try:
            if holds_files(folder):
                return f"its folder {folder} still holds files"
            state = files.read_text(os.path.join(folder, "state.json"))
            state = json.loads(state) if state is not None else None
        except (OSError, ValueError, RecursionError):
            return f"its folder {folder} could not be checked for files"
        if names_worktree([row.get("cwd"), row.get("last_folder"), entry.get("cwd"), state]):
            return "it worked in a git worktree, which the removal could delete"
        return None

    @staticmethod
    def options_not_kept(row, entries, kept):
        """(None once the options Claude Code saved for the chat's entries are kept, or when none saved any, else why
        the entries stay, the options kept so far). `claude rm` deletes them with the job folder, and chats resume
        brings the chat back with the copy. kept is what this removal kept before, from an entry the list may no
        longer have, or None.

        hub keeps one copy per chat. An entry that saved no options adds no limit, so the copy holds the options the
        others saved. When two entries saved different options, every entry stays, since one copy would lose a
        limit. When none saved any, an older copy is deleted, so resume does not bring back options the chat had
        before."""
        try:
            saved = []
            for entry in entries:
                if not isinstance(entry.get("id"), str) or not ENTRY_ID.fullmatch(entry["id"]):
                    return "the list gives no usable id for it", kept
                state = files.read_text(os.path.join(links.claude_dir(), "jobs", entry["id"], "state.json"))
                state = json.loads(state) if state is not None else None
                options = state.get("respawnFlags") if isinstance(state, dict) else state
                # A state.json that is not an object is kept as it is, so resume says the options can not be read.
                saved += [(options, state)] if options or not isinstance(state, (dict, type(None))) else []
            found = [options for options, _ in saved] + ([] if kept is None else [kept])
            if any(options != found[0] for options in found):
                return "its entries saved different options, and hub keeps one copy per chat", kept
            if saved and kept is None:
                keep_options(row["session"], saved[0][1])
                return None, saved[0][0]
            if not found:
                remove(kept_path(row["session"]))
        except (OSError, ValueError, RecursionError):
            return "hub could not keep a copy of its saved options, which the removal would delete", kept
        return None, kept

    def wait_exit(self, row):
        end = time.time() + EXIT_WAIT
        unknown = None
        while runs_after_stop(row) and time.time() < end:
            if row["kind"] == "interactive":
                screen = terminal.screen(row["location"]) or ""
                state = screen_state(screen)
                key, why, stopped = (caller_exit_answer(screen, row.get("session"), row["jobs_may_stop"])
                                     if row["caller"] else (None, None, []))
                if key:
                    files.write_text(self.path(f"{row['name']}-exit-dialog.txt"), screen)
                    terminal.press(row["location"], key)
                    if key == "enter":
                        row["stopped_timers"] = stopped
                    else:
                        time.sleep(min(1, POLL))
                        if exit_dialog_shown(terminal.screen(row["location"]) or ""):
                            return ("background work showed up at exit, and the exit dialog did not close on Esc; "
                                    "it may still exit")
                        self.forget(row)
                        return why
                    time.sleep(min(1, POLL))
                    continue
                if why:  # a dialog the reader started on and can not read, which can be a question
                    if unknown is None:
                        unknown = " / ".join(tail(screen, 3)).strip()
                        log(f"{row['name']}: {why}, nothing pressed: {unknown}")
                    time.sleep(min(1, POLL))
                    continue
                if state == "dialog" and unknown is None:
                    unknown = " / ".join(tail(screen, 3)).strip()
                    log(f"{row['name']}: a dialog opened after /exit, nothing pressed: {unknown}")
                if state == "exit-dialog":
                    if row["jobs_may_stop"]:
                        terminal.press(row["location"], "enter")
                    else:
                        terminal.press(row["location"], "esc")
                        time.sleep(min(1, POLL))
                        if screen_state(terminal.screen(row["location"])) == "exit-dialog":
                            return ("background work showed up at exit, and the exit dialog did not close on Esc; "
                                    "it may still exit")
                        self.forget(row)
                        return "background work showed up at exit, so the exit was cancelled and the work kept running"
            time.sleep(min(1, POLL))
        if runs(row["pid"]):
            if unknown:
                return f"a dialog opened after /exit ({unknown}); nothing was pressed and it was left running"
            if row.get("exit_in_box"):
                return UntilPrompt(f"it did not exit within {EXIT_WAIT:.0f} s of the stop, so it was left running; "
                                   "/exit may still be in its input box, check it by hand")
            return f"it did not exit within {EXIT_WAIT:.0f} s of the stop, so it was left running"
        return None

    def prompt(self, row, note):
        # timers is "" or starts with a space, since text() drops a file's leading space.
        if row["caller"]:
            timers = resume_timers(row.get("session"), row.get("stopped_timers") or [], self.dialog_time(row),
                                   time.time(), row.get("log"))
            return text("resume_caller.md", note=note, report=self.path("report.md"), timers=timers)
        timers = timers_line(row.get("session"), row.get("log"))
        return text("resume.md", time=time.strftime("%H:%M"), note=note, screen=row.get("screen_file", ""),
                    timers=timers)

    def dialog_time(self, row):
        """When the chat's exit dialog was saved, else when it stopped, so a one-time timer's due time counts from
        the moment the chat went down. Real time, as the file's own time is."""
        try:
            return os.path.getmtime(self.path(f"{row['name']}-exit-dialog.txt"))
        except OSError:
            return row.get("ended") or time.time()

    def resume(self, row, note):
        """The chat's result. It never raises, so one chat's failure leaves the next chat's resume to run."""
        try:
            return self.resume_once(row, note)
        except Exception as error:  # a chat that is down must still reach the report
            log(f"{row['name']}: resume error {error!r}")
            return self.not_back(row, f"its resume failed ({type(error).__name__})")

    def resume_once(self, row, note):
        # The user may have resumed it in another tab, so its old tab shows nothing. A listing that failed does not
        # say that it is down, so hub looks again for a short time.
        again, end = self.running_again(row), time.time() + LISTING_WAIT
        while self.listing_failed and time.time() < end:
            time.sleep(POLL)
            again = self.running_again(row)
        if again:
            self.forget(row)
            log(f"{row['name']}: back, resumed by hand")
            return self.missed_switch("back, resumed by hand")
        if self.listing_failed and row["kind"] == "background":
            return self.not_back(row, NOT_STARTED)
        # Without the listing, hub's own record still tells. A chat resumed by hand wrote its new process there.
        recorded = sessions.record(row["session"]) if self.listing_failed else None
        if recorded and recorded.get("pid") != row["pid"] and sessions.is_alive(recorded):
            self.forget(row)
            log(f"{row['name']}: back, resumed by hand, as its record says while the chat listing fails")
            return self.missed_switch("back, resumed by hand")
        prompt = self.prompt(row, note)
        log(f"{row['name']}: resuming")
        seconds = self.resume_wait()
        if row["kind"] == "background":
            return self.resume_background(row, prompt, seconds)
        # Interactive: type the resume in the chat's own tab, only at an idle prompt, and once more if the
        # first try does not come back. If it still does not, the tab is closed the safe way, so the chat is
        # never left as a dead shell, which is what /exit leaves between the exit and the resume.
        command = resume_command(row, prompt)
        for attempt in (1, 2):
            typed = self.type_resume(row, command)
            row["line_unsure"] = typed == NO_ANSWER  # it may still have arrived, so only a wait can tell
            if typed is not True and not row["line_unsure"]:
                if row["caller"] and typed == TAB_GONE:
                    # The caller exited by hand and its own tab is gone, so it can not be typed into. Bring it
                    # back in the background instead of leaving it NOT BACK; see caller_background_fallback.
                    return self.caller_background_fallback(row, prompt, seconds)
                tried = f"it did not come back within {seconds:.0f} s, and then " if attempt == 2 else ""
                return self.not_back(row, tried + typed)  # a retry would type nothing either
            back = self.wait_resumed(row, seconds)
            if back is not None:
                return back
            if row["line_unsure"] and (attempt == 2 or not self.may_type_again(row)):
                return self.not_back(row, NO_ANSWER)
            if attempt == 1:
                log(f"{row['name']}: not back on the first resume, typing it once more")
        return self.resume_failed(row, f"it did not come back within {seconds:.0f} s, after one retry")

    def may_type_again(self, row):
        """Whether the resume line may be typed again after a write that failed and a chat that did not come back.

        A late line would start the chat, and a second one would then be typed into it. A terminal takes its
        commands in order, so once it answers again, no line is still on its way. The listing and the programs in
        the tab must be readable too, since type_resume looks there for a chat that already runs.
        """
        return not self.listing_failed and self.where_now(row) == row["location"] and \
            bool((terminal.screen(row["location"]) or "").strip()) and bool(terminal.processes_on(row.get("tty")))

    def resume_background(self, row, prompt, seconds):
        """Resume the chat in the background with its planned flags and cwd, and wait for it to come back.

        Claude Code starts a copy when it gets flags for a chat that ran in the background before, and prints the
        id of the copy. The chat is back when that copy runs."""
        code, output = call(["claude", "--bg", "--resume", row["session"], *row.get("flags", []), "--", prompt],
                            cwd=row.get("cwd"))
        if code != 0:
            log(f"{row['name']}: the background resume exited {code}: {output.strip()[:200]}")
        copied = COPY_NOTE.search(output)
        said = next((line.strip() for line in output.splitlines() if COPY_NOTE.search(line)), "")
        row["copy"] = copied.group(1) if copied else None
        back = self.wait_resumed(row, seconds)
        if back is None:
            return self.not_back(row, f"it did not come back within {seconds:.0f} s")
        if copied:
            back += (f" as a copy with a new session id ({row['copy']}). Claude Code said \"{said[:300]}\" Its old "
                     f"entry ({row['background_id']}) stays in the list")
        return back

    def caller_background_fallback(self, row, prompt, seconds):
        """The caller exited by hand and its own tab is gone, so the resume can not be typed anywhere. Bring
        it back in the background instead, using its cwd and kept flags, so it is never left simply down. The
        row is marked background so wait_resumed looks for it by session, not in a terminal. If even the
        background resume does not come back, NOT BACK with the by-hand resume command is the honest outcome.

        A chat that already runs again, under its session (in the background too, whatever its name) or under
        its name, is left where it runs, so no second copy of it is started. When the chat listing fails,
        nothing shows whether it runs, so nothing is started and it is NOT BACK with its resume command.
        """
        row["tab_gone"] = True  # so the NOT BACK alert never types a line where the tab was
        listed = sessions.listing(max_age=0)
        if listed is None:
            return self.not_back(row, f"its tab is gone and {NOT_STARTED}")
        running = sessions.live_rows_of(row["session"], listed) or sessions.live_chats(row["name"], listed)
        if running:
            where = running[0]
            log(f"{row['name']}: its tab is gone, but it already runs again (pid {where['pid']}), so it was "
                "left there")
            self.forget(row)
            return self.missed_switch(f"back, it already ran again as {where['name'] or row['name']} "
                                      f"(pid {where['pid']}), so no second copy was started")
        log(f"{row['name']}: its tab is gone, so it is resumed in the background")
        row["kind"] = "background"
        result = self.resume_background(row, prompt, seconds)
        return result if result.startswith("NOT BACK") else result + ", in the background because its tab was gone"

    def resume_wait(self):
        """How long to wait for a resumed chat to come back. After an upgrade the first launch of the new
        binary is slow (plugin reload, MCP reconnect), so the wait is doubled. Setting HUB_RESTART_RESUME_WAIT
        scales both, since it sets RESUME_WAIT."""
        return RESUME_WAIT * 2 if getattr(self.options, "upgrade", False) else RESUME_WAIT

    def wait_idle(self, row):
        """Wait up to RESUME_IDLE_WAIT for the chat's tab to reach an idle shell prompt, so the resume is
        never typed while the shell is still printing the exit line. This mirrors the wait rename() uses."""
        end = time.time() + RESUME_IDLE_WAIT
        while screen_state(terminal.screen(row["location"]) or "") != "idle" and time.time() < end:
            time.sleep(POLL)

    def type_resume(self, row, command):
        """Type the resume command into the chat's own tab, once it is idle. Returns True when it was typed,
        NO_ANSWER when the write failed in a tab that may still be there, else the reason nothing was typed:
        another chat or program holds the tab, the tab is gone, or the Ctrl-C before the line did not get through."""
        if row.get("tab_gone"):
            return TAB_GONE
        self.wait_idle(row)
        other = other_chat_in_tab(row)
        if other and self.tab_closed(row):
            return TAB_GONE
        if other:
            return f"nothing was typed because another chat runs in its tab ({other.get('title') or other['session'][:8]})"
        # The tab is looked up first, since that can take seconds in iTerm, and a program started meanwhile must
        # still be seen by the looks below. A closed tab is not found again either, and it is TAB_GONE, so the caller
        # can still come back in the background.
        if self.where_now(row) != row["location"]:
            return TAB_GONE if self.tab_closed(row) else TAB_MOVED
        # The user may have started an editor, ssh or a script that waits for an answer there while the chat was
        # down, and it would take the line, or the Ctrl-C below. A short command of the shell's own prompt ends
        # within the wait, so only the shell must be in front for a whole second, or half of a shorter CLOSE_WAIT.
        found = self.quiet_prompt(row)
        if found is None:
            return TAB_GONE if self.tab_closed(row) else UNREAD_TAB
        program, shell = found
        if program:
            return TAB_GONE if self.tab_closed(row) else another_program(program)
        command = one_line(command, shell)
        if not (shell and line_editor(shell)) and len(command.encode()) > CUT_LINE:
            return ("nothing was typed because its resume line is too long for the shell in its tab "
                    f"({shell_name(shell) if shell else 'unknown'})")
        # One last look right before the Ctrl-C, so a program started after the quiet second gets no key either.
        front = front_of_tab(row)
        program = next((words for words in front or [] if not at_prompt(words)), None)
        if (front is None or program) and self.tab_closed(row):
            return TAB_GONE
        if front is None:
            return UNREAD_TAB
        if program:
            return another_program(program)
        # Text typed between the stop and the resume would become part of the command, and a line that ends in a
        # backslash or an open quote would join it. Ctrl-C drops all of it. After a failed write it can be the line
        # itself. When the Ctrl-C does not get through, the line is not typed, since it would join that text.
        if not terminal.press(row["location"], "interrupt"):
            if row.get("line_unsure"):
                return NO_ANSWER
            return TAB_GONE if self.tab_closed(row) else NO_CTRL_C
        if not terminal.type_into(row["location"], command):
            return TAB_GONE if self.tab_closed(row) else NO_ANSWER
        return True

    @staticmethod
    def quiet_prompt(row):
        """(program, shell) once only a shell at its prompt was in front for the quiet time, or at the end of
        CLOSE_WAIT. program is the last other one seen when the tab never got quiet, shell the shell's command line.
        None when the programs in the tab could not be read. An empty listing is read again within CLOSE_WAIT, and
        the quiet second starts over after it, since nothing shows what ran in the tab then."""
        quiet_time, end = min(1, CLOSE_WAIT / 2), time.time() + CLOSE_WAIT
        program, shell, quiet = None, None, None
        while True:
            front, now = front_of_tab(row), time.time()
            seen = next((words for words in front or [] if not at_prompt(words)), None)
            shell = next((words for words in front or [] if at_prompt(words)), shell)
            program, quiet = (seen or program, None) if seen or front is None else (program, quiet or now)
            if quiet and now - quiet >= quiet_time:
                return None, shell
            if now >= end:
                return (program, shell) if program else None
            time.sleep(min(0.2, POLL))

    def wait_resumed(self, row, seconds):
        """Wait up to seconds for a new process of the chat to appear. Returns the result string when it came
        back (renamed if it came back under another name), else None."""
        end = time.time() + seconds
        while time.time() < end:
            now = self.running_again(row)
            if now:
                self.forget(row)
                if row["kind"] == "interactive" and (now.get("name") or "") != row["name"]:
                    return self.rename(row)
                return "back"
            time.sleep(POLL)
        return None

    def resume_failed(self, row, why):
        """An interactive in-place resume that never confirmed a new process. Mark it NOT BACK, and for a
        chat other than the caller close its tab the safe way, so the outcome is always one of two, resumed
        or closed, and never a dead shell left at the exit's bare prompt."""
        note = self.not_back(row, why)
        if not row["caller"]:
            note += self.close_orphan_shell(row)
        return note

    def close_orphan_shell(self, row):
        """Close the tab of an interactive chat whose in-place resume did not bring it back, but only when
        that is safe. Returns the report's note.

        Launch-aware, unlike close_tab (shutdown only, which waits for a front program to clear): a
        claude --resume was just typed and may be mid cold-start, slow right after an upgrade, so a bare
        shell is not on its own proof the resume failed. The tab is closed only once no claude is starting
        in it and nothing else runs in front, held steady for a short margin, and only while it is still the
        tab the plan saw. Anything else leaves it open, so a chat still coming up is never closed.
        """
        steady = time.time() + CLOSE_SETTLE
        while time.time() < steady:
            if coming_up := self.coming_up(row):
                return "; " + coming_up
            time.sleep(min(0.5, POLL))
        if coming_up := self.coming_up(row):
            return "; " + coming_up
        if job := lasting_shell_job(row):
            note = ("its tab was left open, because a job started from its shell still runs there "
                    f"({os.path.basename(job[0])})")
        elif self.where_now(row) != row["location"]:
            note = "its tab was left open, because its tab changed since the plan, or it could not be found again"
        elif self.close_and_return(row):
            note = "its tab was closed after the resume did not bring it back"
        else:
            note = "its tab was left open, because it changed or did not answer the close"
        log(f"{row['name']}: {note}")
        return "; " + note

    def coming_up(self, row):
        """A reason the tab may still have a chat coming up in it, so it must not be closed, or None: a
        claude starting in it, or another program running in front."""
        if other_chat_in_tab(row):
            return "its tab was left open, because a chat may still be coming up in it"
        if busy := program_in_front(row):
            return f"its tab was left open, because {program_name(busy)} runs in front in it"
        return None

    def rename(self, row):
        """Give a chat that came back under another name its own name again, typed only at an idle prompt."""
        end = time.time() + RENAME_WAIT
        while screen_state(terminal.screen(row["location"]) or "") != "idle" and time.time() < end:
            time.sleep(POLL)
        if screen_state(terminal.screen(row["location"]) or "") != "idle":
            return f"back, but not renamed: its screen is not at an idle prompt. Type /rename {row['name']} in it by hand"
        if not terminal.type_into(row["location"], f"/rename {row['name']}"):
            return f"back, but not renamed: its tab did not take the command. Type /rename {row['name']} in it by hand"
        log(f"{row['name']}: renamed")
        return "back, renamed"

    def not_back(self, row, why):
        row["resume_failed"] = True
        self.problems.append(row["name"])
        log(f"{row['name']}: not back, {why}")
        return f"NOT BACK, {why}. Resume it by hand: {self.by_hand(row)}"

    def upgrade(self):
        """Upgrade Claude Code only. Returns the note for the resume prompts."""
        watch = load_release_watch()
        install = watch.install_of(os.path.realpath(shutil.which("claude") or "claude")) or {}
        command = {"cask": ["brew", "upgrade", "--cask", install.get("name")],
                   "formula": ["brew", "upgrade", install.get("name")]}.get(install.get("shape"), ["claude", "update"])
        before = self.version()
        log(f"upgrade: {' '.join(command)} (now {before or 'unreadable'})")
        # The stopped chats stay down until the upgrade ends. Looking at them meanwhile shows a closed tab or a
        # chat back by hand.
        code, output = call_watching(command, self.watch_stopped, timeout=900,
                                     env=dict(os.environ, HOMEBREW_NO_INSTALL_CLEANUP="1"))
        files.write_text(self.path("upgrade.log"), output)
        after = self.version()
        log(f"upgrade exit {code}, {before} -> {after}")
        if code != 0 or not after:
            self.upgrade_line = f"Claude Code upgrade FAILED (exit {code}, version now {after or 'unreadable'})"
            self.problems.append("upgrade")
            return ""
        if after == before:
            self.upgrade_line = f"Claude Code upgrade: no new version ({after})"
            return ""
        self.upgrade_line = f"Claude Code upgrade: {before} -> {after}"
        self.upgraded_from = before
        watch.record_seen(after)  # the chats this round brings back run it, so the watch raises nothing for them
        return f" on Claude Code {after}"

    @staticmethod
    def version():
        code, output = call(["claude", "--version"])
        found = VERSION.search(output) if code == 0 else None
        return found.group(0) if found else ""

    def resume_late(self, note):
        """A chat that exited after its exit wait gets one more wait, and is resumed once it is down."""
        late = [row for row in self.stopped.values() if not row["caller"] and not row.get("resume_failed")
                and not row.get("by_hand")]
        end = time.time() + EXIT_WAIT
        while late and any(runs(row["pid"]) for row in late) and time.time() < end:
            self.watch_stopped()
            time.sleep(min(1, POLL))
        for row in late:
            if runs(row["pid"]):
                self.problems.append(row["name"])  # it got /exit and still runs, so the caller stays up
            else:
                row["held"] = None  # it exited in the end, so its outcome is not HELD
                self.results[self.key(row)] = "exited late, " + self.resume(row, note)

    def name_unreported_stops(self):
        """Shutdown: a chat that got /exit before an error ended the loop has no result yet. Name it, tab left open.

        A chat that still runs is not marked HELD, so stop_late does not close its tab outside the error's reach.
        """
        for row in [row for row in self.stopped.values() if not row["caller"] and self.key(row) not in self.results]:
            if runs(row["pid"]):
                self.results[self.key(row)] = ("it got the stop, but the run hit an error before it exited, so it may "
                                               "still run; its tab was left open")
            else:
                self.results[self.key(row)] = f"stopped{self.kept_tab(row)}{self.remove_entry(row)}"
            log(f"{row['name']}: {self.results[self.key(row)]}")

    def stop_late(self):
        """Shutdown: a chat that exited after its exit wait is marked stopped, and its tab is closed."""
        late = [row for row in self.stopped.values() if not row["caller"] and not row.get("by_hand")
                and self.results.get(self.key(row), "").startswith("HELD")]
        end = time.time() + EXIT_WAIT
        while late and any(runs(row["pid"]) for row in late) and time.time() < end:
            time.sleep(min(1, POLL))
        for row in late:
            if runs(row["pid"]):
                self.problems.append(row["name"])  # it got /exit and still runs, so the caller stays up
            else:
                self.results[self.key(row)] = "stopped (it exited late), not resumed" + self.close_down(row)

    def report(self, rows):
        lines = [f"# {'Shutdown' if self.shutdown else 'Restart'} {os.path.basename(self.folder)}", ""]
        if self.shutdown:
            lines.append("Shutdown: no chat was resumed, and Claude Code was not upgraded.")
        if self.upgrade_line:
            lines.append(f"{self.upgrade_line} (log: {self.path('upgrade.log')})")
        if switch_of(self.options):
            lines.append(switch_line(switch_of(self.options)))
        for row in rows:
            lines.append(f"- {self.key(row)} ({row['kind']}): {self.results.get(self.key(row), row.get('why') or 'left alone')}")
        left_open = len(private_chats.open_ids())  # hub's listing hides them, so no row above names one
        if left_open:
            lines.append(text("private_left_open_one.md") if left_open == 1
                         else text("private_left_open_many.md", count=left_open))
        if self.stopped and self.shutdown:
            lines.append(f"\nThese chats got the stop ({self.path('stopped.json')}). "
                         "To bring one back after it has exited, run its command:")
            lines += [f"- {row['name']}: {self.by_hand(row)}" for row in self.stopped.values()]
        elif self.stopped:
            lines.append(f"\nThese chats were stopped and are not back yet ({self.path('stopped.json')}). "
                         "Once one has exited, resume it with its command:")
            lines += [f"- {row['name']}: {self.by_hand(row)}" for row in self.stopped.values()]
        if os.path.exists(self.path("popups.txt")):
            lines.append("\n" + text("popups_saved.md", path=self.path("popups.txt")))
        if self.progress_kept:
            lines.append("\n" + text("progress_kept.md", path=self.progress_kept))
        if self.gap_lines:
            lines.append("\n" + "\n".join(self.gap_lines))
        if self.leftovers:
            lines.append("\n" + "\n".join(self.leftovers))
        files.write_text(self.path("report.md"), "\n".join(lines) + "\n")

    def go(self, rows):
        self.rows = rows
        todo = self.todo = [row for row in rows if row["action"] in TO_DO]
        for row in rows:
            if row["action"] not in TO_DO:
                self.results[self.key(row)] = row["why"]
                row["held"], row["ended"] = row["why"], time.time()
        note, slow, failed = "", [], False
        self.progress("running", "starting")
        try:
            # A short first try for each chat, so the chats that stop come back without waiting for a slow one
            slow = self.stop_each([row for row in todo if not row["caller"]], note, first_try=True)
            if self.options.upgrade:
                self.progress("running", "upgrading Claude Code")
                note = self.upgrade()
        except Exception as error:  # every stopped chat must still come back
            failed = True
            log(f"error: {error!r}" + ("" if self.shutdown else "; resuming every stopped chat"))
            self.problems.append(f"error {type(error).__name__}")
        finally:
            self.resume_down(note)
        try:
            if failed:
                for row in slow:
                    self.held(row, row["first_why"])
            else:
                self.stop_each(slow, note)  # the full wait for each, and each one that stops comes back at once
        except Exception as error:
            log(f"error: {error!r}" + ("" if self.shutdown else "; resuming every stopped chat"))
            self.problems.append(f"error {type(error).__name__}")
        finally:
            self.resume_down(note)
        if self.shutdown:
            self.name_unreported_stops()
            self.stop_late()
        else:
            self.resume_late(note)
        if any(row["caller"] for row in todo):
            # The calling chat can take a while to end its turn. A second run may start meanwhile, and its plan
            # leaves this chat, whose pending mark names this run.
            self.let_lock_go(waits=True)
        for row in [row for row in todo if row["caller"]]:
            self.stop_caller(row, note)
        self.finish(rows)
        # After finish(), so the report the notice points at is there. Only in a round nobody ordered.
        for row in [row for row in rows if row["caller"] and row["action"] not in TO_DO
                    and row["why"] not in CALLER_CHOSE]:
            # A check's run gives a caller that needs a restart by hand one by-hand line instead, so no notice
            if self.not_ordered() and not (self.due() and isinstance(row["why"], ByHand)):
                self.held_notice(row, row["why"])  # plan() left the caller for a reason it did not choose

    def let_lock_go(self, waits=False):
        """Free the lock. With waits the run goes on, so it first leaves its mark in WAITING, which running_now reads."""
        if self.lock is None:
            return
        if waits:
            files.write_json(waiting_path(os.getpid()), {"pid": os.getpid(), "start": own_start()})
        release_lock(self.lock)
        self.lock = None
        if waits:
            log("the lock is free, so another restart may start while this one waits for the calling chat")

    def stop_each(self, rows, note, first_try=False):
        """Stop each chat in turn. A chat that stops comes back at once, unless an upgrade comes first. With
        first_try, a chat not ready within FIRST_TRY is left for later, and the chats left are returned. Once a
        chat is down until the upgrade, the next chats get one look and no wait, so the stopped chats come back
        first."""
        slow, down = [], False
        for row in rows:
            self.progress("running", f"stopping {row['name']}")
            limit = (0 if down else FIRST_TRY) if first_try else None
            why = self.stop_chat(row, limit)
            if row.pop("timed_out", False) and first_try and limit < self.options.wait * 60:
                row["first_why"] = why
                log(f"{row['name']}: not ready yet, so it is tried again after the others")
                slow.append(row)
                continue
            row["held"], row["ended"] = (None if row.get("by_hand") else why), time.time()
            if row.get("by_hand"):
                continue
            if why:
                self.held(row, why)
            elif self.shutdown:
                log(f"{row['name']}: stopped, not resumed")
                self.results[self.key(row)] = "stopped, not resumed" + self.close_down(row)
            elif not self.options.upgrade or not first_try:
                self.results[self.key(row)] = self.resume(row, note)
            else:
                down = True
        return slow

    def held(self, row, why):
        row["held"], row["ended"] = why, time.time()
        self.results[self.key(row)] = f"HELD, not {self.verb}: {why}"
        log(f"{row['name']}: held, {why}")

    def resume_down(self, note):
        """Bring back every chat this run stopped that is down. Each chat on its own: resume() never raises, and a
        failed one is named NOT BACK in the report."""
        for row in [row for row in self.stopped.values() if not self.shutdown and not row["caller"]
                    and not row.get("resume_failed") and not row.get("by_hand") and not runs(row["pid"])]:
            self.results[self.key(row)] = self.resume(row, note)

    def finish(self, rows):
        """The end of a run, also after an error: the leftovers list, the last report and the last progress."""
        if self.upgraded_from and any(row["action"] not in TO_DO or
                                      self.results.get(self.key(row), "").startswith("HELD") for row in rows):
            # A chat was left or held on the old version, so the release watch may tell the user after this run
            load_release_watch().record_seen(self.upgraded_from)
        self.run_leftovers()
        self.report(rows)
        self.progress_end()

    def stop_caller(self, row, note):
        """Stops the calling chat last and brings it back. It sets row["held"] and row["ended"], as go() does for the
        other chats, so outcome_of can give a check's run its outcome. held is the why when the chat is held, else
        None, also when it exited but did not come back, since alert_not_back names that. A step that fails while
        the chat still runs and before Return was pressed on its /exit (row["sent"]) holds it with the error's type,
        so the outcome is not RESTARTED. After that it is on its way down, and a held row would leave it with no
        resume."""
        row["held"] = None
        try:
            self.caller_steps(row, note)
        except Exception as error:
            if row["held"] is None and runs(row["pid"]) and not row.get("sent"):
                row["held"] = f"a step of its restart failed ({type(error).__name__}), so this chat stays up"
                self.results[self.key(row)] = f"HELD, not {self.verb}: {row['held']}"
            raise
        finally:
            row.setdefault("ended", time.time())  # caller_steps sets it once the chat is down

    def caller_steps(self, row, note):
        name = self.key(row)
        if runs(row["pid"]):
            if self.problems:
                why = (f"an earlier step failed ({', '.join(self.problems)}), "
                       "so this chat stays up to deal with it")
                row["held"] = why
                self.results[name] = f"HELD, not {self.verb}: {why}"
                self.held_notice(row, why)  # first, so the notice is there when the held line lands
                self.held_alert(row)
                return
            self.results[name] = "stopped last (the calling chat), not resumed" if self.shutdown else \
                "restarted last (the calling chat)"
            self.report(self.rows)
            self.progress("running", f"{'stopping' if self.shutdown else 'restarting'} {name} last")
            why = self.caller_turns(row)
            if why and row["session"] in self.stopped:
                end = time.time() + CALLER_WAIT  # it got /exit, and no one else is left to resume it
                while runs(row["pid"]) and time.time() < end:
                    time.sleep(min(1, POLL))
                why = None if not runs(row["pid"]) else why
            if why and runs(row["pid"]):
                why = "it left the chat listing, so it could not be checked" if why == "gone" else why
                row["held"] = why  # with its type, so TYPED stays UntilPrompt and NOT_SHELL stays ByHand
                self.results[name] = f"HELD, not {self.verb}: {why}"
                self.held_notice(row, why)
                self.held_alert(row)
                return
        row["ended"] = time.time()  # the chat is down from here, and its resume counts its timers from this time
        if self.shutdown:
            self.caller_down(row)
            return
        if row["session"] not in self.stopped:  # it exited by hand
            if self.running_again(row):
                self.results[name] = self.missed_switch("back, resumed by hand (the calling chat)")
                log(f"{name}: back, resumed by hand")
                return
            busy = program_in_front(row)
            if busy and self.tab_closed(row):
                row["tab_gone"], busy = True, None  # so nothing is typed, and it comes back in the background
            if busy:
                log(f"{name}: exited by hand, not typed, {program_name(busy)} runs in its tab. "
                    f"Resume by hand: {self.by_hand(row)}")
                self.results[name] = ("NOT RESUMED, it exited by hand and something else runs in its tab, "
                                      f"so nothing was typed. Resume it by hand: {self.by_hand(row)}")
                self.problems.append(name)
                self.alert_not_back(row)
                return
            log(f"{name}: exited by hand, so it is resumed" + ("" if row.get("tab_gone") else " in its tab"))
            self.stopped[row["session"]] = row
            self.journal()
        # The gap runs only on a clean run: after a failed step the chat comes back at once to deal with it
        lines, left = ([], []) if self.problems else self.gap(row)
        if left:
            self.results[name] = text("gap_not_back.md", groups=", ".join(left), command=self.by_hand(row))
            self.problems.append(name)
            log(f"{name}: not resumed, a gap step left processes running")
            self.alert_not_back(row)
            return
        self.results[name] = "restarted last (the calling chat): " + self.resume(row, gap_note(note, lines))
        if row.get("resume_failed"):
            self.alert_not_back(row)

    def caller_down(self, row):
        """Shutdown: the calling chat has exited. Its tab is closed only when the run's own /exit stopped it."""
        name = self.key(row)
        if row["session"] in self.stopped:
            log(f"{name}: stopped last, not resumed")
            self.results[name] = "stopped last (the calling chat), not resumed" + self.close_down(row)
            return
        if self.running_again(row):
            self.results[name] = "running again, resumed by hand (the calling chat), so it was left alone"
            log(f"{name}: running again, resumed by hand")
            return
        # Someone exited it by hand and may be using that shell, so its tab stays.
        self.stopped[row["session"]] = row
        self.journal()
        log(f"{name}: exited by hand{self.kept_tab(row)}")
        self.results[name] = (f"stopped (the calling chat exited by hand){self.kept_tab(row)}. "
                              f"To bring it back: {self.by_hand(row)}")

    def caller_turns(self, row):
        """Stop the calling chat at a safe turn end. None when it exited, else why it was held, or "gone".

        Until its first turn end since the run started, it is checked every poll,
        as hub's older Stop hook check wrote no mark. After that it is checked at
        each turn end, and when no turn has ended for RECHECK seconds.

        Three rungs, so a caller that can not go quiet is not deferred forever:
        up to force_after it waits the full settle hold; after force_after it
        takes the first clean turn boundary without that hold (no work is lost,
        the boundary is a finished turn); after hard_interrupt_after, when the
        only thing left is its own streaming turn, it presses Esc to end that
        turn and stop, which discards the in-flight turn and notifies.
        A round run with --not-ordered never takes the third rung, so a turn the
        user starts in the caller always ends on its own.
        """
        start = time.time()
        end = start + self.options.wait * 60
        force_at = start + self.caller_after("force_after", 2)
        hard_at = float("inf") if self.not_ordered() else start + self.caller_after("hard_interrupt_after", 10)
        if hard_at <= end:
            # The loop runs only while time < end, so a hard-interrupt point at the very end of the wait (10 and
            # 10 minutes by default) would never be reached. Give it a margin for Esc, the lag after it, and a stop.
            end = max(end, hard_at + HARD_MARGIN)
        handled = checked = self.started
        why, last = "it was not safe to stop at any check while the restart waited", None
        while time.time() < end:
            self.watch_stopped()
            if not runs(row["pid"]):
                return "gone"
            mark = turn_end_time(row["session"])
            polling = mark is None or mark <= self.started
            turn = not polling and mark > handled
            due_hard = time.time() >= hard_at
            if polling or turn or due_hard or time.time() - checked >= RECHECK:
                handled, checked = (mark if turn else handled), time.time()
                forcing = time.time() >= force_at
                why = self.caller_why(row) if polling else self.settle(row, forcing)
                if polling and why is None:
                    # It may be idle only because its first turn end is not marked yet, and a hook can still wake it.
                    why = self.settle(row, forcing)
                if why is None:
                    why = self.save_and_check(row)
                    why = KEPT if why is None and self.kept(row) else why
                if why is None:
                    why = self.stop_now(row)
                    if why is None or row["session"] in self.stopped or not why.endswith("taken back"):
                        return why
                elif why == "busy" and due_hard and self.streaming_only(row):
                    tried_stop, why = self.hard_interrupt(row)
                    # Only a stop that ran ends the wait. A hold reason seen after Esc, such as a chat still
                    # busy a moment later or a dialog that opened, is waited on like any other.
                    if tried_stop and (why is None or row["session"] in self.stopped or not why.endswith("taken back")):
                        return why
                if why == "gone" or why.startswith(FINAL) or why in CALLER_AT_ONCE or why.startswith(ANSWERED_HOLD):
                    return why
                if why == JOBS_RUN:
                    named = jobs_named(terminal.screen(row["location"]))
                    return f"background work runs ({named or 'named in its footer'}), and the calling chat is " \
                           "not stopped while it does"
                if why != last:
                    log(f"{row['name']}: not now, {why}; it is checked again when its turn ends")
                    last = why
            time.sleep(POLL if polling else min(0.5, POLL))
        return why

    def caller_after(self, name, default):
        """The force or hard-interrupt point, in seconds from the start of the caller's wait. 0 means at once,
        so only a missing value takes the default."""
        value = getattr(self.options, name, None)
        return (default if value is None else float(value)) * 60

    def streaming_only(self, row):
        """True when the one thing stopping the caller is its own streaming turn, so a hard interrupt may
        cut it. False for every other held-reason, even one hidden behind the busy footer: a dialog, text in
        the box, an unsent draft, unreleased background work, a changed process or tab, or a non-shell
        terminal. The reasons here are why_not_safe's, re-checked from the same primitives, so a hard
        interrupt never lands on anything but the stream.

        The chat listing must say the caller is busy too, because the screen alone can mislead. A caller
        idle in the listing can still show "esc to interrupt" just above its box, quoted in its own last
        reply, and Esc must never go into an idle box.
        """
        now = self.row_now(row)
        if not now or now.get("pid") != row["pid"] or now.get("status") != "busy":
            return False
        if row["kind"] == "background" or self.needs_its_shell(row):
            return False
        if self.where_now(row) != row["location"]:
            return False
        screen = terminal.screen(row["location"]) or ""
        if not screen.strip():
            return False
        lines = tail(screen, 14)
        box = box_start(lines)
        live = "\n".join(lines[box:]) if box is not None else "\n".join(lines)
        if EXIT_DIALOG in live or DIALOG.search(live):
            return False
        footer = "\n".join(tail(screen, 3))
        if DRAFT.search(footer) or input_text(screen):
            return False
        if JOBS.search(footer) and not (row["jobs_may_stop"] and not self.unknown_work(row, screen)):
            return False
        # Claude Code 2.1 shows "esc to interrupt" under the input box, and older versions showed it in a
        # spinner line above it. So the check reads the bottom 14 lines, as screen_state does. Those lines can
        # also hold the end of the last reply, so the listing's busy status is checked above.
        return "esc to interrupt" in "\n".join(lines)

    def hard_interrupt(self, row):
        """Last resort: the caller is still streaming its own turn and that stream is the only thing left
        stopping it. Press Esc to end the turn, discarding its in-flight work, then stop it the normal way,
        so type_exit's commit gate still runs.

        A chat may stay busy for a moment after Esc, so it is watched for up to SETTLE seconds before it is
        judged. Returns (tried_stop, why): (True, stop_now's result) when the stop ran, else (False, the hold
        reason), which the caller's wait goes on with. The notification fires whenever Esc was sent, since
        the in-flight turn is thrown away whatever follows.
        """
        log(f"{row['name']}: still streaming past the hard-interrupt point; Esc ends its turn so it can stop")
        if terminal.press(row["location"], "esc"):
            self.hard_interrupt_notify(row)
        lag_end = time.time() + SETTLE
        while self.caller_why(row) == "busy" and time.time() < lag_end:
            time.sleep(min(0.5, POLL))
        why = self.settle(row, forcing=True)
        if why is None:
            why = self.save_and_check(row)
            why = KEPT if why is None and self.kept(row) else why
        if why is not None:
            log(f"{row['name']}: not safe after Esc, {why}; the wait goes on")
            return False, why
        return True, self.stop_now(row)

    def hard_interrupt_notify(self, row):
        """Tell the user a hard interrupt discarded the caller's in-flight turn to restart it, once per run.
        A notification only, never a line typed into the box: alert_not_back's tab line would land in the
        caller's own live box, so it is not reused here. Shares restart.alert, the run's one notification switch.
        """
        if row.get("hard_notified") or self.values.get(f"{PART}.alert") != "on":
            return
        row["hard_notified"] = True
        if terminal.notify(ALERT_TITLE, text("hard_interrupt_alert.md", name=row["name"])):
            log(f"{row['name']}: hard-interrupt notification shown")

    def held_alert(self, row):
        """Tell the user the calling chat ends HELD. Nobody reads the report while waiting on the restart, so
        a silent hold looks like a restart that never happened. Shares restart.alert. Besides the notification,
        held_line.md goes into the chat's box, so the chat reads the held notice now and tells the user, but only
        into an empty box of an idle chat, as type_held_line checks.
        """
        if self.values.get(f"{PART}.alert") != "on":
            return
        if terminal.notify(ALERT_TITLE, text("held_alert.md", name=row["name"], verb=self.verb)):
            log(f"{row['name']}: HELD notification shown")
        self.type_held_line(row)

    def type_held_line(self, row):
        """Type held_line.md into the chat's box and send it. The chat is still up, so the line goes in only when
        one look shows the box drawn and empty with the chat idle, and Return follows only when a second look
        shows the box holding just the line, with no dialog and no turn running. When the box ends with the line
        but holds more, the line is taken back. Else nothing more is typed. Each skip is logged."""
        if row["kind"] != "interactive":
            log(f"{row['name']}: held line not typed, the chat has no terminal")
            return
        screen = terminal.screen(row["location"]) or ""
        if box_start(tail(screen)) is None or screen_state(screen) not in ("idle", "jobs") or input_text(screen):
            log(f"{row['name']}: held line not typed, the box is not drawn and empty with the chat idle")
            return
        line = text("held_line.md")
        if not terminal.type_into(row["location"], line, enter=False):
            log(f"{row['name']}: held line not typed, the terminal took no text")
            return
        box = self.box(row, line).replace(" ", "")
        screen = terminal.screen(row["location"]) or ""
        drawn, state, wanted = box_start(tail(screen)) is not None, screen_state(screen), line.replace(" ", "")
        if drawn and state not in ("dialog", "exit-dialog", "busy") and box == wanted:
            terminal.press(row["location"], "enter")
            log(f"{row['name']}: held line sent")
        elif drawn and state not in ("dialog", "exit-dialog") and box.endswith(wanted):
            for _ in line:
                terminal.press(row["location"], "backspace")
            log(f"{row['name']}: held line taken back, the box changed before Return")
        else:
            log(f"{row['name']}: held line typed but not sent, the screen changed before Return")

    def due(self):
        """Whether the due work check started this run (--due). Namespaces built by other callers may lack it."""
        return bool(getattr(self.options, "due", False))

    def not_ordered(self):
        """Whether nobody ordered this round. Namespaces built by other callers may lack the option. A check's run
        (--due) is never ordered."""
        return bool(getattr(self.options, "not_ordered", False)) or self.due()

    def held_notice(self, row, why):
        """Tell the calling chat why it was not stopped, so it can tell the user. A caller held while it is
        stopped gets it in every round. When plan() left the caller, go() calls it only in a round nobody ordered.

        A chat notice that hub's hooks deliver, not a line typed into its live box. It is also sent when the
        chat's reply ends while mail.at_stop runs. A notice that can not be written is logged, and the run goes on.
        """
        line = text("held_notice.md", name=row["name"], verb=self.verb, why=why, report=self.path("report.md"))
        mark = chat_notices.AT_STOP if self.values.get(AT_STOP_FLAG) == "on" else None
        try:
            chat_notices.leave(row["session"], line, mark=mark)
            log(f"{row['name']}: held notice left")
        except OSError as error:
            log(f"{row['name']}: held notice not written, {error!r}")

    def kept(self, row):
        """Whether the box still holds the text that a /exit check already found real."""
        return bool(row.get("kept_text")) and (row.get("box_text") or [None])[0] == row["kept_text"]

    def caller_why(self, row):
        why = self.newer_than_ready(row) or self.why_not_safe(row)
        return KEPT if why in (None, TYPED) and self.kept(row) else why

    def newer_than_ready(self, row):
        """In a check's run (--due), why the calling chat is held when the user prompted it or it answered hold
        after the ready the plan counted, else None. Only the user's own prompt counts, since the calling chat gets
        replies of other chats while the run goes on."""
        if not self.due() or not row.get("answered_at"):
            return None
        answer = restart_answers.stored(restart_answers.read_if_good).get(row["session"]) or {}
        if answer.get("answer") == "hold" and (restart_answers.number(answer.get("time")) or 0) > row["answered_at"]:
            return answered_hold(answer)
        prompted = restart_answers.number((sessions.record(row["session"]) or {}).get("user_prompted"))
        return USER_TYPED if prompted is not None and prompted > row["answered_at"] else None

    def settle(self, row, forcing=False):
        """None when the calling chat stays safe for SETTLE seconds after a turn end, else why not now.

        Another Stop hook can wake a chat right after its turn ends, so one
        look is not enough. Text that stays may be a grey suggestion, so the
        look goes on until the STILL check has run. With forcing on (past
        force_after), the first clean boundary is taken at once, without the
        SETTLE hold; a held-reason still returns and holds the chat as before.
        """
        start = time.time()
        while True:
            why = self.caller_why(row)
            if why not in (None, TYPED):
                return why
            if forcing and why is None:
                return None
            if why is None and time.time() - start >= SETTLE:
                return None
            if time.time() - start >= SETTLE + STILL + 1:
                return why
            time.sleep(min(0.5, POLL))


def detach(log_file):
    """Fork twice into a new session, so the run outlives the chat that started it."""
    if os.fork():
        os._exit(0)
    os.setsid()
    if os.fork():
        os._exit(0)
    descriptor = os.open(log_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(descriptor, 1)
    os.dup2(descriptor, 2)
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)


def running_now():
    """The pid of the restart or shutdown that runs now, or None. A run that waits for its calling chat has let its
    lock go, so that a second run may start, but it still runs, and a resume or a close must not start a second
    copy of a chat it will bring back."""
    return lock_holder() or waiting_run()


def lock_holder():
    """The pid of the run that holds the lock, or None.

    A run that was killed leaves its lock behind, and another program can get its pid later. So the run writes its
    start time to lock-start, and a process with another start time is not the run. A lock without one, from an
    older hub, counts as long as its pid runs.
    """
    lock = files.state_path(os.path.join(FOLDER, "lock"))
    pid = (files.read_text(lock) or "").strip()
    if not pid.isdigit():
        return None
    wrote = files.read_json(lock + "-start")
    started = wrote.get("start") if isinstance(wrote, dict) and wrote.get("pid") == int(pid) else None
    return int(pid) if same_run(int(pid), started) else None


def waiting_run():
    """The pid of a run that waits for its calling chat after it let its lock go, or None. A mark whose run has
    ended is removed."""
    folder = files.state_path(WAITING)
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    for name in (name for name in names if name.endswith(".json")):  # not a mark that is still being written
        mark = restart_answers.read_if_good(os.path.join(folder, name))
        pid = mark.get("pid") if isinstance(mark, dict) else None
        if isinstance(pid, int) and not isinstance(pid, bool) and same_run(pid, mark.get("start")):
            return pid
        remove(os.path.join(folder, name))
    return None


same_run = restart_answers.same_run


def own_start():
    return (sessions.process_info(os.getpid()) or {}).get("start")


def waiting_path(pid):
    return files.state_path(os.path.join(WAITING, f"{pid}.json"))


def take_lock(folder):
    """The open lock file, held with flock, or None when another restart, shutdown or reload runs.

    The lock file stays, and it holds the pid of the run only while that run holds the flock. A run of an older hub
    takes no flock, so running_now still asks its pid. The flock goes with the last process that holds the file,
    which is the detached run after its forks."""
    descriptor = os.open(os.path.join(folder, "lock"), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        other = lock_holder()  # not waiting_run(), since a run that waits for its calling chat lets a second one in
        held = bool(other and other != os.getpid())
    except BlockingIOError:
        other, held = running_now(), True
    if not held:
        return descriptor
    os.close(descriptor)
    print(f"Another restart is running{f' (pid {other})' if other else ''}, so nothing was done.", file=sys.stderr)
    return None


def hold_lock(descriptor, verb):
    """Write the pid of the detached run into the lock it holds, and its start time to lock-start."""
    lock = files.state_path(os.path.join(FOLDER, "lock"))
    files.write_json(lock + "-start", {"pid": os.getpid(), "verb": verb, "start": own_start()})
    os.ftruncate(descriptor, 0)
    os.pwrite(descriptor, str(os.getpid()).encode(), 0)


def release_lock(descriptor):
    """Empty the lock and let it go, so the next run may take it at once."""
    try:
        os.ftruncate(descriptor, 0)
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


def outcome_of(row, due=False):
    """What a run did to a chat it selected, for the chat's record. The outcome is RESTARTED, HELD, or BY_HAND for a
    reason no later run can get past. None for a chat the run left out and one it never reached. The calling chat
    gets one only from a check's run (due) that selected it, so the due check reads its holds as a topic chat's."""
    caller_left = row["caller"] and (not due or row["why"] in CALLER_CHOSE)
    if caller_left or row["why"] == NOT_SELECTED or "ended" not in row:
        return None
    why = row["held"] or ""
    outcome = "BY_HAND" if isinstance(why, ByHand) else "HELD" if why else "RESTARTED"
    return {"outcome": outcome, "why": why, "at": row["ended"], "until_prompt": isinstance(why, UntilPrompt)}


def record_outcomes(rows, due=False):
    """Write each outcome to the chat's record, so the due check knows what the last run did. A chat with no record
    gets none, since sessions.update writes only a record that exists."""
    for row in rows:
        if (outcome := outcome_of(row, due)) is None:
            continue
        try:
            sessions.update(row["session"], restart=outcome)
        except OSError as error:
            log(f"{row['name']}: the outcome was not written, {error!r}")


def run(options, values, rows):
    folder = files.state_path(FOLDER)
    os.makedirs(folder, exist_ok=True)
    lock = take_lock(folder)
    if lock is None:
        return 1
    # The plan has read the answers. They are used up now, so a run that is cut off leaves none for the next one.
    picked = picked_sessions(options, rows)
    # An answer given after the plan began, such as a hold that came while it read the chats, stays for the run
    clear_answers(picked, min((row["planned_at"] for row in rows if "planned_at" in row), default=None))
    shutdown, due = getattr(options, "shutdown", False), getattr(options, "due", False)
    run_folder = os.path.join(folder, f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
                                      f"{'-shutdown' if shutdown else ''}{'-due' if due else ''}")
    os.makedirs(run_folder)
    log_file = os.path.join(run_folder, "restart.log")
    print(f"The {'shutdown' if shutdown else 'restart'} runs on its own now. Log: {log_file}  "
          f"Report: {os.path.join(run_folder, 'report.md')}", flush=True)
    detach(log_file)
    hold_lock(lock, options.verb)
    if shutil.which("caffeinate"):  # keeps a Mac awake until this run ends
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    restart = Run(options, run_folder, values)
    restart.lock = lock
    callers = [row["session"] for row in rows if row["caller"] and row["action"] in TO_DO]
    try:
        # Each chat may be waited on for the full wait, so the mark lasts that long at most.
        for session in callers:
            mark_pending(session, restart.started)
        print_plan(rows, options)
        restart.go(rows)
    except Exception as error:  # the report and result must still be written
        log(f"error: {error!r}")
        restart.problems.append(f"error {type(error).__name__}")
        restart.finish(rows)
    finally:
        for session in callers:
            clear_pending(session)
        if not shutdown:
            record_outcomes(rows, due)
        clear_answers(picked, restart.started)  # an answer given while the run went on is kept for the next one
        use_up_readies_taken_in([row for row in rows if not restart.results.get(restart.key(row), "").startswith("HELD")])
        restart.let_lock_go()
        remove(waiting_path(os.getpid()))
        log("done")
        # Written last, after the lock is free, so a caller waiting for this file can start the next restart at once.
        files.write_json(restart.path("result.json"), {"results": restart.results})
    outcomes = [(row, (outcome_of(row, due) or {}).get("outcome")) for row in rows]
    stopped_none = not any(outcome == "RESTARTED" for row, outcome in outcomes)
    # A held calling chat got a notice that points at the report and the exit dialog's screen, so they stay
    caller_held = any(row["caller"] and outcome in ("HELD", "BY_HAND") for row, outcome in outcomes)
    if due and not restart.problems and stopped_none and not caller_held:
        shutil.rmtree(run_folder, ignore_errors=True)  # a check's run that stopped no chat leaves no folder behind
    return 0


def reload_rows(options, values, listed):
    """The chats a reload looks at: every usable chat of the listing but the coordinator, the calling chat, a chat
    another run waits to stop and the chats --only leaves out, each with what why_not_safe reads."""
    planned_at = time.time()
    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
    caller = options.caller or own_session()
    only = names(options.only)
    kinds = kinds_for(values.get(f"{PART}.terminal"))
    server = os.environ.get("HUB_TMUX_SERVER") or None
    chats = [(row, record_of(row)) for row in idle_chats.candidates(listed, mail.coordinator_name(flags),
                                                                   mail.coordinator_sessions(flags, listed))
             if row["sessionId"] != caller and (not only or selected(row["name"], only))]
    chats = [(row, data) for row, data in chats if not (data or {}).get("coordinator")
             and not restart_answers.waits_to_stop(row["sessionId"])]
    # (location, whether every terminal answered the look), as plan() reads it, so reload_chat holds a chat whose
    # terminal did not answer instead of leaving it to a reload by hand
    looks = [terminal.find(data, server, kinds) if data and row.get("kind") != "background" else (None, True)
             for row, data in chats]
    return [{"name": row["name"], "session": row["sessionId"], "pid": row["pid"],
             "kind": "background" if row.get("kind") == "background" else "interactive",
             "status": row.get("status"), "caller": False, "cwd": row.get("cwd"), "flags": [],
             "location": location, "terminal_answered": answered,
             "tty": (data or {}).get("tty", ""), "jobs_may_stop": False, "answered_at": None,
             "planned_at": planned_at, "record": data}
            for (row, data), (location, answered) in zip(chats, looks)]


def record_of(row):
    """The chat's record, or None when it has none or the record is of an earlier process of its session."""
    data = sessions.record(row["sessionId"])
    return data if data and data.get("pid") == row.get("pid") else None


def reload_run(options):
    """Type /reload-plugins into each chat --only names that is safe, and record each outcome for the due work."""
    values = flag_values(os.getcwd())
    if values[PART] != "on":
        print("The restart part is off. Say \"turn on restart\" to turn it on.", file=sys.stderr)
        return 1
    if options.only is not None and not names(options.only):
        print("--only names no chat, and without a name it would mean every chat. Nothing was done.", file=sys.stderr)
        return 1
    version = newest.installed_version()
    if version is None:
        # A copy outside the plugin cache has no installed version, and an outcome without one would start again.
        print("Claude Code has no hub installed beside this copy, so there is nothing to reload.", file=sys.stderr)
        return 1
    listed = fresh_listing()
    if listed is None:
        print("The chat listing (claude agents --json) kept failing, so hub can not tell which chats run. Nothing was "
              "done. Try again.", file=sys.stderr)
        return 1
    folder = files.state_path(FOLDER)
    os.makedirs(folder, exist_ok=True)
    lock = take_lock(folder)
    if lock is None:
        return 1
    due = load_due_restart()
    run_folder = os.path.join(folder, "reload", f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}")
    os.makedirs(run_folder)
    log_file = os.path.join(run_folder, "restart.log")
    print(f"The reload runs on its own now. Log: {log_file}", flush=True)
    detach(log_file)
    hold_lock(lock, options.verb)
    reload = Run(options, run_folder, values)
    try:
        reload.rows = reload_rows(options, values, listed)
        for row in reload.rows:
            outcome, why = reload.reload_chat(row, due)
            log(f"{row['name']}: {outcome}" + (f", {why}" if why else ""))
            result = {"version": version, "outcome": outcome, "why": why, "at": time.time(),
                      "until_prompt": isinstance(why, UntilPrompt)}
            reload.results[reload.key(row)] = result
            if row["record"] is not None:
                sessions.update(row["session"], reload=result)
    except Exception as error:  # the result must still be written
        log(f"error: {error!r}")
        reload.problems.append(f"error {type(error).__name__}")
    finally:
        release_lock(lock)
        log("done")
        files.write_json(reload.path("result.json"), {"results": reload.results})
    if not reload.problems and not any(row.get("sent") or row.get("kept_text") for row in reload.rows):
        shutil.rmtree(run_folder, ignore_errors=True)  # a run that typed nothing leaves no folder behind
    return 0


# what the step's doctor says

def doctor_lines(values):
    """[(level, text)]: what a restart would do now, then how the newest run went."""
    rows, problem = sessions.run_listing()  # uncached and unlogged, so the doctor leaves the hooks' log alone
    if problem:
        return [("warning", f"the chat listing (claude agents --json) failed, {problem}, so a restart would "
                            f"find no chat to stop.")]
    options = argparse.Namespace(verb="plan", only=None, skip=None, caller=None, leave_caller=False)
    planned = plan(options, values, rows)
    back = [f"{row['name']} ({row['terminal']})" for row in planned if row["action"] == "restart"]
    left = [f"{row['name']}, because {row['why']}" for row in planned if row["action"] == "leave"]
    if not planned:
        found = [("note", "the chat listing works, and no chat runs now.")]
    else:
        line = "the chat listing works. A restart now could bring back " + (", ".join(back) or "no chat") + "."
        unasked = [row["name"] for row in planned if row["action"] == "restart" and row.get("unasked")]
        if unasked:
            line += f" {', '.join(unasked)} {'is' if len(unasked) == 1 else 'are'} idle with nothing to lose and " \
                    f"would not be asked."
        if len(back) > len(unasked) and values.get(f"{PART}.ask_first") == "on":
            line += " Each other one is asked first." if unasked else " Each one is asked first."
        line += "".join(f" It leaves {why}." for why in left)
        found = [("note", line)]
    return found + refused_lines(rows) + last_run_lines(rows)


def refused_lines(rows):
    """One note that counts and names the running chats whose refused ready still stands, of any kind."""
    standing = restart_answers.standing_refusals()
    named = sorted({row.get("name") or str(row["sessionId"])[:8] for row in rows
                    if isinstance(row, dict) and row.get("pid") and row.get("sessionId") in standing})
    if not named:
        return []
    many = len(named) > 1
    return [("note", f"{len(named)} running {'chats keep' if many else 'chat keeps'} a ready that auto mode refused, "
                     f"which counts as a no until the user types in {'them' if many else 'it'} or a ready of "
                     f"{'their' if many else 'its'} own goes through: "
                     f"{', '.join(named)}.")]


def running_verb():
    """The verb that the run holding the lock wrote to lock-start, or None for a lock of an older hub."""
    wrote = files.read_json(files.state_path(os.path.join(FOLDER, "lock")) + "-start")
    return wrote.get("verb") if isinstance(wrote, dict) else None


def left_nobody_down(path):
    """A run the check started that ended with no chat NOT BACK. The doctor leaves it out, so a NOT BACK of an
    earlier run still shows. A check's run with a NOT BACK still shows, since its alarm may cut off the resume command."""
    if not path.endswith("-due"):
        return False
    try:
        ended = files.read_json(os.path.join(path, "result.json"))
    except ValueError:
        return False
    results = ended.get("results") if isinstance(ended, dict) else None
    return isinstance(results, dict) and not any(
        isinstance(line, str) and "NOT BACK" in line for line in results.values())


def last_run_lines(rows):
    """The doctor's line about the run that runs now, or else the last run that left_nobody_down does not skip."""
    folder = files.state_path(FOLDER)
    pid = running_now()
    if pid and running_verb() == "reload":  # its folder is under reload/, so the newest restart folder is not its own
        return [("note", f"a reload runs now (pid {pid}), so a restart started now would end at once.")]
    run_folders = [name for name in sorted(os.listdir(folder)) if name[:1].isdigit()] if os.path.isdir(folder) else []
    if pid and run_folders:
        newest = os.path.join(folder, run_folders[-1])
        kind = "shutdown" if newest.endswith("-shutdown") else "restart"
        return [("note", f"a {kind} runs now (pid {pid}). Its report goes to {os.path.join(newest, 'report.md')}.")]
    shown = [name for name in run_folders if not left_nobody_down(os.path.join(folder, name))]
    if not shown:
        return []
    newest = os.path.join(folder, shown[-1])
    kind = "shutdown" if newest.endswith("-shutdown") else "restart"
    if kind == "shutdown":  # a shutdown leaves its chats down on purpose
        ended = "ended" if os.path.exists(os.path.join(newest, "result.json")) else "was cut off before its end"
        return [("note", f"the last shutdown {ended}. Its report is {os.path.join(newest, 'report.md')}.")]
    running = [row for row in rows if isinstance(row, dict) and runs(row.get("pid"))]
    live = {row.get("name") for row in running} | {
        f"{row.get('name')}-{str(row.get('sessionId'))[:8]}" for row in running}  # as Run.key names a double
    stopped = files.read_json(os.path.join(newest, "stopped.json"))
    down = sorted(name for name in stopped if name not in live) if isinstance(stopped, dict) else []
    if down:
        return [("warning", f"the restart in {newest} stopped {', '.join(down)} and did not bring "
                            f"{'it' if len(down) == 1 else 'them'} back. The "
                            f"{'command that resumes it is' if len(down) == 1 else 'commands that resume them are'} "
                            f"in {os.path.join(newest, 'stopped.json')}.")]
    if not os.path.exists(os.path.join(newest, "result.json")):
        return [("note", f"the last restart was cut off before its end, but every chat it stopped runs again. "
                         f"Its log is {os.path.join(newest, 'restart.log')}.")]
    return [("note", f"the last restart ended. Its report is {os.path.join(newest, 'report.md')}.")]


def answer(options):
    """A chat's own ready or hold. No chat answers for another, and a ready needs the chat it runs in."""
    own = own_session()
    if options.session and own and options.session != own:
        print(f"A chat answers only for itself, and {options.session} is another chat. Nothing was stored.",
              file=sys.stderr)
        return 1
    if options.verb == "ready" and own is None:
        print("hub can not find the chat this runs in. Only a chat itself can answer ready, so nothing was stored.",
              file=sys.stderr)
        return 1
    session = options.session or own
    path = restart_answers.path_for(session)
    if path is None:
        print("hub can not tell which chat runs this. Add --session.", file=sys.stderr)
        return 1
    try:
        jobs = running_jobs(session)  # kept, so a job the chat starts later is not covered by this answer
    except Exception:  # noqa: BLE001 - a task list that can not be read must not stop the answer
        jobs = None
    # The work the footer counts now, so the run holds the chat only when more starts after this answer
    footer = own_footer_jobs(session) if options.verb == "ready" else None
    # After the job lookup, so the time is when the answer is stored. A run whose plan began during the lookup
    # did not read this answer, and it keeps an answer given after its plan began.
    now = time.time()
    wanted = getattr(options, "until", None)  # only hold takes --until
    until = None if wanted is None else next_time_of_day(wanted, now)
    if wanted is not None and until is None:
        print(f"hub reads --until as a time of day, such as 18:00, and {wanted} is not one. Nothing was stored.",
              file=sys.stderr)
        return 1
    if options.verb == "ready":
        data = {"answer": "ready", "for": options.kind, "jobs_may_stop": options.jobs_may_stop, "jobs": jobs,
                "footer_jobs": footer, "time": now}
    else:
        data = {"answer": "hold", "why": " ".join(options.why).strip(), "jobs": jobs, "time": now} | \
            ({"until": until} if until is not None else {})
    files.write_json(path, data)
    if options.verb == "hold":
        # The next rounds ask it too, until its --until time, or for HOLD_COUNTS seconds without one
        sessions.update(session, held_at=data["time"], held_until=until)
    refusals = (sessions.record(session) or {}).get("ready_refused")
    if options.verb == "ready" and isinstance(refusals, dict) and options.kind in refusals:
        # This ready went through, so the refusal before it no longer stands, also once a run used the ready up.
        sessions.update(session, ready_refused={kind: at for kind, at in refusals.items() if kind != options.kind})
    print(f"Answered {options.verb}" + (f" for a {options.kind}." if options.verb == "ready" else "."))
    return 0


def parser():
    top = argparse.ArgumentParser(prog="restart.py", description=__doc__.splitlines()[0])
    verbs = top.add_subparsers(dest="verb", required=True)
    for verb in ("plan", "run", "shutdown"):
        each = verbs.add_parser(verb)
        each.add_argument("--only")
        each.add_argument("--skip")
        upgrade = each.add_mutually_exclusive_group()
        upgrade.add_argument("--upgrade", action="store_true")
        if verb in ("plan", "run"):
            upgrade.add_argument("--no-upgrade", action="store_true")
        each.add_argument("--auto", action="store_true")
        if verb == "plan":
            each.add_argument("--shutdown", action="store_true")
        if verb == "run":  # the due work check's run, whose folder goes when it stopped no chat
            each.add_argument("--due", action="store_true")
        each.add_argument("--caller")
        each.add_argument("--leave-caller", action="store_true")
        # Nobody ordered this round, such as one the coordinator starts after a note from hub: the run never
        # presses Esc to end a turn in the calling chat, and a notice says why when it is held
        each.add_argument("--not-ordered", dest="not_ordered", action="store_true")
        each.add_argument("--json", action="store_true")
        each.add_argument("--wait", type=float)
        each.add_argument("--force-after", dest="force_after", type=float)
        each.add_argument("--hard-interrupt-after", dest="hard_interrupt_after", type=float)
        if verb in ("plan", "run"):
            each.add_argument("--no-gap-steps", action="store_true")
            for key in SWITCH:  # checked by check_switch before anything else runs
                each.add_argument(f"--{key}")
    ready = verbs.add_parser("ready")
    ready.add_argument("--jobs-may-stop", action="store_true")
    ready.add_argument("--for", dest="kind", choices=("restart", "shutdown"), default="restart")
    ready.add_argument("--session")
    hold = verbs.add_parser("hold")
    hold.add_argument("why", nargs="+")
    hold.add_argument("--until")
    hold.add_argument("--session")
    reload = verbs.add_parser("reload")
    reload.add_argument("--only")
    reload.add_argument("--caller")
    return top


def main(argv):
    options = parser().parse_args(argv)
    if options.verb in ("ready", "hold"):
        return answer(options)
    if options.verb == "reload":
        return reload_run(options)
    options.shutdown = options.verb == "shutdown" or getattr(options, "shutdown", False)
    no_upgrade = getattr(options, "no_upgrade", False)
    if options.shutdown and (options.upgrade or no_upgrade or options.auto):
        flag = "--upgrade" if options.upgrade else "--no-upgrade" if no_upgrade else "--auto"
        print(f"A shutdown resumes no chat, so it takes no {flag}. Nothing was done.", file=sys.stderr)
        return 1
    refused = check_switch(options)  # before the plan, so a bad value never reaches a chat or a resume line
    if refused:
        print(refused, file=sys.stderr)
        return 1
    values = flag_values(os.getcwd())
    if values[PART] != "on":
        print("The restart part is off. Say \"turn on restart\" to turn it on.", file=sys.stderr)
        return 1
    if options.upgrade and values[f"{PART}.upgrade"] != "on":
        print("Upgrades are off for restarts. Say \"turn on restart.upgrade\" to allow them.", file=sys.stderr)
        return 1
    # While restart.upgrade is on, a restart upgrades by default, and --no-upgrade skips it for one run.
    # With --only or --skip some chats stay up on the old version, so only --upgrade upgrades then.
    by_default = not options.shutdown and values[f"{PART}.upgrade"] == "on" and not no_upgrade
    options.upgrade_skipped = by_default and not options.upgrade and bool(options.only or options.skip)
    options.upgrade = options.upgrade or (by_default and not options.upgrade_skipped)
    if options.wait is None:
        options.wait = float(values.get(f"{PART}.wait_minutes") or 10)
    # 0 is a real value (at once), so only a missing one takes the default
    for option, default in (("force_after", 2), ("hard_interrupt_after", 10)):
        if getattr(options, option, None) is None:
            configured = values.get(f"{PART}.{option}_minutes")
            setattr(options, option, float(default if configured is None else configured))
    if options.only is not None and not names(options.only):
        print("--only names no chat, and without a name it would mean every chat. Nothing was done.", file=sys.stderr)
        return 1
    listed = fresh_listing()
    if listed is None:
        print("The chat listing (claude agents --json) kept failing, so hub can not tell which chats run. Nothing was "
              "done. Try again.", file=sys.stderr)
        return 1
    rows = plan(options, values, listed)
    unknown = [name for name in names(options.only) + names(options.skip)
               if not selected(name, [row["name"] for row in rows])]
    if unknown:
        print(f"No chat has the name {', '.join(unknown)}, given to --only or --skip. Nothing was done. "
              f"The chats are {', '.join(row['name'] for row in rows) or 'none'}.", file=sys.stderr)
        return 1
    if options.verb == "plan":
        if options.json:
            print(json.dumps([{**row, "flags": without_json(row["flags"])} for row in rows], indent=1))
        else:
            print_plan(rows, options)
        return 0
    return run(options, values, rows)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""The texts for restart's extras and gap steps.

The restart extras PR adds pop-up capture, an alert when the calling chat ends
NOT BACK, a progress file and the list of processes that ended chats left
running, which runs only behind an exact allow rule. The gap steps PR runs
approved steps while the calling chat is down, keeps the chat down when a step
leaves a process, and reminds the chat a step waits for. These scenarios pin
what each line tells the user or the chat, so the words can be reviewed before
the logic.
"""
import os
import re
import sys

from conftest import DASH, PLUGIN
from steps import and_, given, then, when

sys.path.insert(0, os.path.join(PLUGIN, "lib"))
from hub import prompts  # noqa: E402

TEXT = os.path.join(PLUGIN, "parts", "restart", "text")
REPORT = "restart/20261206-061500/report.md"
LEFTOVERS = "leftovers.py list --dry-run"
RESUME = "claude --resume 00000000-0000-0000-0000-000000000002"
PROGRESS = "progress/notes.txt"
VALUES = {"name": "WEB", "report": REPORT, "path": "restart/20261206-061500/popups.txt", "command": LEFTOVERS,
          "code": 2, "time": "06:32", "ids": "redact, prune", "seconds": 300, "id": "redact",
          "why": "exit 1", "groups": "4120, 4188", "verb": "restarted"}
# Lines that end with a path or a command, so a period never sticks to what the user copies.
ENDS_WITH_VALUE = ("not_back_tab.md", "popups_saved.md", "gap_tab.md", "gap_not_back.md", "held_notice.md")
EXTRAS = {
    "not_back_alert.md": "WEB is NOT BACK. See the restart report.",
    "not_back_tab.md": f"WEB is NOT BACK. See {REPORT}",
    "held_alert.md": "WEB is HELD, not restarted. See the restart report.",
    "held_notice.md": ("WEB is HELD, not restarted, because exit 1. Tell the user in one line. The report is at "
                       f"{REPORT}"),
    "hard_interrupt_alert.md": "WEB would not go quiet, so its turn was interrupted to restart it.",
    "popups_saved.md": "Pop-ups and side notes seen before the stops are saved in restart/20261206-061500/popups.txt",
    "leftovers_heading.md": ("Processes that ended chats left running. Judge each one, and stop only what no task "
                             "still needs:"),
    "leftovers_skipped.md": (f"Leftover list skipped, no allow rule for {LEFTOVERS}. It runs once permissions.allow "
                             f"in settings.json holds exactly `Bash({LEFTOVERS})`."),
    "leftovers_failed.md": f"Leftover list failed with exit 2 for {LEFTOVERS}. The restart went on without it.",
    "progress_kept.md": f"Progress file left as it was, because {PROGRESS} holds something other than a restart "
                        "progress record.",
}
GAP = {
    "gap_tab.md": "WEB is down for gap steps until 06:32",
    "gap_plan.md": "After WEB stops, gap steps redact, prune run for up to 300 s before it comes back.",
    "gap_skipped.md": "Gap steps redact, prune for WEB are skipped, because gap steps are off for this run.",
    "gap_ok.md": "Gap step redact ok.",
    "gap_failed.md": "Gap step redact failed, exit 1.",
    "gap_not_back.md": ("NOT BACK, a gap step left processes running in process groups 4120, 4188. Check them, then "
                        f"resume it by hand: {RESUME}"),
    "gap_reminder.md": "Gap step redact waits for this chat to stop. Run hub-restart for it at a safe point.",
    "gap_refused.md": "Gap step redact will not run, because exit 1.",
}
FIELDS = {
    "not_back_alert.md": ["name"], "not_back_tab.md": ["name", "report"], "popups_saved.md": ["path"],
    "held_alert.md": ["name", "verb"], "held_notice.md": ["name", "verb", "why", "report"],
    "hard_interrupt_alert.md": ["name"],
    "leftovers_heading.md": [], "leftovers_skipped.md": ["command", "command"],
    "leftovers_failed.md": ["code", "command"], "progress_kept.md": ["path"], "gap_tab.md": ["name", "time"],
    "gap_plan.md": ["name", "ids", "seconds"], "gap_skipped.md": ["ids", "name"], "gap_ok.md": ["id"],
    "gap_failed.md": ["id", "why"], "gap_not_back.md": ["groups", "command"], "gap_reminder.md": ["id"],
    "gap_refused.md": ["id", "why"], "lost_sends.md": ["senders"],
    "private_left_open_one.md": [], "private_left_open_many.md": ["count"],
    "held_line.md": [], "exit_meets.md": ["items"], "resume_timer_passed.md": ["words"],
    "resume_timers_unread.md": [], "resume_caller.md": ["note", "timers", "report"],
    "resume_watches.md": ["watches"],
}
# The calling chat's own restart: the line typed into its box when it is held, the reason the exit dialog gives, a
# one-time reminder that came due while it was down, and the prompt it comes back to.
ITEMS = "a reminder \"check the frost\" at 05:00 and a /loop \"water plan\""
PASSED = "\"remind sam about the seed order\" at 17:00"
NOTE = "; its tab was closed"
TIMER = "\"check the CI of the garden page\" every 10 minutes"
# The report's line for private chats. hub's listing hides them, so no run stops or resumes one.
PRIVATE = {
    "private_left_open_one.md": ("1 private chat left open, because hub never stops or restarts a private chat. It "
                                 "ends when you close it."),
    "private_left_open_many.md": ("3 private chats left open, because hub never stops or restarts a private chat. "
                                  "Each ends when you close it."),
}
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")


def read(name):
    with open(os.path.join(TEXT, name), encoding="utf-8") as handle:
        return handle.read()


def fill(name, **values):
    """As restart.py's text() fills a line: one line, single spaces, values put in."""
    return " ".join(read(name).split()).format(**{**VALUES, **values})


# The timers line as the restart puts it into the caller's resume prompt, after a space.
TIMERS_LINE = " " + fill("resume_timers.md", timers=TIMER)


def reads_cleanly(name, line):
    ending = not line.endswith(".") if name in ENDS_WITH_VALUE else line.endswith((".", ":"))
    return "  " not in line and ".." not in line and ending


def test_a_restart_that_loses_the_calling_chat_tells_the_user_and_the_report_lists_what_was_left():
    with given("the alert, the tab line and the report lines for pop-ups, leftovers and the progress file"):
        lines = {name: read(name) for name in EXTRAS}
    with then("each is one line that fills in only what the logic knows"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with and_("the alert and the tab both say NOT BACK, and the tab names the report"):
        assert lines["not_back_alert.md"].startswith("{name} is NOT BACK.")
        assert lines["not_back_tab.md"].strip() == "{name} is NOT BACK. See {report}"
    with and_("the notice a held caller keeps names why, asks for one line to the user, and ends with the report"):
        assert lines["held_notice.md"].startswith("{name} is HELD, not {verb}, because {why}.")
        assert lines["held_notice.md"].strip().endswith("Tell the user in one line. The report is at {report}")
    with and_("a skipped leftover list names the exact allow rule it waits for"):
        assert "no allow rule for {command}." in lines["leftovers_skipped.md"]
        assert "holds exactly `Bash({command})`." in lines["leftovers_skipped.md"]
    with and_("a failed leftover list and a refused progress file do not stop the run"):
        assert "The restart went on without it." in lines["leftovers_failed.md"]
        assert lines["progress_kept.md"].startswith("Progress file left as it was,")
    with when("each is filled in"):
        filled = {name: fill(name, **({"path": PROGRESS} if name == "progress_kept.md" else {})) for name in EXTRAS}
    with then("each reads cleanly, and none puts a period after a path"):
        assert all(reads_cleanly(name, line) for name, line in filled.items())
    with and_("they read as the agreed lines"):
        assert filled == EXTRAS


def test_a_gap_step_runs_while_the_chat_is_down_and_one_that_leaves_a_process_keeps_it_down():
    with given("the tab, plan, report and reminder lines for gap steps"):
        lines = {name: read(name) for name in GAP}
    with then("each is one line that fills in only what the logic knows"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with and_("the tab says until when the chat is down, and the report says each step's result"):
        assert lines["gap_tab.md"].strip() == "{name} is down for gap steps until {time}"
        assert lines["gap_ok.md"].strip() == "Gap step {id} ok."
        assert lines["gap_failed.md"].startswith("Gap step {id} failed,")
    with and_("a step that leaves a process holds the chat NOT BACK with the groups and the resume command"):
        assert lines["gap_not_back.md"].startswith("NOT BACK, a gap step left processes running")
        assert lines["gap_not_back.md"].strip().endswith("resume it by hand: {command}")
    with and_("the reminder tells the waiting chat to run hub-restart at a safe point"):
        assert "Run hub-restart for it at a safe point." in lines["gap_reminder.md"]
    with when("each is filled in"):
        filled = {name: fill(name, command=RESUME) for name in GAP}
    with then("each reads cleanly, and none puts a period after the time or the command"):
        assert all(reads_cleanly(name, line) for name, line in filled.items())
    with and_("they read as the agreed lines"):
        assert filled == GAP


def test_the_report_says_how_many_private_chats_a_run_left_open_and_why():
    with given("the report's lines for one private chat and for several"):
        lines = {name: read(name) for name in PRIVATE}
    with then("each is one line that fills in only what the logic knows"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with when("each is filled in with 3 for several"):
        filled = {name: fill(name, count=3) for name in PRIVATE}
    with then("each reads cleanly and reads as the agreed line"):
        assert all(reads_cleanly(name, line) for name, line in filled.items())
        assert filled == PRIVATE


def test_a_chat_back_from_its_restart_hears_who_sent_it_a_message_that_was_lost():
    with given("the line a chat gets in its first turn after a restart that lost messages"):
        line = read("lost_sends.md")
    with then("it is one line that fills in only the senders"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == FIELDS["lost_sends.md"]
    with when("it is filled for two senders"):
        filled = fill("lost_sends.md", senders="GARDEN and SHED")
    with then("it names both and asks the chat to get each message again"):
        assert reads_cleanly("lost_sends.md", filled)
        assert filled == ("While this chat was down for its restart, GARDEN and SHED sent it a message that did not "
                          "arrive. Ask each to send it again.")


def no_empty_place(line):
    """Every value is put in, and no empty value left a double space, a lone period or a comma before a period."""
    return "{" not in line and "}" not in line and "  " not in line and ".." not in line and " ." not in line \
        and ",." not in line


def test_a_calling_chat_that_is_held_hears_why_and_one_that_comes_back_hears_a_passed_reminder_apart():
    with given("the held line, the exit dialog reason, the passed reminder line and the caller's resume prompt"):
        lines = {name: read(name) for name in ("held_line.md", "exit_meets.md", "resume_timer_passed.md",
                                                "resume_timers_unread.md", "resume_caller.md", "resume_watches.md")}
    with then("each is one line that fills in only what the logic knows"):
        for name, line in lines.items():
            assert line.endswith("\n") and "\n" not in line[:-1], name
            assert VALUE.findall(line) == FIELDS[name], name
    with and_("the held line opens as hub's own prompts do, so it never counts as the user's, and holds no digit"):
        held = " ".join(lines["held_line.md"].split())
        assert held == ("From hub-restart, not typed by the user: your restart was held, and the notice below says "
                        "why.")
        assert not prompts.typed(held)
        assert not re.search(r"\d", held)
    with when("the exit dialog reason is filled and given as why in the notice a held caller keeps"):
        why = fill("exit_meets.md", items=ITEMS)
        notice = fill("held_notice.md", why=why)
    with then("the reason is a lower-case part of a sentence that the notice ends with a period"):
        assert why == ("the exit dialog listed a reminder \"check the frost\" at 05:00 and a /loop \"water plan\", "
                       "which hub can not set again, so it pressed Esc")
        assert no_empty_place(notice) and reads_cleanly("held_notice.md", notice)
        assert notice.startswith(f"WEB is HELD, not restarted, because {why}. ")
    with when("a one-time reminder came due while the chat was down"):
        passed = fill("resume_timer_passed.md", words=PASSED)
    with then("it names the reminder and asks the chat to decide, not to set it again"):
        assert no_empty_place(passed) and reads_cleanly("resume_timer_passed.md", passed)
        assert passed == ("This one-time reminder came due while this chat was down, so decide whether it still "
                          "matters: \"remind sam about the seed order\" at 17:00.")
    with when("the exit dialog could not be read, so hub could not tell which timers stopped"):
        unread = fill("resume_timers_unread.md")
    with then("it says so and sends the chat to its own timer list"):
        assert no_empty_place(unread) and reads_cleanly("resume_timers_unread.md", unread)
        assert unread == ("The exit dialog could not be read, so check your timers with CronList and set again any "
                          "you still need.")
    with when("the chat had a watch, which a restart does not bring back either"):
        watches = fill("resume_watches.md", watches="`mcp__moon-rover__watch` with the input `{\"slug\": \"5eed\"}`")
    with then("it names the tool and its input, so the chat can make the same call again"):
        assert reads_cleanly("resume_watches.md", watches)
        assert watches == ("These watches did not come back, so start each one again: `mcp__moon-rover__watch` with "
                           "the input `{\"slug\": \"5eed\"}`.")
    with when("the caller's resume prompt is filled with a note and a lost timer"):
        full = fill("resume_caller.md", note=NOTE, timers=TIMERS_LINE)
    with then("it leaves no empty place and names the report"):
        assert no_empty_place(full) and reads_cleanly("resume_caller.md", full)
        assert full == (f"From hub-restart, not typed by the user: the restart run is done{NOTE}.{TIMERS_LINE} Read the "
                        f"report {REPORT}, check each chat it names, start again any waiter or watcher you had, then "
                        "carry on. If your last reply left a question open, ask it again now.")


def test_no_restart_extras_text_has_a_dash_a_private_path_or_a_chat_name():
    for name in FIELDS:
        line = read(name)
        with then(f"{name} has no em dash and no home or temp folder path, so a push of it passes the scan"):
            assert DASH not in line and not PRIVATE_PATH.search(line)
        with and_(f"{name} names no chat, so each chat name comes from the run"):
            assert "HUB" not in line and "SETUP" not in line

"""The text for the coordinator's resume-first check.

The resume-first PR adds the switch coordinator.resume_first. When the
coordinator starts a new work agent or a new chat before it looked for a
closed chat that owned the topic, the first such call in a user prompt is
refused once with this line and the closed chats. These scenarios pin what the
line tells Claude, so the words can be reviewed before the logic.
"""
import os
import re

from conftest import DASH, PLUGIN
from steps import and_, then, when

LINE = os.path.join(PLUGIN, "parts", "coordinator", "text", "resume_first_refusal.md")
STEP = "python3 -I hub_switch.py"
CHATS = "ORDERS (session 00000000-0000-0000-0000-000000000001, active 2 hours ago, folder shop, 3.1 MB)"
FILLED = ("This is a routing check, not a safety refusal. These closed chats may own this work: " + CHATS + ". If "
          f"one of them does, bring it back with `{STEP} chats resume <session>` and send it the work without asking "
          "the user. If none does, send the same call again unchanged and it runs. If the user's newest message names "
          "a step that runs out of time, take that step first, then send this call again. This check comes once per "
          "user prompt. The user can turn it off by saying \"turn off coordinator.resume_first\" or in /hub.")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def test_the_refusal_lists_the_closed_chats_and_says_how_to_go_on():
    with when("the resume-first refusal is read"):
        line = read(LINE)
    with then("it is one line that fills in the closed chats, the step and the switch"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == ["chats", "switch"]
        assert line.count("{{step}}") == 1
    with and_("it has no em dash and no home or temp folder path, so a push of it passes the scan"):
        assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("it says it is no safety refusal, so the coordinator may send the same call again"):
        assert "not a safety refusal" in line
        assert "send the same call again unchanged" in line
    with and_("it names the resume step and tells the coordinator not to ask the user first"):
        assert "chats resume <session>" in line and "without asking the user" in line
    with and_("it says how often it comes and how the user turns it off from the coordinator chat"):
        assert "once per user prompt" in line
        assert "\"turn off {switch}\"" in line and "/hub." in line and "/hub-flags" not in line
    with and_("filled in, it reads as the agreed line"):
        filled = line.strip().replace("{{step}}", STEP).format(chats=CHATS, switch="coordinator.resume_first")
        assert filled == FILLED


TIMED_LINE = os.path.join(PLUGIN, "parts", "coordinator", "text", "timed_step_first.md")


def test_the_timed_step_reminder_names_the_time_and_leaves_the_judgement_to_the_coordinator():
    with when("the reminder for a start during a timed step is read"):
        line = read(TIMED_LINE)
    with then("it is one line that fills in only the time phrase"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == ["words"]
    with and_("it has no em dash and no home or temp folder path"):
        assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("it leaves the judgement to the coordinator: the step goes first only if it really runs out of time"):
        assert "may name a step that runs out of time" in line and "If it does, take that step yourself first" in line
        assert "If it does not, such as a test timeout or a time in a report, go on as usual" in line

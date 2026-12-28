"""The texts for the relay input guard.

The relay input guard PR makes the dispatcher refuse a SendMessage or Agent
call in auto mode when a part changed its input, and reads this line as the
reason. These scenarios pin what the line tells Claude and what the README
says, so the words can be reviewed before the logic.
"""
import os
import re

from conftest import DASH, LIMITS_PAGE, PLUGIN
from steps import and_, given, then, when

LINE = os.path.join(PLUGIN, "parts", "core", "text", "kept_as_written_refusal.md")
FILLED = ("hub refused this call because its part chat_names changed the input. In auto mode, a SendMessage or "
          "Agent call with a changed input can end with no verdict, so the call did not run. Sending it again gets "
          "the same refusal. This holds until the part is turned off (the user can say \"turn off chat_names\" or "
          "open /hub) or the chat leaves auto mode.")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
LIMIT = ("- In auto mode, no part may change a message or an agent call, because auto mode may then give no "
         "verdict. If one does, hub refuses the call and names the part to turn off.")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def test_the_refusal_names_the_part_and_how_to_get_the_call_through():
    with when("the relay input guard's refusal is read"):
        line = read(LINE)
    with then("it is one line that fills in the part's name twice"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == ["part", "part"]
    with and_("it has no em dash and no home or temp folder path, so a push of it passes the scan"):
        assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("it points to the /hub menu, fits a send and an agent call alike, and does not tell Claude to resend"):
        assert "open /hub)" in line and "/hub-flags" not in line
        assert "nothing was sent" not in line and "send the call again" not in line
    with and_("filled in, it reads as the agreed line"):
        assert line.strip().format(part="chat_names") == FILLED


def test_the_limits_page_lists_the_auto_mode_limit_among_the_known_limits():
    with given("the known limits page the README links to"):
        page = read(LIMITS_PAGE)
    with when("the known limits are read"):
        limits = page.split("# Known limits", 1)[1].split("\n## ", 1)[0]
    with then("one of them says a part may not change a message or agent call in auto mode, and what hub does"):
        assert LIMIT in limits.split("\n")
        assert DASH not in LIMIT

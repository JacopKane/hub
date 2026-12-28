"""The text for the step jump reminder of context_budget.

A later PR adds the switch context_budget.step_jump. When one step adds far more tokens to a chat's or an agent's
context than a normal read, that chat or agent gets this line, with {who} filled with "agent" or "chat" and {added}
with the growth in thousands of tokens. Nothing reads it yet. This scenario pins what the line tells Claude, so the
words can be reviewed before the logic.
"""
import os
import re

from conftest import DASH, PLUGIN
from steps import and_, then, when

LINE = os.path.join(PLUGIN, "parts", "context_budget", "text", "step_jump.md")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
# A sentence that opens with a short label and a colon, such as "Note: text", which the writing rules refuse.
LABEL_COLON = re.compile(r"(?:^|[.!?] )[A-Za-z][A-Za-z ]{0,30}: ")
FILLED = ("This agent's context grew by 45k tokens in one step, and every later step reads them again. If you need "
          "only part of what came in, take only that part next time, such as a line range, a search or an agent's "
          "summary. If you need all of it, go on.")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def test_the_step_jump_line_names_the_growth_and_lets_a_chat_that_needs_it_all_go_on():
    with when("the step jump line is read"):
        line = read(LINE)
    with then("it is one line that fills in who grew and by how much"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == ["who", "added"]
    with and_("it has no em dash, no home or temp folder path and no label with a colon"):
        assert DASH not in line and not PRIVATE_PATH.search(line) and not LABEL_COLON.search(line)
    with and_("it says why a large step costs more, and how to take less next time"):
        assert "every later step reads them again" in line
        assert "such as a line range, a search or an agent's summary" in line
    with and_("it never asks to stop or hand back, so a chat that needs the whole read goes on"):
        assert line.rstrip("\n").endswith("If you need all of it, go on.")
        assert not re.search(r"\b(stop|hand back)\b", line, re.IGNORECASE)
    with and_("filled in for an agent, it reads as the agreed line"):
        assert line.strip().format(who="agent", added=45) == FILLED
    with and_("filled in for the main chat, it names the chat"):
        assert line.strip().format(who="chat", added=60).startswith("This chat's context grew by 60k tokens")

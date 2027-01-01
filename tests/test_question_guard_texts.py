"""The texts for the coordinator's question guard.

The question guard PR adds the switch coordinator.question_guard and reads
this line when it refuses a question dialog in another chat while the
coordinator is live. These scenarios pin what the line tells Claude and what
the README says, so the words can be reviewed before the logic.
"""
import os
import re

from conftest import DASH, FLAGS_PAGE, PLUGIN
from steps import and_, given, then, when

LINE = os.path.join(PLUGIN, "parts", "coordinator", "text", "question_guard.md")
NOTICE = os.path.join(PLUGIN, "parts", "coordinator", "text", "urgent_notice.md")
NOTICE_FILLED = "GARDEN sent an urgent message. LOBBY has a question open, so the message waits until you answer it."
FILLED = ("LOBBY is the coordinator and it is live, so questions to the user go through it. Do not open a dialog "
          "here. Send LOBBY the whole question with SendMessage, at address uds:lobby.sock. Include its context, "
          "the lines of code, every option with what it leads to, and your recommendation. If the user is waiting "
          "on it, start the first line with [urgent]. Keep working on what does not depend on the answer, then end "
          "your turn. The answer comes back as a message.")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
COORDINATOR_ROW = ("| coordinator | One chat you talk to, which forwards work and relays questions. It starts when "
                   "you name a chat HUB with /rename HUB. While it runs, other chats send their questions to it and "
                   "open no dialog of their own. Say \"turn off the question guard\" to stop that. When a chat sends "
                   "it an urgent message while it has a question open, your Mac shows a notification that names the "
                   "chat, on macOS only. Say \"turn off the urgent notice\" to stop that. An update turns "
                   "it on too, unless you had turned it off. When it asks you to merge, push or delete because of "
                   "a result such as passing checks, it names its check, or the question shows a \"Not checked\" "
                   "notice. When you type the name of a row that waits on you, such as \"deck order: swap it\", hub "
                   "records your answer and tells the coordinator which chat gets your words. A bare yes or ok never "
                   "picks a row, and a message from another chat or an agent never counts as yours. Reopen undoes a "
                   "wrong match, and defer puts a row off until a date or a time. Say \"turn off answer match\" to "
                   "stop that. While steps wait on each other, a reply after a change ends with one sentence for "
                   "each change, on what started, ended or can start now, and what needs you now. After you were "
                   "away, one line "
                   "counts the changes instead. Say \"show the map\" to see what comes next, and \"show all "
                   "steps\" to see every step. When a chat ends and leaves "
                   "steps on the roadmap, HUB asks you whether to resume it, drop the steps or keep them. Say "
                   "\"turn off the roadmap\" to stop only these lines. "
                   "Steps still wait, an early answer still does not count as a yes, and /hub board roadmap still "
                   "shows the drawing. "
                   "When no live chat owns the work, it brings back the closed chat that owned it instead "
                   "of starting a new one. That chat opens behind the tab you are looking at. When your newest message "
                   "seems to name a step that runs out of time, such as a sign-in that ends in a few minutes, each "
                   "new start reminds the coordinator to take that step itself first. When hub closes the "
                   "tab you are looking at, the view goes back to the coordinator. Say \"turn off return focus\" to "
                   "stop that. It does not leave a chat it started or gave work to sitting idle. It "
                   "gives that chat its next step, or closes it safely with chats dispose and tells you in one line, "
                   "without asking you first. A chat stays open when closing it would lose something that a later "
                   "chat could not continue, and chats keep records why for up to 12 hours. "
                   "Say \"turn off the idle sweep\" to stop "
                   "only the reminders about idle chats, and both commands still work. "
                   "Chats add and remove ledger lines with ledger append and ledger remove, which hold a lock, so two "
                   "chats that write at once never lose a line. A project's first line makes its ledger. While it "
                   "runs, a chat that sends one of its agents a new rule is reminded to add the rule to its section of "
                   "the ledger and pass it to its other running agents. Say \"turn off the rule broadcast\" to stop "
                   "that | on | \"turn off the coordinator\" |")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def table_rows(readme):
    flags = readme.split("## Feature flags", 1)[1].split("\n## ", 1)[0]
    return [line for line in flags.split("\n") if line.startswith("| ")]


def test_the_question_guard_line_sends_the_whole_question_to_the_coordinator():
    with when("the question guard's line is read"):
        line = read(LINE)
    with then("it is one line that fills the coordinator's name, its address and the urgent mark"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == ["name", "name", "address", "urgent"]
    with and_("it has no em dash and no home or temp folder path, so a push of it passes the scan"):
        assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("filled in, it reads as the agreed line"):
        assert line.strip().format(name="LOBBY", address="uds:lobby.sock", urgent="[urgent]") == FILLED


def test_the_urgent_notice_names_the_chats_and_never_the_message():
    with when("the urgent notice's line is read"):
        line = read(NOTICE)
    with then("it is one line that fills only the sending chat and the coordinator's name"):
        assert line.endswith("\n") and "\n" not in line[:-1]
        assert VALUE.findall(line) == ["chat", "name"]
    with and_("it has no em dash and no home or temp folder path"):
        assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("filled in, it reads as the agreed line"):
        assert line.strip().format(chat="GARDEN", name="LOBBY") == NOTICE_FILLED


def test_the_flags_page_says_other_chats_send_questions_to_the_coordinator_and_how_to_stop_it():
    with given("the feature flags page the README links to"):
        readme = read(FLAGS_PAGE)
    with when("the feature flags table is read"):
        row = next(row for row in table_rows(readme) if row.startswith("| coordinator |"))
    with then("the coordinator row says other chats send their questions to it, and names the words that stop it"):
        assert row == COORDINATOR_ROW
        assert DASH not in row

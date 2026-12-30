"""Coordinator rules: a short plan summary before a big question, and lessons and repeated corrections built into hub.

A user, maybe on a phone, cannot answer a question about a plan without
knowing the plan. So before a big question the coordinator first gives a
summary the user can read in under one minute, and only then asks. The rule
has its own section, so it reaches the user even with the relay section off.

When the user says "learn this", the lesson goes into hub itself, so every
hub user gets one copy instead of private copies that drift. It stays in the
user's own setup only when it fits one machine or holds a personal detail.
The rule has its own section, which needs setup_guard.hub_repo, so only a hub
maintainer gets it. Other users would start chats to edit a plugin they do
not own. The same section keeps the lesson as an open item until it is built in.

A user should not have to say "learn this" for a correction they already gave.
So the first correction of something hub did is one line in the coordinator's
ledger section, and the second one about the same thing is a lesson for hub. It
comes as a draft pull request, so a wrong match costs the user one close.
"""
import os

from conftest import DASH
from steps import and_, given, then, when

RELAY = "coordinator.instructions.relay"
FORWARD = "coordinator.instructions.forward"
NOTES = "coordinator.instructions.notes_in_ledger"
SUMMARY = "coordinator.instructions.plan_summary"
LEARN = "coordinator.instructions.learn_into_hub"
TOPIC = "coordinator.instructions.topic_chat"
TOPIC_LINE = "With a big question, send a summary the user can read in under one minute."
SUMMARY_START = "Before a big question about a plan or a matter"
LEARN_START = 'When the user says "learn this", build the lesson into hub itself'
CORRECTION_START = "When the user corrects something hub itself did"
NOTES_POINTER = "stays there as an open item until it is built in"
NOTES_LINE = ("- A miss you learn from, and an order the user teaches you, such as a new priority, "
              "go to your own section at once.\n")
BROAD_LINE = ("- Write it as its principle, with the case as its example, and in the same turn send it to each live "
              "chat whose current work it changes. A broader lesson never widens a permission.\n")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def section(text, flag_id):
    return text.split(f"<!-- hub:section {flag_id} -->\n")[1].split("<!-- hub:end -->")[0].strip()


def installed_skill(home):
    return read(os.path.join(home.root, ".claude", "skills", "hub-coordinator", "SKILL.md"))


def line_with(text, start):
    return next((line for line in text.splitlines() if start in line), "")


def test_a_big_plan_question_comes_after_a_one_minute_summary_and_a_lesson_is_built_into_hub(home):
    with given("hub is applied with the coordinator on, and no hub repo is set"):
        home.install()
        home.step("on", "coordinator")
        shipped = read(os.path.join(home.plugin, "parts", "coordinator", "skill", "SKILL.md"))
        summary = line_with(section(shipped, SUMMARY), SUMMARY_START)
        learn_section = section(shipped, LEARN)
        learn = line_with(learn_section, LEARN_START)
        correction = line_with(learn_section, CORRECTION_START)
    with then("the plan summary section asks for a summary the user reads in under one minute before a big question"):
        assert section(shipped, SUMMARY).startswith("## Summarize before a big question\n")
        assert summary, "the plan summary section has no plan summary rule"
        assert "under one minute" in summary and "Then ask" in summary
    with and_("it says what a big question is, so a small one still goes straight to the user"):
        for kind in ("a choice that shapes a plan", "several questions", "only answer by knowing the plan"):
            assert kind in summary, kind
    with and_("the summary names what changes, what it costs, what is risky and what the user still decides"):
        for part in ("what changes for the user", "what it costs", "what is risky", "what they still decide"):
            assert part in summary, part
    with and_("a chat that sends such a question without a summary is asked for one, so the coordinator reads no files"):
        assert "ask that chat for one" in summary
    with and_("it gives the reason, a user who may be on a phone and should never have to open a long file first"):
        assert ("The user may be on a phone, and should never have to open a long file "
                "to learn what the plan is.") in summary
    with and_("the learn section builds a lesson into hub for every user when the user says learn this"):
        assert learn_section.startswith("## Learn into hub\n")
        assert learn, "the learn section has no learn rule"
        assert "every hub user" in learn
        for kind in ("a skill", "a part text", "a hook", "a rule"):
            assert kind in learn, kind
    with and_("the coordinator sends the lesson to the chat that owns hub's code instead of building it itself"):
        assert "chat that owns hub's code" in learn
    with and_("it stays in the user's own setup only for one machine or a personal detail hub cannot hold"):
        assert "user's own setup only when" in learn
        assert "one machine" in learn and "personal detail" in learn
    with and_("it gives the reason, one copy in hub instead of private copies that drift"):
        assert "one copy" in learn and "drift" in learn
    with and_("the learn section keeps the lesson as an open item until it is built in, and the notes line is as before"):
        assert NOTES_POINTER in learn_section
        assert NOTES_POINTER not in section(shipped, NOTES)
        assert NOTES_LINE in section(shipped, NOTES) + "\n"
    with and_("a lesson is written as its principle and sent to live work at once, and never widens a permission"):
        assert NOTES_LINE + BROAD_LINE in section(shipped, NOTES) + "\n"
    with and_("the first correction of something hub did is one line in the coordinator's own ledger section, and it stays"):
        assert correction, "the learn section has no rule for a correction"
        first, second = correction.split("about the same thing")
        for phrase in ("one line", "your own section of the ledger", 'starts with "Correction"', "what hub did wrong",
                       "Keep that line until a fix for it is merged"):
            assert phrase in first, phrase
    with and_("the second one about the same thing counts as learn this, and the user merges or closes the draft"):
        for phrase in ('as "learn this"', "Tell the user which two corrections matched before the fix is pushed",
                       "one draft pull request", "no personal detail", "the user merges or closes"):
            assert phrase in second and phrase not in first, phrase
    with and_("a topic chat is told to send the summary with a big question"):
        assert TOPIC_LINE in section(shipped, TOPIC)
    with and_("neither rule sits in the relay or forward section any more"):
        assert SUMMARY_START not in section(shipped, RELAY)
        assert "learn this" not in section(shipped, FORWARD)
    with and_("each rule is written once, with no em dash"):
        assert all(shipped.count(start) == 1 for start in (SUMMARY_START, LEARN_START, CORRECTION_START))
        assert DASH not in section(shipped, SUMMARY) and DASH not in learn_section
    with when("the coordinator's skill is read as installed, with no hub repo set"):
        copy = installed_skill(home)
    with then("it holds the summary rule, and neither learn rule, so a user who does not maintain hub never gets them"):
        assert summary in copy
        assert LEARN_START not in copy and CORRECTION_START not in copy
    with when("a hub maintainer sets setup_guard.hub_repo"):
        home.step("set", "setup_guard.hub_repo", "acme/hub")
    with then("the learn rule and the correction rule are installed too"):
        copy = installed_skill(home)
        assert learn in copy and correction in copy
    with when(f"the user turns off {RELAY}"):
        home.step("off", RELAY)
    with then("the summary rule stays, because it has its own section"):
        assert summary in installed_skill(home)
    with when(f"the user turns off {SUMMARY}"):
        home.step("off", SUMMARY)
    with then("the summary rule is gone"):
        assert SUMMARY_START not in installed_skill(home)
    with when(f"the user turns off {FORWARD}"):
        home.step("off", FORWARD)
    with then("the learn rule stays, because it has its own section"):
        assert learn in installed_skill(home)
    with when(f"the user turns off {LEARN}"):
        home.step("off", LEARN)
    with then("the learn rule and the correction rule are gone"):
        copy = installed_skill(home)
        assert LEARN_START not in copy and CORRECTION_START not in copy


PAGE_LINE = ('Send a research result or a plan as a private page that only the user can open, with its link in your '
             'note. Each item on the page carries its own content and is never only a pointer to another place, such '
             'as "see the plan file". Lay the page out so it reads well on a phone. When the user decides from it, '
             'give them a way to answer on the page, such as a reply box, and read its answers before you ask again.')
PAGE_ASK = "When a chat sends a research result or a plan without a page, ask it for one, as What topic chats do says."
LEFT_OUT_STATUS = ("Say what is being done, how far it got, what was assumed, which important part it leaves out and "
                   "why, and what the user needs to do.")
LEFT_OUT_NOTE = ("When a report or a plan you send leaves out an important part, such as a source you could not read "
                 "or a step you skipped, say which part and why.")
FOLLOW = "coordinator.instructions.follow_through"


def test_a_garden_plan_reaches_the_user_as_a_private_page_whose_items_carry_their_content_and_name_what_is_left_out(
        home):
    with given("hub is applied with the coordinator on"):
        home.install()
        home.step("on", "coordinator")
        shipped = read(os.path.join(home.plugin, "parts", "coordinator", "skill", "SKILL.md"))
        copy = installed_skill(home)
    with then("a topic chat sends a research result or a plan as a private page with its link, each item whole"):
        assert copy.count(PAGE_LINE) == 1 and PAGE_LINE in section(shipped, TOPIC)
        assert section(shipped, TOPIC).index(TOPIC_LINE) < section(shipped, TOPIC).index(PAGE_LINE)
    with and_("the coordinator asks a chat for that page, as it asks for a missing summary"):
        assert copy.count(PAGE_ASK) == 1 and PAGE_ASK in section(shipped, SUMMARY)
    with and_("the status and each topic chat's note name an important part a report or plan leaves out, with why"):
        assert copy.count(LEFT_OUT_STATUS) == 1 and LEFT_OUT_STATUS in section(shipped, FOLLOW)
        assert copy.count(LEFT_OUT_NOTE) == 1 and LEFT_OUT_NOTE in section(shipped, TOPIC)
        assert DASH not in section(shipped, TOPIC) + section(shipped, SUMMARY)
    with when(f"the user turns off {TOPIC}"):
        home.step("off", TOPIC)
    with then("the page rule and the note rule go, and the coordinator's own lines stay"):
        copy = installed_skill(home)
        assert PAGE_LINE not in copy and LEFT_OUT_NOTE not in copy
        assert PAGE_ASK in copy and LEFT_OUT_STATUS in copy

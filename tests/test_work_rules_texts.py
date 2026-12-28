"""Seven rules for work that runs over several chats and days.

A paused topic must not depend on one chat's memory, so the coordinator
writes its wait in the ledger. A test result needs its log, a fact the user
gets needs its source, and a choice of direction needs a page. A file the
user keeps must outlive the session, and a commit in a public repo must not
show the user's time zone. A browser tab a chat used closes once its
work there is done, a tab the user handed over too. Each rule sits once,
next to its neighbours, and leaves with its own switch or its section's
switch.
"""
import os
import re

from conftest import DASH
from steps import and_, given, then, when
from test_start_text_and_links import SLOT_LIMIT, agent_link, read, session_start, slot_files, text_of

RELAY = "coordinator.instructions.relay"
FOLLOW = "coordinator.instructions.follow_through"
TOPIC = "coordinator.instructions.topic_chat"
UTC_COMMITS = "pr.instructions.utc_commits"
PAUSED_START = "When the user puts one topic first and others pause for it"
FIRM_FACT_START = 'When the chat that owns a topic marks a fact "may" or "unverified"'
NOTE_LOG = "When a note gives a test result, name the full path of the test log."
HAND_BACK_LOG = "name the full path of the test log"
# {flag: (part, text file, the neighbour it follows)}
START_RULES = {
    "tier_rule.test_log": ("tier_rule", "test_log.md", "check_claims.md"),
    "tier_rule.close_tabs": ("tier_rule", "close_tabs.md", "risky_steps.md"),
    "working_rules.questions.direction_page": ("working_rules", "questions_direction_page.md",
                                               "questions_question_dialog.md"),
    "working_rules.delivery.lasting_folder": ("working_rules", "delivery_lasting_folder.md",
                                              "delivery_environment_changes_first.md"),
}


def section(text, flag_id):
    return text.split(f"<!-- hub:section {flag_id} -->\n")[1].split("<!-- hub:end -->")[0].strip()


def shipped_skill(home, part):
    return read(os.path.join(home.plugin, "parts", part, "skill", "SKILL.md"))


def installed_skill(home, name):
    return read(os.path.join(home.root, ".claude", "skills", name, "SKILL.md"))


def line_with(text, start):
    return next((line for line in text.splitlines() if start in line), "")


def test_every_chat_asks_for_the_test_log_shows_directions_as_a_page_and_keeps_files_in_a_lasting_folder(home):
    with given("hub is installed, and the user switched nothing"):
        home.install()
    with when("a chat starts"):
        fresh, _ = session_start(home)
    with then("its start text holds each rule once, right after its neighbour"):
        texts = {flag: text_of(home, part, name) for flag, (part, name, _neighbour) in START_RULES.items()}
        for flag, (part, _name, neighbour) in START_RULES.items():
            before = text_of(home, part, neighbour)
            assert fresh.count(texts[flag]) == 1, flag
            assert fresh.split(before)[1].strip().startswith(texts[flag]), flag
            assert DASH not in texts[flag] and "because" in texts[flag], flag
    with and_("a test result counts only with the path of its log, and a read-only agent is never asked to write one"):
        log = texts["tier_rule.test_log"]
        assert "an agent that edits files, or from another chat" in log and "path of its test log" in log
    with and_("a choice of direction is a page with a section for each direction, never one-line dialog options"):
        page = texts["working_rules.questions.direction_page"]
        assert "a project's direction" in page and "its own section" in page
        assert "never as one-line options in a dialog" in page
    with and_("a file to keep or forward never stays in the session's scratch folder"):
        folder = texts["working_rules.delivery.lasting_folder"]
        assert "keep or forward" in folder and "such as Downloads" in folder
        assert "never in the session's scratch folder" in folder and "cleared" in folder
    with and_("every tab the job used closes before the report, one the user handed over too, kept only with a reason"):
        tabs = texts["tier_rule.close_tabs"]
        assert tabs.startswith("Before you report, close every tab you used, each when its work ends")
        assert "That includes a tab the user handed over for the job." in tabs
        assert "Close it yourself and never ask the user to." in tabs
        assert "For a form, record its confirmation first." in tabs
        assert "only while the user must see it, and say which and why" in tabs
        assert "Never close one with unsaved typed text, or the user's tabs for other work." in tabs
        assert "the user opened" not in tabs
        assert "every agent brief" in tabs
    for flag, text in texts.items():
        with when(f"the user turns {flag} off and the next chat starts"):
            home.step("off", flag)
            after, _ = session_start(home)
        with then("only that rule is gone, and no slot reaches 10,000 characters"):
            assert text not in after
            assert all(other in after for name, other in texts.items() if name != flag)
            assert all(len(slot) < SLOT_LIMIT for slot in slot_files(home, "claude_code"))
            home.step("on", flag)


def test_the_agents_that_run_tests_and_the_topic_chats_name_the_log_with_each_test_result(home):
    with given("hub is installed, and the user switched nothing"):
        home.install()
    for agent in ("builder", "worker"):
        with then(f"{agent} saves the output of a test run and names its path with every result"):
            rule = line_with(read(agent_link(home, agent)), HAND_BACK_LOG)
            assert rule, f"{agent} is not told to name the test log"
            assert "Whenever you report a test result" in rule and "save the run's output" in rule
            assert "A pass count without it is not accepted." in rule
            assert DASH not in rule
        with when(f"the user turns off {agent}.instructions.tested_before_hand_back"):
            home.step("off", f"{agent}.instructions.tested_before_hand_back")
        with then("the log rule leaves with it"):
            assert HAND_BACK_LOG not in read(agent_link(home, agent))
    with and_("a topic chat is told the same for its notes to the coordinator"):
        assert NOTE_LOG in section(shipped_skill(home, "coordinator"), TOPIC)


def test_the_coordinator_writes_down_a_paused_topic_and_sends_a_soft_fact_back_before_the_user_sees_it(home):
    with given("hub is installed with the coordinator on"):
        home.install()
        shipped = shipped_skill(home, "coordinator")
        paused = line_with(section(shipped, FOLLOW), PAUSED_START)
        fact = line_with(section(shipped, RELAY), FIRM_FACT_START)
    with then("a topic that pauses for another gets its wait in the ledger, and starts again when the priority ends"):
        assert paused, "the follow-through section has no rule for a paused topic"
        assert "what it waits for" in paused and "your section of the ledger" in paused
        assert "because" in paused and "when the priority ends" in paused
    with and_("it follows the rule for waits, which are checked before each status"):
        assert section(shipped, FOLLOW).split("start each job whose wait came true.\n")[1].startswith(paused)
    with and_("a soft fact that research can settle goes back to its owner before the user sees it"):
        assert fact, "the relay section has no rule for a soft fact"
        assert "research can settle it" in fact and "quotes its source" in fact
        assert "before the user sees it" in fact
    with and_("each rule is written once, with no em dash, and the installed skill holds both"):
        assert shipped.count(PAUSED_START) == 1 and shipped.count(FIRM_FACT_START) == 1
        assert DASH not in paused + fact
        assert paused in installed_skill(home, "hub-coordinator")
        assert fact in installed_skill(home, "hub-coordinator")
    for flag, gone, kept in ((FOLLOW, paused, fact), (RELAY, fact, paused)):
        with when(f"the user turns off {flag}"):
            home.step("off", flag)
        with then("its rule leaves, and the other stays"):
            copy = installed_skill(home, "hub-coordinator")
            assert gone not in copy and kept in copy
            home.step("on", flag)


def test_commits_in_a_public_repo_use_utc_also_when_one_is_amended(home):
    with given("hub is installed, and the user's computer is nine hours ahead of UTC"):
        home.install()
        home.env["TZ"] = "Asia/Tokyo"
        rule = section(shipped_skill(home, "pr"), UTC_COMMITS) if UTC_COMMITS in shipped_skill(home, "pr") else ""
    with then("the skill asks for UTC in a public repo, with the reason, and for a new date on an amend"):
        assert rule, "the hub-pr skill has no rule for commit dates"
        assert "public repo" in rule and "time zone" in rule and "because" in rule
        assert "`TZ=UTC git commit`" in rule and "`TZ=UTC git commit --amend --date=now`" in rule
        assert rule in installed_skill(home, "hub-pr") and DASH not in rule

    def offsets():
        return home.git("log", "-1", "--format=%ad %cd", "--date=format:%z").stdout.split()

    with when("a commit is made without the rule"):
        home.git("commit", "-q", "--allow-empty", "-m", "Add the page")
    with then("both its dates show the offset"):
        assert offsets() == ["+0900", "+0900"]
    with when("it is amended with TZ=UTC alone"):
        home.run(["env", "TZ=UTC", "git", "commit", "-q", "--amend", "--allow-empty", "--no-edit"])
    with then("the author date still shows it, so the rule names --date"):
        assert offsets() == ["+0900", "+0000"]
    with when("it is amended the way the rule says"):
        home.run(["env", "TZ=UTC", "git", "commit", "--amend", "--date=now", "-q", "--allow-empty", "--no-edit"])
    with then("neither date shows it"):
        assert offsets() == ["+0000", "+0000"]
    with when(f"the user turns off {UTC_COMMITS}"):
        home.step("off", UTC_COMMITS)
    with then("the rule is gone"):
        assert rule not in installed_skill(home, "hub-pr")


def test_the_coordinator_puts_names_in_single_quotes_also_with_every_section_off(home):
    rule_start = "In every command you write, put names, titles and words from a chat or the user in single quotes"
    with given("hub is installed with the coordinator on"):
        home.install()
        shipped = shipped_skill(home, "coordinator")
        section_ids = re.findall(r"<!-- hub:section (coordinator\.instructions\.\w+) -->", shipped)
        rule = line_with(shipped, rule_start)
    with then("the rule stands once, before the first section, with the reason"):
        assert rule, "the skill does not say how to quote a name"
        assert shipped.count(rule_start) == 1
        assert shipped.index(rule_start) < shipped.index("<!-- hub:section ")
        assert "because a shell runs" in rule and DASH not in rule
    with and_("no command example holds a double quote, where a shell would run a name with $( ) or backticks in it"):
        examples = [example for example in re.findall(r"`([^`\n]+)`", shipped)
                    if example.startswith(("{{step}} ", "topics ", "--"))]
        assert len(examples) > 20
        assert [example for example in examples if '"' in example] == []
    with when("the user turns every section off"):
        for flag in section_ids:
            home.step("off", flag)
    with then("the rule is still there"):
        assert section_ids and rule in installed_skill(home, "hub-coordinator")

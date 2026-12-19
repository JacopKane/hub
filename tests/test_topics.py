"""Topic badges and the list of open topics, for the coordinator chat.

The coordinator runs the real switch step in a temporary HOME, as it would in
its chat. These scenarios prove the list, the badges and the texts hub ships.
They do not prove what a model writes in a reply.
"""
import json
import os

from conftest import DASH
from steps import and_, given, then, when
from test_coordinator import DAY, NOW, coordinator_on

SQUARES = ["🟦", "🟩", "🟧", "🟪", "🟨", "🟫", "🟥", "⬜", "⬛"]
KEEP = "coordinator.instructions.keep_topics"
BADGES = "coordinator.instructions.topic_badges"
STYLE = "hub_style.topic_badges"


def opened(home, name, *options):
    return home.step("topics", "open", name, *options).stdout.strip()


def listed(home):
    return home.step("topics").stdout.splitlines()


def section(home, path, flag_id):
    with open(os.path.join(home.plugin, "parts", *path), encoding="utf-8") as handle:
        return handle.read().split(f"<!-- hub:section {flag_id} -->\n")[1].split("<!-- hub:end -->")[0].strip()


def built(home, *path):
    with open(os.path.join(home.root, ".claude", *path), encoding="utf-8") as handle:
        return handle.read()


def test_every_open_topic_keeps_its_own_badge_until_the_user_closes_it(home):
    with given("the coordinator is on, and no topic is open"):
        coordinator_on(home)
        home.env["HUB_NOW"] = str(NOW)
        assert listed(home) == ["No open topics."]
    with when("it opens two chats and two unrelated one-off jobs"):
        first = [opened(home, name) for name in ("WEB", "DOCS", "message thread", "shopping search")]
    with then("each of the four has its own square, the two one-offs too"):
        assert first == ["🟦 WEB", "🟩 DOCS", "🟧 message thread", "🟪 shopping search"]
    with when("days pass, and a new coordinator process opens the same topics again, one in other letters"):
        home.env["HUB_NOW"] = str(NOW + 9 * DAY)
        again = [opened(home, "shopping search"), opened(home, "web")]
    with then("the badges are the same, and nothing left the list or joined it twice"):
        assert again == ["🟪 shopping search", "🟦 WEB"]
        assert listed(home) == ["🟦 WEB", "🟩 DOCS (quiet for 9 days)", "🟧 message thread (quiet for 9 days)",
                                "🟪 shopping search"]
    with when("the user closes the message thread, and a new topic opens an hour later"):
        assert home.step("topics", "close", "message thread").stdout.strip() == "Closed 🟧 message thread"
        home.env["HUB_NOW"] = str(NOW + 9 * DAY + 3600)
        music = opened(home, "MUSIC")
    with then("the closed topic left the list, and its badge is not given away on the same day"):
        assert music == "🟨 MUSIC"
        assert listed(home) == ["🟦 WEB", "🟩 DOCS (quiet for 9 days)", "🟪 shopping search", "🟨 MUSIC"]
    with when("the closed topic comes back on the same day, and the user closes it again"):
        back = opened(home, "message thread")
        home.step("topics", "close", "message thread")
    with then("it had its old badge"):
        assert back == "🟧 message thread"
    with when("a day later another topic opens"):
        home.env["HUB_NOW"] = str(NOW + 10 * DAY + 7200)
        later = opened(home, "API")
    with then("it takes the badge that is free again"):
        assert later == "🟧 API"
    with when("the user picks a badge that another open topic has, and then a free one"):
        taken = home.step("topics", "open", "MUSIC", "--badge", "🟦", check=False)
        picked = opened(home, "MUSIC", "--badge", "🎵")
    with then("the first is refused with the topic that has it, and the second stays"):
        assert taken.returncode == 1 and "WEB" in taken.stderr
        assert picked == "🎵 MUSIC" == opened(home, "MUSIC")
    with when("a topic that is not open is closed"):
        unknown = home.step("topics", "close", "old job", check=False)
    with then("the step says so and the list stays as it was"):
        assert unknown.returncode == 1 and "old job" in unknown.stderr
        assert listed(home) == ["🟦 WEB", "🟩 DOCS (quiet for 10 days)", "🟪 shopping search", "🎵 MUSIC", "🟧 API"]


def test_a_topic_with_no_news_for_three_days_shows_as_quiet_until_news_or_a_not_yet_answer(home):
    path = os.path.join(home.state, "topics.json")
    with given("three topics are open, and a list file from before the quiet time has one more open and one closed"):
        coordinator_on(home)
        home.env["HUB_NOW"] = str(NOW)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"topics": [{"name": "API", "badge": "🟥", "closed": None},
                                  {"name": "old job", "badge": "🟫", "closed": NOW - 60}]}, handle)
        for name in ("WEB", "DOCS", "shopping search"):
            opened(home, name)
    with when("DOCS has news a minute later, and the list is read one minute before WEB's three days are over"):
        home.env["HUB_NOW"] = str(NOW + 60)
        opened(home, "DOCS")
        home.env["HUB_NOW"] = str(NOW + 3 * DAY - 60)
        early = listed(home)
    with then("no topic is quiet, and the old entries still read"):
        assert early == ["🟥 API", "🟦 WEB", "🟩 DOCS", "🟧 shopping search"]
    with when("the three days are over"):
        home.env["HUB_NOW"] = str(NOW + 3 * DAY)
        quiet = listed(home)
    with then("each topic without news shows how long it is quiet, the old entry from its first use here, but not DOCS"):
        assert quiet == ["🟥 API (quiet for 3 days)", "🟦 WEB (quiet for 3 days)", "🟩 DOCS",
                         "🟧 shopping search (quiet for 3 days)"]
    with when("the user answers not yet for WEB and finished for the shopping search, and gives none for API"):
        reopened = opened(home, "WEB")
        home.step("topics", "close", "shopping search")
    with then("WEB keeps its badge and is not quiet, the closed topic is gone, and the unanswered one stays"):
        assert reopened == "🟦 WEB"
        assert listed(home) == ["🟥 API (quiet for 3 days)", "🟦 WEB", "🟩 DOCS"]
    with when("another quiet period passes for WEB, in a new process each time, as after a restart"):
        home.env["HUB_NOW"] = str(NOW + 6 * DAY - 60)
        before = listed(home)
        home.env["HUB_NOW"] = str(NOW + 6 * DAY)
        after = listed(home)
    with then("WEB is quiet again only then, reading the list reset nothing, and no topic left by itself"):
        assert before == ["🟥 API (quiet for 5 days)", "🟦 WEB", "🟩 DOCS (quiet for 5 days)"]
        assert after == ["🟥 API (quiet for 6 days)", "🟦 WEB (quiet for 3 days)", "🟩 DOCS (quiet for 5 days)"]
    with when("the user turns keep_topics off, so no text asks for news to be noted"):
        home.step("off", KEEP)
    with then("the list shows no quiet time"):
        assert listed(home) == ["🟥 API", "🟦 WEB", "🟩 DOCS"]
    with when("keep_topics is on again and badges are off"):
        home.step("on", KEEP)
        home.step("off", BADGES)
    with then("the quiet time shows without badges"):
        assert listed(home) == ["API (quiet for 6 days)", "WEB (quiet for 3 days)", "DOCS (quiet for 5 days)"]
    with when("an entry's last active time is not a number"):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"topics": [{"name": "WEB", "badge": "🟦", "active": "today"}]}')
        broken = home.step("topics", check=False)
    with then("the step names the file instead of failing on it"):
        assert broken.returncode == 1 and path in broken.stderr and "Traceback" not in broken.stderr


def test_more_open_topics_than_squares_still_look_different(home):
    with given("the coordinator is on, and the user gave one topic a square with an emoji by hand"):
        coordinator_on(home)
        assert opened(home, "shopping search", "--badge", "🟦🛒") == "🟦🛒 shopping search"
    with when("ninety more topics open"):
        badges = [opened(home, f"job {number}").split(" ")[0] for number in range(90)]
    with then("the first nine get the plain squares, and every later one a square with a small emoji"):
        assert badges[:9] == SQUARES
        assert all(badge[0] in SQUARES and len(badge) > 1 for badge in badges[9:])
    with and_("no two open topics share a badge"):
        assert len({*badges, "🟦🛒"}) == 91
    with when("one more opens, and then again with a badge of its own"):
        full = home.step("topics", "open", "one more", check=False)
        own = opened(home, "one more", "--badge", "🧾")
    with then("the step asks for a badge instead of sharing one, and takes the one it gets"):
        assert full.returncode == 1 and "--badge" in full.stderr
        assert own == "🧾 one more" and len(listed(home)) == 92


def test_odd_names_and_a_broken_list_never_lose_a_topic(home):
    path = os.path.join(home.state, "topics.json")
    with given("the coordinator is on, with one open topic"):
        coordinator_on(home)
        opened(home, "WEB")
    with when("names and badges with no text, line breaks or a very long text come in"):
        empty = home.step("topics", "open", " \n ", check=False)
        no_badge = home.step("topics", "open", "DOCS", "--badge", " ", check=False)
        unseen = home.step("topics", "open", "DOCS", "--badge", "\ufe0f", check=False)
        twin = home.step("topics", "open", "DOCS", "--badge", "🟦\ufe0f", check=False)
        wordy = home.step("topics", "open", "DOCS", "--badge", "a long badge", check=False)
        spread = opened(home, "fix\nthe   login")
        opened(home, "x" * 500)
    with then("the empty ones, the wordy badge and one that looks like WEB's are refused, and each name stays one short line"):
        assert [empty.returncode, no_badge.returncode, wordy.returncode, unseen.returncode] == [2, 2, 2, 2]
        assert twin.returncode == 1 and "WEB" in twin.stderr
        assert spread == "🟩 fix the login"
        assert len(listed(home)) == 3 and all(len(line) < 60 for line in listed(home))
    with when("the list file is cut in half, and a topic opens"):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"topics": [{"name": "WE')
        broken = home.step("topics", "open", "MUSIC", check=False)
    with then("the step names the file and leaves it alone, so the user can repair it"):
        assert broken.returncode == 1 and path in broken.stderr and "Traceback" not in broken.stderr
        with open(path, encoding="utf-8") as handle:
            assert handle.read() == '{"topics": [{"name": "WE'
    with when("an entry in the file has no closed time"):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"topics": [{"name": "WEB", "badge": "🟦"}]}')
    with then("the topic counts as open"):
        assert listed(home) == ["🟦 WEB"]


def test_the_status_rules_come_with_the_coordinator_and_the_style_and_each_turns_off_alone(home):
    skill = ("skills", "hub-coordinator", "SKILL.md")
    style = ("output-styles", "hub-style.md")
    with given("the coordinator is at its default, and the hub style is on"):
        coordinator_on(home)
        home.step("on", "hub_style")
        source = ("coordinator", "skill", "SKILL.md")
        keep, badges = section(home, source, KEEP), section(home, source, BADGES)
        look = section(home, ("hub_style", "style.md"), STYLE)
    with then("the built skill keeps a row for each open topic until the user closes it"):
        text = built(home, *skill)
        assert "## Keep every topic" in text and "{{step}}" not in text
        assert "at least one row for each topic on it" in keep and "even one that a subagent does" in keep
        assert "Close a topic only when the user says so" in keep
        assert "the same after a restart or a compaction" in keep
    with and_("a quiet topic gets a question in the status round, only when the coordinator is unsure, and never closes by itself"):
        quiet = next(line for line in keep.splitlines() if "marks a topic as quiet" in line)
        assert "In the status round" in quiet and "ask nothing" in quiet and "unsure" in quiet
        assert "Put them on the list as one question, since nothing waits for it." in quiet and "dialog" not in quiet
        answer = next(line for line in keep.splitlines() if "dismissed dialog" in line)
        assert "closes nothing" in answer and "topics close '<topic>'" in answer and "topics open '<topic>'" in answer
        assert "only when there is news" in keep
        assert "After the user closed a topic, open it again only for new work" in keep
    with and_("the old rule that drops a done row gives way to it"):
        follow = section(home, source, "coordinator.instructions.follow_through")
        assert "Show a done row in one status, then leave it out, unless it is the last row of an open topic" in follow
    with and_("each topic has its own badge, and the other formatting stays"):
        assert "## Give each topic its own badge" in text
        assert "never share a badge" in badges and "🟦 **WEB**" in badges
        assert look in built(home, *style)
        assert "🟦 **WEB**" in look and "bold, tables and code blocks stay as they are" in look
        assert DASH not in keep + badges + look
    with when("the user turns the coordinator's badges off and opens a topic"):
        home.step("off", BADGES)
        plain = opened(home, "WEB")
    with then("the badge section leaves, the keep section stays, and the list shows names only"):
        text = built(home, *skill)
        assert "## Give each topic its own badge" not in text and "## Keep every topic" in text
        assert plain == "WEB" and listed(home) == ["WEB"]
    with when("the user turns badges on again and keep_topics off"):
        home.step("on", BADGES)
        home.step("off", KEEP)
    with then("the topic shows the badge it had, and only the keep section is gone"):
        text = built(home, *skill)
        assert listed(home) == ["🟦 WEB"]
        assert "## Give each topic its own badge" in text and "## Keep every topic" not in text
        assert "dismissed dialog" not in text and "as quiet" not in text
    with when("the user turns the style's badges off"):
        home.step("off", STYLE)
    with then("that section leaves the style, and the status block stays"):
        assert "## One badge per topic" not in built(home, *style)
        assert "## Show where the work stands" in built(home, *style)

"""Topic badges and the list of open topics, for the coordinator chat.

The coordinator runs the real switch step in a temporary HOME, as it would in
its chat. These scenarios prove the list, the badges and the texts hub ships.
They do not prove what a model writes in a reply.
"""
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
        assert listed(home) == first
    with when("the user closes the message thread, and a new topic opens an hour later"):
        assert home.step("topics", "close", "message thread").stdout.strip() == "Closed 🟧 message thread"
        home.env["HUB_NOW"] = str(NOW + 9 * DAY + 3600)
        music = opened(home, "MUSIC")
    with then("the closed topic left the list, and its badge is not given away on the same day"):
        assert music == "🟨 MUSIC"
        assert listed(home) == ["🟦 WEB", "🟩 DOCS", "🟪 shopping search", "🟨 MUSIC"]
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
        assert listed(home) == ["🟦 WEB", "🟩 DOCS", "🟪 shopping search", "🎵 MUSIC", "🟧 API"]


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
    with when("the user turns the style's badges off"):
        home.step("off", STYLE)
    with then("that section leaves the style, and the status block stays"):
        assert "## One badge per topic" not in built(home, *style)
        assert "## Show where the work stands" in built(home, *style)

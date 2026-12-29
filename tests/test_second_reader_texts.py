"""A second reader before the user, where a shallow step costs most.

A message or form sent in the user's name, a payment, or a date the user must keep goes to a higher tier, and
critic checks it at max effort before the user sees it. A draft reads how the user writes to that person, a
"not found" goes back for a firm answer, and the part of a long job that needs no wait starts now. The
always-loaded text stays under its limit, which does not change.
"""
import os

from chats import SESSIONS
from steps import and_, given, then, when
from test_start_text_and_links import GARDEN, front_matter, read, session_start, text_of
from test_text_limit import ALWAYS_LOADED_LIMIT, always_loaded, turn_everything_on

# Measured at this branch with every switch on. It changes with every text that loads into every chat.
ALWAYS_LOADED_COUNT = 20_649
TABLE_LINE = ("Each agent below sets its own model and effort, so a call that starts one passes neither, "
              "except critic's max effort for a message, payment or date.")
HIGHER_TIER = ("Give a job between two tiers to the higher tier. One with a message or form sent in the user's name, "
               "a payment or a date they must keep goes up too, and critic checks it at max effort before the user "
               "sees it.")
SEARCH_LINE = "- One search or one spelling only confirms what you already suspect."
BLOCKED_START = ("- Check that a step really blocks, or that a thing is really missing, before you say so or ask the "
                 "user to step in.")
NOT_FOUND = 'When the chat that owns a topic marks a fact "may" or "unverified" or "not found" and research can settle it'
NO_WAIT = "- A short job starts now, beside the long ones, and so does the part of a long job that needs no wait."
CHEAPER_AGENT = "a job a cheaper agent already got wrong"


def installed(home, *parts):
    return os.path.join(home.root, ".claude", *parts)


def test_a_reply_to_sam_goes_up_a_tier_and_past_critic_while_a_not_found_goes_back_and_the_text_stays_under_its_limit(home):
    with given("hub is installed with every switch on, and HUB is the coordinator chat"):
        turn_everything_on(home)
        home.step("set", "coordinator.name", "HUB")
        lines = {name: text_of(home, part, name) for part, name in (
            ("tier_rule", "table.md"), ("tier_rule", "higher_tier_when_unsure.md"),
            ("working_rules", "read_first_whole_story.md"), ("working_rules", "read_first_search_is_not_reading.md"),
            ("working_rules", "judgement_check_before_blocked.md"))}
    with when("the coordinator chat HUB and the topic chat GARDEN start"):
        coordinator, _ = session_start(home, session=SESSIONS["HUB"])
        garden, _ = session_start(home, session=GARDEN)
    with then("each start text holds the five rewritten lines once"):
        for start_text in (coordinator, garden):
            for name, text in lines.items():
                assert start_text.count(text) == 1, name
    with and_("a call that starts an agent passes no effort, except critic's max effort for a message, payment or date"):
        assert lines["table.md"].startswith("Pick an agent by its tier. " + TABLE_LINE + " ")
    with and_("a job with a message or form in the user's name, a payment or a date they keep goes up and past critic"):
        assert lines["higher_tier_when_unsure.md"] == HIGHER_TIER
        assert "trade-off" in coordinator and "unclear failure" in coordinator, "the judgement row keeps both"
    with and_("a draft to sam reads how the user writes to sam and others, and a delicate case goes back to the user"):
        story = lines["read_first_whole_story.md"]
        assert "the full thread in both directions, how the user writes to them and others, past chats" in story
        assert "When no source answers a fact, ask the user before you draft, and leave a delicate case to them." in story
        assert "other mail with that person" not in story
    with and_("one search or one spelling is not a search, and a thing called missing is checked first"):
        assert lines["read_first_search_is_not_reading.md"].startswith(SEARCH_LINE)
        assert lines["judgement_check_before_blocked.md"].startswith(BLOCKED_START)
        assert "optional upload" not in lines["judgement_check_before_blocked.md"]
    with when("the coordinator skill and the critic agent are read where hub installed them"):
        skill = read(installed(home, "skills", "hub-coordinator", "SKILL.md"))
        critic = front_matter(installed(home, "agents", "hub-critic.md"))["description"]
    with then("a \"not found\" goes back for a firm answer, and the part of a long job that needs no wait starts now"):
        assert skill.count(NOT_FOUND) == 1 and "send it back for a firm answer that quotes its source" in skill
        assert skill.count(NO_WAIT) == 1
    with and_("the coordinator skill's shorter description still says when to load it, and its body keeps the rest"):
        description = front_matter(installed(home, "skills", "hub-coordinator", "SKILL.md"))["description"]
        assert description.startswith("How to act as the coordinator chat. It forwards work and does no topic work itself.")
        assert "Load it when this chat has the coordinator's name" in description
        assert "You forward work, relay questions and follow outcomes" in skill
    with and_("critic's description is shorter, and the critical row keeps the cheaper agent's job"):
        assert CHEAPER_AGENT not in critic
        assert CHEAPER_AGENT in text_of(home, "tier_rule", "critical.md") and CHEAPER_AGENT in coordinator
    with and_("the always-loaded text is the measured count, under the limit that stays at 20,700"):
        count = len(always_loaded(home))
        assert ALWAYS_LOADED_LIMIT == 20_700
        assert count == ALWAYS_LOADED_COUNT, f"always loaded {count:,}"
        assert count <= ALWAYS_LOADED_LIMIT

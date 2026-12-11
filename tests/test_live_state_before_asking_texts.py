"""An item goes to the user only after its live state is checked at the source.

A to-do, a question or an approval can wait in a chat's list, a ledger or a
mail note for days, and the user may have done it in the meantime. So before
any item goes to the user, the chat that owns it checks its live state, such
as the PR or issue state, the file, the page or the log. A done item is
dropped and its stored line goes. The full rule lives once, in the
coordinator's relay section. The places that hand items to the user, such as
the topic chats, the status, the ledger and the mail notices, carry a short
pointer.
"""
import os

from conftest import DASH
from steps import and_, given, then, when

RELAY = "coordinator.instructions.relay"
RULE_START = "Check every item at its source before it goes to the user"
POINTERS = {
    "coordinator.instructions.topic_chat": "check its live state at the source",
    "coordinator.instructions.follow_through": "checked at its source first",
    "coordinator.instructions.notes_in_ledger": "only after its check at the source",
}
MAIL_POINTER = "check any to-do in it at its source, and leave out one that is already done"


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def step_words(home):
    return "python3 -I " + os.path.join(home.plugin, "lib", "hub_switch.py")


def section(text, flag_id):
    return text.split(f"<!-- hub:section {flag_id} -->\n")[1].split("<!-- hub:end -->")[0].strip()


def installed_skill(home):
    return read(os.path.join(home.root, ".claude", "skills", "hub-coordinator", "SKILL.md"))


def test_an_item_for_the_user_is_checked_at_its_source_first_even_when_relayed_from_a_ledger_or_mail(home):
    with given("hub is applied with the coordinator on"):
        home.install()
        home.step("on", "coordinator")
        shipped = read(os.path.join(home.plugin, "parts", "coordinator", "skill", "SKILL.md"))
        relay = section(shipped, RELAY)
    with then("the relay section holds the rule, for every to-do, question and approval"):
        rule = next((line for line in relay.splitlines() if RULE_START in line), "")
        assert rule, "the relay section has no live-state rule"
        assert "to-do" in rule and "question" in rule and "approval" in rule
    with and_("it names what live state means, and says items change while they wait"):
        for source in ("PR or issue state", "the file", "the page", "the log"):
            assert source in rule, source
        assert "already" in rule
    with and_("it covers items relayed from other chats, ledgers, mail notes and the board, not only its own"):
        for origin in ("every item you relay", "ledger", "mail note", "the board"):
            assert origin in rule, origin
    with and_("the owning chat checks, the coordinator runs one read-only command only when that chat cannot"):
        assert "chat that owns the item" in rule and "one read-only command" in rule
    with and_("a done item is dropped and its stored line goes, and an unchecked one is marked unverified"):
        assert "drop it" in rule and "{{step}} ledger remove" in rule
        assert "unverified" in rule
        assert DASH not in rule
    with and_("the full rule is written once, and the other places carry a short pointer"):
        assert shipped.count(RULE_START) == 1
        for flag_id, pointer in POINTERS.items():
            text = section(shipped, flag_id)
            assert pointer in text, flag_id
            line = next(line for line in text.splitlines() if pointer in line)
            assert DASH not in line and "ledger remove" not in line, flag_id
    with and_("the coordinator's mail notices for the user carry the same pointer"):
        for name in ("notice_coordinator.md", "user_count_coordinator.md"):
            text = read(os.path.join(home.plugin, "parts", "mail", "text", name))
            assert MAIL_POINTER in text, name
    with when("the coordinator's skill is read as installed"):
        copy = installed_skill(home)
    with then("it holds the rule with the step filled in"):
        assert rule.replace("{{step}}", step_words(home)) in copy
    with when(f"the user turns off {RELAY}"):
        home.step("off", RELAY)
    with then("the full rule leaves with the relay section, and topic chats are still told to check first"):
        copy = installed_skill(home)
        assert RULE_START not in copy
        topic = section(shipped, "coordinator.instructions.topic_chat")
        assert topic.replace("{{step}}", step_words(home)) in copy
        assert POINTERS["coordinator.instructions.topic_chat"] in copy

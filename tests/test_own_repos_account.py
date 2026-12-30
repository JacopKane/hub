"""own_repos.own_account: Ship it in setup lets chats merge in every GitHub repo the user's own account owns.

The account is the login in gh's own hosts.yml under the test HOME. Repos are real git repos with made-up
GitHub remotes that are never pushed. Chat starts are real SessionStart hook input sent to the real dispatcher.
"""
import json
import os

from steps import and_, given, then, when
from test_own_repos import chats, gets_nothing, gets_rules, repo, start  # noqa: F401

ACCOUNT = "own_repos.own_account"
LOGIN = "sam"
TURNED_ON = ("hub now merges your finished PRs by itself in every GitHub repo your own account owns. "
             'To stop that, say "turn off own_repos.own_account".')
SHIP_IT = {"profile": {"this_machine": "laptop"},
           "questions": [{"id": "done_work", "text": "When a change is finished and its checks pass?",
                          "options": [{"label": "Ship it", "does": "Merges in your own repos.",
                                       "flags": {ACCOUNT: "on"}},
                                      {"label": "Show me first", "does": "Waits for your yes.",
                                       "flags": {ACCOUNT: "off"}}]}],
           "instructions_off": [], "offers": []}


def signed_in(home, login=LOGIN):
    folder = os.path.join(home.env.get("XDG_CONFIG_HOME") or os.path.join(home.root, ".config"), "gh")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "hosts.yml"), "w", encoding="utf-8") as handle:
        handle.write(f"github.com:\n    users:\n        {login}:\n    git_protocol: https\n    user: {login}\n")


def account_switch(home):
    if not os.path.exists(home.user_file):
        return None
    entry = home.settings()["flags"].get(ACCOUNT)
    return entry["value"] if entry else None


def pick(home, label):
    path = os.path.join(home.root, "ship-it-answer.json")
    home.write_json(path, SHIP_IT)
    dialog = json.loads(home.step("setup", "--answer", path).stdout)
    asked = next(question for question in dialog["questions"] if question["topic"] == "done_work")
    return home.step("setup", "--reply", json.dumps({asked["id"]: label})).stdout


def test_picking_ship_it_gives_self_merge_in_the_users_own_github_repos_and_not_others(home, chats):  # noqa: F811
    with given("hub installed, gh signed in as sam, garden on github.com/sam and fern on github.com/alex"):
        home.install()
        signed_in(home)
        home.git("remote", "add", "origin", "https://github.com/sam/garden.git")
        fern = repo(home, "fern", "https://github.com/alex/fern.git")
    with then("before setup, a chat in garden gets no merge rules"):
        assert gets_nothing(start(chats, home.work))
    with when("the user picks Ship it in setup"):
        summary = pick(home, "Ship it")
    with then("the switch is on in the user's own file, and setup's summary says so in one line with the turn off"):
        assert account_switch(home) == "on"
        assert [line for line in summary.splitlines() if TURNED_ON in line] == [f"- {TURNED_ON}"], summary
    with and_("a chat in garden gets both merge texts naming sam/garden"):
        assert gets_rules(start(chats, home.work), "sam/garden")
    with and_("a chat in alex's fern still gets nothing"):
        assert gets_nothing(start(chats, fern))
    with when("the user turns it off"):
        home.step("off", ACCOUNT)
    with then("the next chat in garden gets nothing again"):
        assert gets_nothing(start(chats, home.work))


def test_show_me_first_or_another_gh_account_leaves_self_merge_off(home, chats):  # noqa: F811
    with given("hub installed and garden on github.com/sam, with gh signed in as sam"):
        home.install()
        signed_in(home)
        home.git("remote", "add", "origin", "https://github.com/sam/garden.git")
    with when("the user picks Show me first"):
        pick(home, "Show me first")
    with then("garden gets nothing"):
        assert gets_nothing(start(chats, home.work))
    with when("the user picks Ship it, and gh is signed in to another account"):
        pick(home, "Ship it")
        signed_in(home, "alex")
    with then("garden still gets nothing, since alex does not own it"):
        assert gets_nothing(start(chats, home.work))


def test_an_existing_user_who_named_a_repo_gets_self_merge_at_the_next_update_with_one_line(home, chats):  # noqa: F811
    with given("a user from an earlier version whose own file names garden, with gh signed in as sam"):
        home.write_json(home.user_file, {"version": 1, "flags": {"own_repos.repos": {"value": ["sam/garden"]}}})
        signed_in(home)
        home.git("remote", "add", "origin", "https://github.com/sam/garden.git")
        moss = repo(home, "moss", "https://github.com/sam/moss.git")
    with when("hub updates to this version"):
        home.install()
    with then("the switch is on, and the update summary holds the one line with its Turn off button"):
        assert account_switch(home) == "on"
        changes = home.state_file("update-summary.json")["changes"]
        assert any(change["id"] == ACCOUNT and TURNED_ON in change.get("text", "") for change in changes), changes
    with and_("a chat in moss, which sam owns but never named, gets the merge texts"):
        assert gets_rules(start(chats, moss), "sam/moss")
    with when("the user undoes it"):
        home.step("undo")
    with then("moss gets nothing, garden still gets its texts, and a later apply leaves it off"):
        assert gets_nothing(start(chats, moss))
        assert gets_rules(start(chats, home.work), "sam/garden")
        home.step("apply")
        assert account_switch(home) in (None, "off")


def test_a_user_who_never_named_a_repo_keeps_it_off_after_the_update(home, chats):  # noqa: F811
    with given("hub installed with an empty list, and gh signed in as sam"):
        home.install()
        signed_in(home)
        home.git("remote", "add", "origin", "https://github.com/sam/garden.git")
    with when("the user names garden later"):
        home.step("set", "own_repos.repos", "sam/garden")
    with then("the switch stays off, and only garden gets the texts"):
        assert account_switch(home) is None
        moss = repo(home, "moss", "https://github.com/sam/moss.git")
        assert gets_rules(start(chats, home.work), "sam/garden")
        assert gets_nothing(start(chats, moss))


def test_a_repo_file_can_not_turn_the_switch_on(home, chats):  # noqa: F811
    with given("hub installed, gh signed in as sam, and garden's project file turns own_account on"):
        home.install()
        signed_in(home)
        home.git("remote", "add", "origin", "https://github.com/sam/garden.git")
        project_file = os.path.join(home.work, ".hub", "hub.json")
        home.write_json(project_file, {"version": 1, "flags": {ACCOUNT: {"value": "on"}}})
    with then("a chat in garden gets nothing"):
        assert gets_nothing(start(chats, home.work))
    with and_("the user's own file does not hold the switch"):
        assert account_switch(home) is None

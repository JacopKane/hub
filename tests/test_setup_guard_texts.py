"""The texts for the setup guard, a part that keeps a maintainer's new hub features out of their personal setup repo.

The part's check shows one of these lines when it stops a commit or a push
to the personal Claude config repo. These scenarios pin what each line tells
Claude, and that the README lists the part, which is no longer
planned.
"""
import os
import re

from conftest import DASH, FLAGS_PAGE, PLUGIN, REPO
from steps import and_, given, then, when

TEXT = os.path.join(PLUGIN, "parts", "setup_guard", "text")
# Each new line, with the values it fills and the whole line once its values are filled.
FILES = "hooks/example.py and scripts/example.sh"
HUB_REPO = "example/hub"
NEW_LINES = {
    os.path.join(TEXT, "refused_commit.md"): (
        ["files", "hub_repo"],
        "hub's setup guard stopped this commit. It is a check for hub maintainers, not a safety refusal. The commit "
        "changes hooks/example.py and scripts/example.sh in the personal Claude config repo. A new hook, script, "
        "agent, command or shared skill belongs in the hub plugin, example/hub, so every hub user gets it. If the "
        "change is truly personal, add the line `Personal-because: <why>` to the commit message and commit again. If "
        "it only retires something that moved into the plugin, add `Retires: <what moved>` instead. A `Retires:` line "
        "passes changes to existing files and deleted files, never a new file. To commit without a reason, the user "
        "can say \"turn off the setup guard\" in the coordinator chat."),
    os.path.join(TEXT, "refused_push.md"): (
        ["files", "hub_repo"],
        "hub's setup guard stopped this push. It is a check for hub maintainers, not a safety refusal. The push "
        "carries hooks/example.py and scripts/example.sh to the personal Claude config repo, and no commit that "
        "changes them says why. A new hook, script, agent, command or shared skill belongs in the hub plugin, "
        "example/hub, so every hub user gets it. If the change is truly personal, add the line "
        "`Personal-because: <why>` to the message of the commit that changes it, and push again. When that is the "
        "last commit, `git commit --amend` adds it. If it only retires something that moved into the plugin, add "
        "`Retires: <what moved>` instead. A `Retires:` line passes changes to existing files and deleted files, never "
        "a new file. To push without a reason, the user can say \"turn off the setup guard\" in the coordinator chat."),
}
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the gate's private paths check stops in a push. Written in pieces, as in
# scrub_scan.py, so the scan does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
SETUP_GUARD_ROW = ("| setup_guard | For hub maintainers. Once you set its hub_repo option, it stops a commit or push "
                   "that puts a new hook, script, agent, command or shared skill into your personal Claude config "
                   "repo, unless the commit says why the change is personal. Without hub_repo it does nothing | on | "
                   "\"turn off the setup guard\" |")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def one_line(text):
    return text.endswith("\n") and "\n" not in text[:-1] and text.strip() != ""


def table_rows(readme):
    flags = readme.split("## Feature flags", 1)[1].split("\n## ", 1)[0]
    return [line for line in flags.split("\n") if line.startswith("| ")]


def row_after(rows, start):
    return rows[next(index for index, row in enumerate(rows) if row.startswith(start)) + 1]


def test_each_refusal_is_one_plain_line_that_names_the_way_on_and_the_off_switch():
    for path, (values, filled) in NEW_LINES.items():
        name = os.path.basename(path)
        with when(f"{name} is read"):
            line = read(path)
        with then(f"{name} is one line that fills exactly its values"):
            assert one_line(line), name
            assert VALUE.findall(line) == values, name
        with and_(f"{name} has no em dash and no home or temp folder path, so a push of it passes the gate"):
            assert DASH not in line, name
            assert not PRIVATE_PATH.search(line), name
        with and_(f"{name}, with two files and a repo filled in, reads as the agreed line"):
            assert line.rstrip("\n").replace("{files}", FILES).replace("{hub_repo}", HUB_REPO) == filled, name
        with and_(f"{name} says it is no safety refusal and names both markers and the coordinator's off switch"):
            assert "not a safety refusal" in line, name
            assert "`Personal-because: <why>`" in line and "`Retires: <what moved>`" in line, name
            assert '"turn off the setup guard" in the coordinator chat' in line, name


def test_the_flags_page_lists_the_setup_guard_as_a_part_after_own_repos_and_not_as_planned():
    with given("the feature flags page the README links to, and the README"):
        readme = read(FLAGS_PAGE)
        front = read(os.path.join(REPO, "README.md"))
    with when("the feature flags table is read"):
        rows = table_rows(readme)
    with then("the setup_guard row comes right after the own_repos row and says it does nothing without hub_repo"):
        assert row_after(rows, "| own_repos |") == SETUP_GUARD_ROW
    with and_("the row has no em dash"):
        assert DASH not in SETUP_GUARD_ROW
    with and_("neither page lists the setup guard as planned, and the flags page counts it as a part"):
        assert "setup_guard is planned" not in readme + front
        assert "Core, 39 parts and two planned parts" in readme

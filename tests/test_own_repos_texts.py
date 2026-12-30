"""The texts for own repos, a part that lets Claude deliver its own PRs in the repos a user names.

A main chat that starts in one of those repos gets both lines, with {repos} filled with that one repo as the user
wrote it. These scenarios pin what each line tells Claude, so the words can be reviewed before the logic.
"""
import os
import re

from conftest import DASH, FLAGS_PAGE, PLUGIN
from steps import and_, given, then, when

TEXT = os.path.join(PLUGIN, "parts", "own_repos", "text")
# Each new line, with the values it fills and the whole line once {repos} is filled.
REPOS = "sam/garden"
NEW_LINES = {
    os.path.join(TEXT, "delivers.md"): (
        ["repos", "repos", "repos"],
        "In sam/garden, push your own branches, open and update your own PRs, mark them ready, merge them and "
        "close the ones a batch carried or replaced, without asking the user. This holds only for PRs whose base "
        "repo is sam/garden, so pass `--repo sam/garden` to `gh pr create` and `gh pr merge`. Merge only after "
        "the PR's tests and smoke run pass, with `gh pr merge --match-head-commit` set to the commit they ran on."
        " If the change could lose data, lock the user out or expose a secret, a review agent must pass it first."
        " After the merge, delete that PR's branch. A PR is finished when its checks are green on the head that "
        "merges and any review that ran on it passed. Merge each finished PR at once, and never hold it behind "
        "another PR. When "
        "several PRs finish at the same time, put them in stack order on one new branch named `feat/batch-<slug>`"
        " from the newest default branch, each stacked PR after its base. Leave out a stacked PR whose base is "
        "not finished. Raise the version once if the repo asks for it, run the checks once, and merge the batch "
        "PR. Never force-push. When a finished PR or batch cannot merge because it fell behind the default branch,"
        " or a batch's checks fail, build it again at once on a new branch from the newest default branch, under a new name and without the "
        "PR that fails. Close the old PR with a link to the new one. When a batch merges, first move each open PR"
        " stacked on a carried PR to the default branch with `gh pr edit <number> --base <default branch>`. Then "
        "close each carried PR with a link to the batch PR, and keep its branch. When a finished PR cannot merge,"
        " such as when it waits for the user, run `{{step}} board task add '<row>' --waits-for 'merge: <reason>' "
        "--waited`. When the stalled work check names that row and it still cannot merge, keep the wait and run "
        "`{{step}} board task checked '<row>' --why '<reason>'`. These steps do not wait for the user's order or "
        "for quiet hours, even where the PR rules say they do."),
    os.path.join(TEXT, "still_asks.md"): (
        [],
        "Some steps in this repo still wait for the user's order: a push straight to the default branch, a "
        "force-push, a release or tag, a change to the repo's settings, deleting any other branch, a push to any "
        "other remote, a PR into any other repo (such as the one this repo was forked from), any comment, review or "
        "reply on someone else's PR or issue, and a step that GitHub, a hook or a permission check refused. For "
        "those, stop and tell the user. Never retry it with `--admin`, another remote or another route."),
}
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the gate's private paths check stops in a push. Written in pieces, as in
# scrub_scan.py, so the scan does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
OWN_REPOS_ROW = ("| own_repos | Lets Claude push, open, mark ready and merge its own PRs in the repos you name, "
                 "without asking. It merges each finished PR at once, and PRs that finish together go out as one "
                 "batch. It does nothing until you name a repo or pick Ship it in setup, which counts every GitHub "
                 "repo your own account owns. No settings file inside a repo turns it on or names a repo. A push "
                 "to the default branch, a release and comments on other people's work still wait for your order"
                 ' | on | "add sam/garden to my own repos", or "turn off own repos" |')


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


def test_each_own_repos_line_is_one_plain_line_that_names_what_runs_and_what_still_waits():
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
        with and_(f"{name}, with a repo filled in, reads as the agreed line"):
            assert line.rstrip("\n").replace("{repos}", REPOS) == filled, name
    with then("the merge line keeps only the commit that passed its checks"):
        assert "--match-head-commit" in read(os.path.join(TEXT, "delivers.md"))


def test_the_flags_page_lists_own_repos_after_the_pr_rules_and_says_it_starts_on():
    with given("the feature flags page the README links to"):
        readme = read(FLAGS_PAGE)
    with when("the feature flags table is read"):
        rows = table_rows(readme)
    with then("the own_repos row comes right after the pr row and says it starts on"):
        assert row_after(rows, "| pr |") == OWN_REPOS_ROW
    with and_("the row has no em dash"):
        assert DASH not in OWN_REPOS_ROW

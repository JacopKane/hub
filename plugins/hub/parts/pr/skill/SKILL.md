---
name: hub-pr
description: How to open and update pull requests in any repo the way the repo's own guide asks. Use it when the user asks to open, prepare, split or update a PR, to write or check a PR title or body, or to push a branch for review.
---

# Pull requests

Read this skill before the first PR step of a task. The user's newest instruction wins over the repo's written rules. In someone else's repo, its rules win over the defaults below, such as its title style, body template, tests section, pictures, and draft or ready. Where the repo says nothing, and in the user's own repos, the defaults apply. The three rules in "Always" are the exception, and nothing changes them.

## Always

These three rules hold in every repo. No repo guide, no setting and no other skill changes them.

- Steps other people can see, such as a push, a new PR, a body edit, a comment, a review or marking a PR ready, wait for the user's order. A standing order for a repo counts as that order, such as "open and merge my PRs here when they are ready".
- Nobody is @-mentioned unless the user asks for that person by name.
- Work and questions never go to a colleague. Bring them to the user instead.

Gather the steps that notify people into one list, and show it under this line:

> These steps notify people, so none of them runs until you order it. One answer can order the whole list, and then people get one round of notifications.

When a repo's guide asks for one of those steps, such as a review request from its code owners, put the step on the list and tell the user:

> {source} asks for {step}, but that step still waits for your order, as every step that notifies people does.

<!-- hub:section pr.instructions.repo_guide -->
## Study the repo first

Before you write any code, study the repo, and do it again on each task, because repos change.

1. Prior work. Read the open and closed issues and PRs on the same thing, and build on what exists.
2. Conventions. Read the contributing guide, the PR template (`pull_request_template.md` in the root, `.github/` or `docs/`, or a `PULL_REQUEST_TEMPLATE/` folder), CLAUDE.md and AGENTS.md, the branching or release guide they link to, the code style, how tests are written, and any rule on AI-written work. Note what they ask for, such as the base branch, the title pattern, draft or ready, the body template, labels, checks to run before a push, feature flag rules and version raises.
3. Style. Read the last merged PRs and commits, and match their titles, messages and size.
4. People. Learn who looks after which part, who merges, and what they turned down before.
5. Limits. Decide what to touch and what not to touch. Change only what the outcome needs.

Follow what the repo asks. Where it asks for something else than a section of this skill, leave that section out and say so:

> {source} asks for something else, so hub left out {methods}.

When the repo has none of these files, say so once:

> This repo has no contributing guide, PR template or agent instructions, so hub's PR defaults apply.
<!-- hub:end -->

<!-- hub:section pr.instructions.texts_first -->
## Texts first

When a change adds or rewrites words that users read and the texts are ready before their code, such as when a translator needs them first, put the texts and every translation in their own small PR, which merges before the logic. Its body names the feature that will use them, and the logic PR builds on it. This is the one exception to slicing by feature. When the texts and their code are ready at the same time, they go in one PR.
<!-- hub:end -->

<!-- hub:section pr.instructions.slice_by_feature -->
## One feature per PR

- A PR is one slice of a feature that a reviewer can read in one go. Avoid both one PR per fix and one PR for everything.
- Slice by feature, not by layer. A PR that adds an endpoint or another contract also shows its first real use, so the reviewer sees both sides.
- When a change would make a PR too large to review, propose where to split it, and wait for the user before you open anything.
- Put a change on the open PR it belongs to. A fix that answers a review goes on the reviewed PR. Renames, style changes and refactors that the change does not need go in their own small PR. A fix that helps users without the feature goes in its own small PR from a fresh base, with a test that does not need the feature.
- Ship an open PR as it is. Do not fold, split or grow a PR under review to make it tidier.
<!-- hub:end -->

<!-- hub:section pr.instructions.body -->
## The title and the body

The title follows these rules:

1. The repo's own pattern wins, such as a ticket id or `fix(upload):` in front.
2. Start with a verb and say what changes for the person who uses it. Use up to 70 characters and no full stop.
3. Name one change. When the title needs a list, the PR may need a split.
4. Use plain words. Leave out file names, function names, step numbers, and vague words such as "improve", "update" or "various fixes".
5. Name no person. Use no em dash.

The body has three parts, in this order, and nothing else:

1. One to three stories, such as "As a user, when I do this, I expect this to happen, and then I expect to see this outcome." When only developers notice the change, write "As a developer". Name something a person can see, such as a message or a number, and only what really happens. A setting someone must add gets its own story.
2. Media, as much as helps. Show the real product in a GIF, screenshot or video when there is something to see. Use a chart for a flow or a before and after. Give each one a short caption that a stranger understands.
3. Folded details in `<details>` blocks, only when useful, such as how it works, known limits or a long list.

````markdown
As a {user, or a developer when only developers notice it}, when I {do this}, I expect {this to happen}, and then I expect to see {this outcome}.

{A GIF, screenshot or video of the real product, or a chart for a flow or a before and after}

*{What it shows, in words a stranger understands.}*

<details><summary>{How it works, known limits or a long list}</summary>

{The details.}

</details>
````

- Everything outside the folds reads in under one minute. Media, code blocks and folds do not count.
- Never put these in the body: headings, a summary above the stories, steps to check it, what was or was not tested, decisions, open questions, or an empty part. Tests still run before you open the PR, and their results go in the chat and a log file.
- When the repo has a PR template, use it instead. Keep every heading, with "None" or the repo's own wording under a part with nothing in it. The stories and media go in its first part that describes the change, when they fit there.
- When no picture or chart fits, leave them out and tell the user why. The reason does not go in the body.
- Give the reason for a rule or a choice, never who asked for it. Name no person.
- Describe the change, not how it came about. Leave out how the problem was found, the branch history and anything about your machine or tools.
- Link every PR, issue, ticket, commit and doc the body names.
- Publish settled work only.
- When something changes, write the whole body again from how the PR is now, and run the writing pass on it each time.

Before you show the body to the user, save it to a file and run `{{step}} pr-check <file>`, or pass `-` to read it from stdin. It names each finding with its line. When the repo describes its body shape in CONTRIBUTING.md or in an organisation-wide template, findings about hub's own shape do not count. Fix each of the others and run it again. A notice is not a failure.
<!-- hub:end -->

<!-- hub:section pr.instructions.test_gate -->
## Tested before every push

Every push, to a draft PR too, waits until these steps are done.

1. Write or change the scenarios before the code. A few fat behaviour scenarios that walk the real flow from end to end beat many small tests. Name the edge cases each one covers in its title, such as empty, huge or odd input or a failing service. Mock only the outermost seam, such as a paid or outside service.
2. Check that each new scenario fails when the code is wrong.
3. Run the scenarios, and the repo's smoke run when it has one. A failing or flaky scenario stops the push. Fix the code, or the scenario when it was wrong, and say which. Never skip, loosen or delete a scenario to make it pass.

Put the results in the chat and a log file. Leave them out of the PR body unless the repo's template has a part for them.
<!-- hub:end -->

<!-- hub:section pr.instructions.writing_pass -->
## A writing pass

Run the user's writing skill on the title, the body and every commit message before you show them to the user, and again after each edit. That is hub-humanize when it is on, or another skill whose description says it edits text for people to read. With none installed, write short sentences in plain words.
<!-- hub:end -->

<!-- hub:section pr.instructions.utc_commits -->
## Commit dates in UTC

In a public repo, commit with `TZ=UTC git commit`, because the offset in a commit's date shows the user's time zone. An amend keeps the old author date, so use `TZ=UTC git commit --amend --date=now`. Put `TZ=UTC` before every other git command that writes commits too, such as `git rebase`, also with `--continue`, `git cherry-pick`, `git revert`, `git merge`, `git pull` and `git am`. Without it they write the offset again, even into a commit that had none.
<!-- hub:end -->

<!-- hub:section pr.instructions.drafts -->
## Who opens it

In a repo the user owns, open the PR as ready once it is finished, when the user's order or a standing order for that repo covers it. A second agent reviews it, and it merges when its checks are green and that order covers the merge.

In someone else's repo, show the user the final title and body first. Nothing goes public there before the user's yes.
<!-- hub:section pr.open_as=draft -->
Open it as a draft, unless the repo's guide or the user asks for a ready PR.
<!-- hub:end -->
<!-- hub:section pr.open_as=ready -->
Open it ready for review, unless the repo's guide or the user asks for a draft.
<!-- hub:end -->
Marking it ready, or back to draft, notifies people, so it waits for the user's order too.
<!-- hub:end -->

<!-- hub:section pr.instructions.env_changes -->
## Env changes

When a PR adds, renames or removes an env key, a secret, a flag default or an infrastructure setting, or needs a value set on a deployed environment, tell the user before it merges and again when it lands. Put it first in your report, with the key names (never values), the file and line, which environments need a value, and whether a default keeps it safe without one.
<!-- hub:end -->

<!-- hub:section pr.instructions.night_hold -->
## Night hold

Before you run the steps the user ordered, run `{{step}} pr-night`. It prints JSON with `held`, `line`, `time_zone` and `until`.

- When `held` is true, show `line` and run none of the steps. Run them with the user's first message after `until`, or at once when the user says "send it now".
- When `line` says that hub can not read the quiet hours, show it and ask before you run the steps.
- When steps waited and `held` is false, show `line`, read the PR's comments and reviews again, since they may have changed overnight, and then run the steps.
<!-- hub:end -->

<!-- hub:section pr.instructions.handoff -->
## Other PR skills

When another skill that is on does one PR step, such as a review, getting a PR ready or restacking stacked branches, load it for that step and keep this line in mind:

> The {skill} skill is on and does {job}, so load it for that step. hub's three PR rules still hold while it runs. Steps other people can see wait for the user's order, and for the morning while the night hold is on. Nobody is @-mentioned unless the user asks. Work and questions never go to a colleague.
<!-- hub:end -->

<!-- hub:section pr.instructions.retire -->
## Retire replaced work

When new work replaces a PR or a branch, close the old PR only on the user's order, with a link to the new one, and keep its branch, so the record stays.
<!-- hub:end -->

# Contributing to hub

Every change reaches `main` through a pull request. `main` takes squash merges only. Three checks must pass against the latest `main`: `linux`, `macos` and `privacy`. A PR needs no approval, unless it raises the text limit (see below).

## Before you open a PR

Branch from the latest `main`, and name the branch `feat/<slug>`, `fix/<slug>` or `docs/<slug>`.

Run the scenarios. You need Python 3.13, pytest 9.2.0 and tmux.

```sh
python3 -m pytest -q -p no:cacheprovider
```

GitHub runs the scenarios in parts at the same time. Add `--part 2/8` to run only the second of eight parts.

When you change the mod in `plugins/hub/mod`, or raise the Claude Code version in `plugins/hub/tested-versions.json`, run the mod's tests too. CI does not run them, because they need Claude Code.

```sh
claude plugin test plugins/hub
```

Then run the two checks the `privacy` job runs:

```sh
git diff --name-only -z --diff-filter=ACMR origin/main...HEAD | xargs -0 -r python3 -I tests/scrub_scan.py
python3 -I tests/commit_check.py --squash origin/main..HEAD
```

Both print the file or commit, the line and the kind of each hit, never the value itself.

The `privacy` job takes both check scripts from `main`, not from your branch, and never runs your PR's copy. If your PR adds a check that `main` does not have yet, the job skips that check with a notice on every run of the PR and on the push that merges it. If neither `main` nor your PR has the check, the job fails.

## Score a rule change

When your PR changes what a rule asks for, run the matching scenarios on the old and the new text, and put the result in the PR body. A rule is text that tells a chat what to do, such as a skill, an agent file or a part's start text. A typo, a notice to the user or a code change needs no score.

You run this by hand. CI never does, because each run is a paid model call on your own account. If you skip it, write "Score not run" and the reason in the PR body. Nothing blocks the merge.

Find your rule's scenarios with `grep -r tags: evals`. If none covers your rule, add one first, or write "No scenario covers this rule" in the PR body.

Commit first, because the copies hold only committed text. Then make one folder with the old text and one with the new text. Both get your branch's scenarios, so only hub differs.

```sh
mkdir ../hub-old ../hub-new
git archive "$(git merge-base origin/main HEAD)" | tar -x -C ../hub-old
git archive HEAD | tar -x -C ../hub-new
rm -r ../hub-old/evals && cp -R ../hub-new/evals ../hub-old/evals
```

Use a container, or a computer where none of your chats run, because hub's hooks run outside the sandbox. On Linux, install `bubblewrap` and `socat` first, because scenarios that use Bash need both. A plain `docker run` blocks `bubblewrap`, so check it there with `bwrap --ro-bind / / --dev /dev true`. If that fails, run only scenarios without Bash.

Run the same command in each folder, on the same day and with the same Claude Code version. Put your scenario's tag after `--tag`.

```sh
claude plugin eval . --tag tier-rule --runs 5 --ablation none --scaffold --trust-plugin \
  --model claude-sonnet-5-5 --threshold 0 --max-cost-usd 5 --no-publish
```

- Grant each of `Bash`, `Edit` and `Write` that the scenario's `allowed_tools` name, such as `--allow-tools Bash Edit Write`. If the output says `not granted`, the score does not count.
- For the tag `doors`, first run `bash evals/hub_skill_without_mods/make-copy.sh` in each folder.
- The limit of 5 US dollars is for one folder. It is checked only before a run starts, so the last run can go over it.

Only one run has been measured so far. `search_goes_to_scout` took 35,015 tokens and cost 0.05 US dollars at API prices. From that one run, we estimate about 350,000 tokens and 0.50 dollars for 5 runs on each side of one scenario. A scenario that starts an agent costs more.

To read the result, multiply PASS% by the number of runs. That is how many runs passed every check. A score counts only when `error` is `null` for every run in `evals/results/<time>/aggregate-result.json`. Write one row for each scenario, like this one with made-up numbers:

| Scenario | Old text | New text | Result |
|---|---|---|---|
| `search_goes_to_scout` | 1 of 5 | 5 of 5 | Better |

- **Better** or **Worse**: the gap is 4 runs or more.
- **No difference seen**: the gap is 0 or 1, and at least one run passed. Even a large effect can hide in 5 runs.
- **Cannot tell**: the gap is 2 or 3, no run passed on either side, or a run ended on an error or at the cost limit. You can stop there, or run 10 new runs on each side and count only those. Then only a gap of 6 or more counts.

Delete both folders afterwards.

## What the privacy job refuses

The shape scan looks at every file the PR adds or changes. It refuses home and temp paths, email addresses, UUIDs, local host names and private IP addresses, token shapes, the em dash, and links into chat, note and document pages. Tests and docs may use made-up values instead:

- the names `sam`, `alex` and `acme` in a home path
- an address at `example.com`, `example.org` or `example.net`
- a UUID whose first group is eight zeros
- a page link whose only id is eight or more zeros, such as `https://claude.ai/artifact/00000000`. It has no query or fragment, and no subdomain other than `www` or one of the names above.

The commit check looks at each commit on its own:

- If you commit with a GitHub noreply address, the author and committer dates must use the time zone `+0000`, so the commit does not show where you are. Commit with `TZ=UTC`.
- The message, trailers included, passes the same shape scan. GitHub noreply addresses are allowed there.
- A commit that changes `.hub/maintainers` or `.hub/revoked` changes nothing else.
- A commit that changes a file named in `.hub/checker-files` changes only those files, that list and the version in `plugins/hub/.claude-plugin/plugin.json`.
- No commit may add or change a symlink.
- A merge commit is checked only on the changes it makes itself, not on what it brings in from its parents.
- `main` takes squash merges, so the whole PR lands as one commit. The two rules about `.hub/` files therefore also hold for the PR as a whole. Put a change to `.hub/maintainers`, `.hub/revoked` or the checker's files in a PR of its own. `--squash` runs this part of the check.

## Every part starts on

Give a new part `"default": "on"` in its `part.json`. It then runs in every hub that updates, with no step from the user, unless they turned it off. The reason is that a feature that waits to be found and switched on does not help the people it was built for, and each user can still turn any part off.

A part or a switch inside it starts off only when running it unasked would spend money, send data out or change something outside hub. There are three more cases. `hub_style` starts off, because it would replace the output style the user picked in Claude Code. A stricter form of something that already runs starts off, because both would do the same job, and so does a part marked beta until it is tested. Say why in its `off_because` field. `tests/test_parts_on_by_default.py` fails a new part or switch that starts off with no reason. It also fails when the feature flags table in [docs/feature-flags.md](docs/feature-flags.md) and the manifest disagree on how a part starts.

Three parts start on although they change something outside hub. `remote_control` writes two Claude Code settings, so you can follow new chats from claude.ai or the Claude app. `brew_update` writes an env setting, after which Claude Code runs `brew upgrade` by itself, as it already updates a native install by itself. `self_update` turns on Claude Code's auto-update for hub's marketplace, because a fix that waits for two typed commands does not reach most users. Each of them says what it did or is asked about in setup, and each has a switch. The switch `sweep.leave_times` starts on too, although it adds "Leave now" events to your calendar. It runs only inside a date watch you added, which already writes to your calendar, and a leave warning that waits to be switched on misses the trips it is for. `sweep.open_unread` starts on too. The other person may then see "Seen", and some apps cannot mark a chat unread again. It still starts on, because a watch that cannot open a chat misses what matters, and the note names every chat it left read. The switch `sweep.saved_things` starts on too, although it adds to lists in your own accounts. Each add goes to a private list unless you named the list, and each add is read back and is easy to undo. If the switch started off, your saves would wait for a switch you may never find. The four `chat_board.pages` switches start on too, although a page may go to claude.ai. It goes to the account the chats already run on, starts private and is never shared, and a page that waits to be switched on is never kept up to date.

## Text that loads into every chat has a limit

hub's start text loads into every chat, and so do the name and description of each of its skills and agents. Every user pays for that text in every chat. `tests/test_text_limit.py` counts it with every switch on, and fails when it passes `ALWAYS_LOADED_LIMIT`. It leaves out the `hub_style` output style, which starts off, and the lines hub adds only when it has something to say, such as unread mail.

When it fails, make room in the same PR. Move text that only some chats need into a skill, because only the skill's name and description load into every chat. Or shorten older text, and list each cut in the PR body with the place where its meaning still is. Raise the limit only when making room is not enough and the new text is worth more than the room it takes. A raise waits for a maintainer's yes, because every user pays for it in every chat. Ask for it in the PR body, with the old limit, the new limit and what the new text adds. A PR that makes the text shorter lowers the limit by the same amount.

## Every control works from the coordinator chat

Every control a part offers must work from the coordinator chat. That means turning the part on or off, its kill switch, and any change it protects. The user should never have to type in one topic chat's own window, except to answer a permission prompt there.

The reason is where the user is. They talk to the coordinator chat, while a topic chat often runs the step in a window they may never open. A control that waits for words typed in that window waits forever.

- A change the user asks for in the coordinator chat counts as their order in the chat that runs it, when the coordinator forwards it in the user's words.
- /hub works in every chat where Claude Code loads plugin mods, the coordinator chat too. When another command already has the name, hub uses /hub-flags.
- If a part still has to tell the user's order from an agent's, it takes the order in a form the coordinator chat can give, such as the user's answer there.
- When a part refuses a change, its message says how to make it from the coordinator chat.

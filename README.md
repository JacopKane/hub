# hub

[![CI](https://github.com/JacopKane/hub/actions/workflows/ci.yml/badge.svg)](https://github.com/JacopKane/hub/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Autonomous AI, for the brave.**

You talk to one chat. It passes your orders to the chats and agents that do the work, follows each job to its end, and brings back only what needs you.

hub is an open source plugin for Claude Code. It is for people who run several Claude Code chats at once. The coordinator chat is the main purpose of hub. It is on by default and waits until you name one chat HUB with `/rename HUB`. From then on you talk only to the coordinator chat, and every other chat takes its orders from it. Permission prompts still need you in that chat's own window. With only one chat, the coordinator changes nothing for you.

```
claude plugin marketplace add JacopKane/hub
claude plugin install hub@hub
```

hub is early software for macOS and Linux, and an update can break things. The current version is in [plugin.json](plugins/hub/.claude-plugin/plugin.json).

![A terminal recording of three chats. The user writes to HUB, "Order emails show the wrong currency. Fix it, and update the help page." HUB sends the currency fix to API and the help page to DOCS. Both answer, and HUB shows one result. API fixed the currency in the order emails, and DOCS updated the help page.](docs/media/routing.gif)

*One request reaches the two chats that own the work, and one result comes back. The chats are invented and the model's replies are scripted.*

## What works today and what is planned

- You can already use the coordinator chat, mail between chats, the status band, the pull request rules, seven agents, the chat board, writing rules, the first-run setup, a learn skill, and a switch for every part except core.
- The on-demand sweep is planned, where hub's own reader agents read your sources for you. Its texts are in this repo, but you cannot turn it on yet. The sweep's first part, the reply watch, is on. A schedule job of yours reads where replies land, and hub tells you each new reply once. The date watch is on too. A schedule job of yours reads your messages in Chrome and adds to your calendar the dates you agreed to, and hub tells you once which dates it added and which it did not. If a later message in that thread moves or cancels the date, the job moves or deletes its event too.

## What you get

One request runs through the first five parts below. The web shop in it is invented. It has three chats, named SHOP, API and DOCS. API has the code that sends the order emails, DOCS has the help page, and SHOP has the order page.

### One chat you talk to

You write to HUB, "Order emails show the wrong currency. Fix it, and update the help page." HUB splits the request by topic and sends each part, in your words, to the chat that owns it.

```mermaid
flowchart LR
    You -->|"your request"| HUB
    HUB -->|"Order emails show the wrong currency. Fix it"| API
    HUB -->|"update the help page"| DOCS
    API -->|"a question or a result"| HUB
    DOCS -->|"a question or a result"| HUB
    HUB -->|"only what needs you"| You
```

HUB is told to do none of the topic work itself, so it stays free for your next message. A short job with no chat of its own goes to a subagent, a helper that HUB starts for that one job.

### Questions come back to the same chat

API finds that old orders were saved without a currency, and it needs a decision from you. HUB shows the whole question, with each option, what it leads to and what API recommends. Your answer goes back to API.

### Public steps wait for your yes

API is ready to push the fix and open a draft pull request, and DOCS is ready to push the help page. HUB shows these steps in one list. You say "send all three", and people get one round of notifications.

hub's pull request rules are on by default. They tell Claude to hold pushes, new pull requests, comments and reviews until you order them. They are instructions that Claude follows, not a lock. New pull requests open as drafts. By default these steps also wait from 22:00 to 07:00. You can change the hours or turn the wait off.

The coordinator also names where a state comes from. When it asks you to merge, push or delete because of a state, such as "CI passes on #12, merge it?", it adds its check, such as "Checked: gh pr view 12". If hub has no record of that check since the owning chat last started, merged or pushed, the question comes with a "Not checked" notice. The notice blocks nothing. A stricter switch makes the coordinator check once and ask again instead. It starts off.

### A closed chat still gets its message

SHOP needs to know about the fix, but it is closed. API leaves a note, and SHOP hears about it when it starts. A running chat gets a notice and finishes its current step first. Scripts can leave notes too, such as a nightly check. A note never counts as your yes.

HUB can also send a chat a recurring job, such as a check every Monday morning. A job can also set its own pace inside a range you approve once, such as every 2 to 24 hours. The chat it runs in picks each next run from what the last one found. A wider range needs your Add again. A job starts only after you pick Add in a dialog, and it goes out only while HUB runs. If the chat is closed when the job is due, hub opens it and closes it again when the job is done, unless you typed in it or it asked to stay open. Say "turn off coordinator.schedule" to stop all recurring jobs.

### One status covers every job

Ask HUB how things are going. You get one table, and each row names the task, its chat, its state and what comes next.

| Task | Chat | State | Next step |
|---|---|---|---|
| Currency in order emails | API | Waiting on you | Your yes to mark the pull request ready |
| Help page update | DOCS | Done | None |
| Currency on the order page | SHOP | Running | Try it with an old order |

A job on the board that has not moved for 4 hours is sent to the chat that owns it, in one message with that chat's other open jobs. A job that waits on something outside the board, such as CI, gets 8 hours. An order that HUB marks because somebody waits for it gets 1 hour, and `coordinator.task_sweep.waited_hours` changes that. HUB gets a job only when that chat leaves it with no result or has closed. If it still has no result after that, an alarm follows. A question that holds up work, such as a stuck order of yours, comes to you as a dialog right away. Any other question goes on a list, and the open ones come as a dialog when you are back after being away. The settings `coordinator.task_sweep.unchanged_hours` and `coordinator.task_sweep.outside_hours` change those two waits. It is told to call a job that builds something for you done only when it was checked on real data and the result reached you. While HUB is idle, a small check runs every five minutes. It uses no model and wakes HUB only for something new. While you are here, that is a question that has waited for hours. While you are away, it is only a new question that holds up work. A wake also brings HUB's other reminders, such as idle chats and the roadmap. The setting `coordinator.task_sweep.periodic.every_hours` sets how long a question waits first, and "turn off the periodic check" stops the check.

### Your other chats stay in view

The status band is a few rows above the prompt and one row under it. It shows how many unread notes wait for this chat, the newest change or offer, and your other chats with their questions and tasks. In the coordinator chat, the number also counts the notes for you. Say "turn off the chat board" to leave your other chats out.

The rows below the top one fold away after three minutes. Alarms stay, and all rows stay while you are away.

Under the prompt, one more row lists the claude.ai pages (artifacts) that your chats published in the last two days, newest first. Each title links to its page when your terminal supports links. Otherwise the address follows the title. The row shows only when your own status line leaves room for it. Titles show on a shared screen and in a recording too, so say "turn off the pages row" before you share your screen.

![Above the prompt, the top row lists the chats SHOP, DOCS and API and one unread note. The two rows below say that DOCS is updating the help page and API is fixing the currency in order emails.](docs/media/band.png)

*The status band with the chat board on, for the invented web shop.*

### Work goes on when a drive comes back

When a chat's work stops because a drive is missing or was unplugged, the chat runs `wait drive` with the drive's name and what to continue. hub's periodic check looks every five minutes. Once the drive is mounted, it sends the work back to that chat, or to the coordinator chat when that chat has closed. On a Mac, a wait made while the drive is mounted counts only that drive, not another drive with the same name. It fires once that drive has left and come back. If the Mac cannot read when the drive appeared, it fires at the next check instead. Any other wait counts the first drive with that name. Say "turn off the drive wait" to stop it.

### Each job can go to a model that fits it

A simple search does not need the most expensive model. hub has seven agents.

| Model | Agents | How they start |
|---|---|---|
| Haiku | scout counts and searches | On |
| Sonnet | researcher reads, and worker carries out an exact plan | On |
| Opus | builder, reviewer, planner and critic do the work that needs judgement | On |

More agents is not always better. For work that goes step by step, one chat often does best. The tier rule tells Claude which agent fits which job.

### A script gets its key, and the chat sees only the name

You store a key once, in your own Terminal. It goes into your keychain on macOS or your keyring on Linux, and the prompt shows nothing while you paste.

```
~/.local/state/claude-hub/store-key WEATHER_API_KEY
```

When a script needs the key, the chat runs the script with it. If the script prints the key, the chat sees `[WEATHER_API_KEY hidden]`. When a key is missing, the chat tells you what it is for, where to create it and which line to run, and it is told never to ask for the key itself. On a Mac, the chat can also open a window for the key, and it is told to ask you first. The window says what the key is for and where to get it. The chat gets the name and the length from it, never the key. To change a key, run the same line with `--replace` at the end. To remove one, say "remove the weather key" in the chat. You can list, use and remove your keys from a phone. Storing or changing one needs the computer. [SECURITY.md](SECURITY.md) says what this does not protect.

## What starts on

Thirty-eight parts start on, and you turn off what you do not want. Among them are the coordinator, mail, the chat board, the status band, the pull request rules, the seven agents, the working rules, the main chat file, the key store, private chats, the learn skill, and core, which holds the settings. hub's own list leaves core out of its count.

A feature that waits to be found and switched on does not help the people it was built for. So an update also turns parts on with no step from you, and a part you turned off stays off.

The hub style starts off, because it would replace the output style you picked in Claude Code. Own repos starts off too, because it lets Claude push and merge its own PRs without asking you. Two smaller switches start off as well. One is the stricter check described above, which holds a question back. The other saves your replies as drafts on other platforms, which sends the text out of hub.

On the first run, hub reads your setup on your own machine. Then a small Haiku agent picks at most three questions, and hub adds one about Remote Control. You get them in one dialog, and your answers can turn parts on or off. When your own rules name your field and experience, setup notes them so that questions fit you. An engineer reads which process holds the data and how it can fail. Anyone else reads plain words. Setup may also offer a part that is off, which stays off until you say yes. After that, the tuner can turn off a check whose warnings you keep going past, but no part that comes with hub uses this yet. It never turns a part on.

Two parts keep a chat's context small. This helps because each step of a chat reads its whole context again.

- Path rules give the rules for UI, tests or docs only when a chat first reads or changes a matching file.
- The context budget asks an agent to hand back at a safe point when its context grows big. It also asks the main chat to hand big reading jobs to agents, and warns you and the chat when the chat keeps auto-compacting. It also tells a chat when one step adds far more than a normal read.

## Install

You need Claude Code and Python 3.11 or newer, on macOS or Linux. hub is tested with Claude Code 2.1.319 and 2.1.346. On another version its setup check adds a note, and on an older Python it shows a warning.

1. Install the plugin.

   ```
   claude plugin marketplace add JacopKane/hub
   claude plugin install hub@hub
   ```

2. Start a new chat and answer the setup questions. hub's parts show only in chats you start after the install.
3. Type `/rename HUB`.
4. Open one more chat for each topic. Two topics are enough to start.
5. Send your next request only to HUB.

hub updates itself. It turns on Claude Code's auto-update for hub's marketplace without asking, and tells you so in one line. Claude Code then installs new versions in the background during a chat, and chats you start later use them. So a new version runs on your machine before you read what changed. If you do not want that, say "turn off self_update", and hub changes only when you update it. A chat that is already open can still install one last update.

To update hub by hand, run these two commands and then start a new chat.

```
claude plugin marketplace update hub
claude plugin update hub@hub
```

To remove hub, tell Claude "uninstall hub". hub removes its links and puts back the settings it changed. If hub's agents had taken the place of your own, yours go back too. Your hub settings file stays, so you can install hub again later. If hub had turned on auto-update for its marketplace, hub turns that off too, and auto-update stays off after you uninstall hub. After a new install, say "turn on self_update" if you want it back.

## Switch parts on and off

![A terminal recording. The user types "turn off the status band" and the band goes away. Then the user types "undo that" and it comes back.](docs/media/switch-parts.gif)

*Switching a part off in plain words, then undoing it.*

Tell Claude what to change in plain words.

```
"what does hub have on?"      list the parts and their flags
"turn on the hub style"       switch a part on
"turn off the status band"    switch a part off
"undo that"                   take back the last change
"what did hub change?"        list recent changes with their ids
"turn off texts first"        switch a smaller rule inside a part
"check the hub setup"         check the setup
```

Each change shows in one line with an undo. hub keeps your choices in `~/.config/claude-hub/hub.json`, and its working files in its own folder under `~/.local/state/`. A repo can bring its own settings in `.hub/hub.json`. Inside that repo they win over yours, even for a part you turned off. They can not turn off the state files guard or the setup guard, or add exceptions to them. Nor can they turn on own repos or name a repo for it. Your own settings for one repo go in `.hub/hub.local.json`, which wins over both. Own repos is the exception. Only your own file turns it on or names a repo, so a local file can not turn it off for one repo either. Claude can change any of them for you, a protection too. The one exception is the state files guard. Only you, or the coordinator chat when your newest message there names the guard and holds no word that could take it back, such as no, keep or undo, can turn it off or undo a change to it. A word like that in another answer of the same question dialog stops it too. While no coordinator chat runs, the chat you type in can do it the same way. A background chat that is not the coordinator can not. This is a check and not a lock. Setup and the tuner never lower a protection or change a hub value you set yourself. A chat adds a repo to own repos only when your own words ask for it, such as "add sam/garden to my own repos". That is a check and not a lock too, so a chat that writes your settings file itself gets past it.

## Known limits

- Permission prompts still need you in their own window.
- If you use `CLAUDE_CONFIG_DIR` for a second Claude Code settings folder, each folder keeps its own links to hub's agents and skills. A part you switch in one folder changes in the other folder the next time hub applies there. When each folder has its own plugin copy, that happens at the latest when a new chat starts there. When both share one plugin copy through `CLAUDE_CODE_PLUGIN_CACHE_DIR`, say "apply hub's settings" in a chat in the other folder. hub writes its Claude Code settings, such as the output style, only in the folder where it first wrote them.
- The status band and the `/hub` menu need a Claude Code that loads plugin mods, which are add-ons that can change its screen. Without them, plain words still switch parts and uninstall hub.
- hub can restart an open chat only in iTerm2 or tmux. A background chat needs neither.
- Own repos changes what Claude is told, not what Claude Code allows. Your own permission rules and hooks still stop a push or a merge.
- In auto mode, no part may change a message or an agent call, because auto mode may then give no verdict. If one does, hub refuses the call and names the part to turn off.

## How hub compares

hub runs inside Claude Code as a plugin, with one of your own chats as the coordinator. These tools also help you run several coding agents. Each description follows the tool's own page, read on 2026-12-02.

| Tool | What it says it is | License |
|---|---|---|
| [Claude Code agent view](https://code.claude.com/docs/en/agent-view) | One screen that shows what every session is doing and which ones need you | Part of Claude Code |
| [Claude Code agent teams](https://code.claude.com/docs/en/agent-teams) | Several Claude Code instances that work as a team. Experimental and off by default | Part of Claude Code |
| [cmux](https://github.com/manaflow-ai/cmux) | A macOS terminal with vertical tabs and notifications for coding agents | See its repo |
| [CCManager](https://github.com/kbwo/ccmanager) | A session manager for Claude Code and other coding agents | MIT |
| [Happy](https://github.com/slopus/happy) | One app to run Claude, Codex and Grok | MIT |
| [T3 Code](https://github.com/pingdotgg/t3code) | Control of Claude Code, Codex and more from a computer or phone | MIT |
| [CloudCLI](https://github.com/siteboon/claudecodeui) | Claude Code and other agents on mobile and web | AGPL-3.0 |

## Feature flags

<details>
<summary>Core, 39 parts and one planned part, and how they start</summary>

| Part | What it does | Starts | To switch it, say |
|---|---|---|---|
| core | Holds the settings, the dispatcher and the private words list. The PR body check, `pr-check`, looks for those words and names the line. Nothing checks commits, PR titles, comments or files for them | on | Always on |
| tuner | Sets hub up on the first run and may offer a part that is off. After that, it checks whether agents hand back after hub's context reminders, and offers to turn off a reminder that few of them follow. That needs your yes. It can also turn off a warning you keep going past, though no part that comes with hub uses this yet | on | "turn off the tuner" |
| hub_style | An output style with a status block, short replies and linked sources. It starts off because it would replace the output style you picked in Claude Code | off | "turn on the hub style" |
| humanize | Hands writing work to your own writing skill, or says how to add one | on | "turn off humanize" |
| learn | A skill that turns a correction into one lasting rule in your own Claude folder, so you never say it twice. When that folder has a git remote, it is told to ask you first. If you have your own learn skill, it is told to hand the job to yours. It writes no hooks into your Claude Code settings unless you say "turn on learn hooks". With the coordinator on, it also keeps each rule it writes in the project ledger, with when the rule applies and your words. It looks at the rule again when the same correction comes back, when you object to the rule, or after 60 days, and says whether the rule hurt, had no effect or is unclear. It is told never to change a rule without your yes. Say "turn off learn lessons" to stop only that. With the coordinator on, it also keeps a short list of what you struggle with, want, aim for and lean toward, in your own words, and the coordinator passes each line that fits into the briefs it sends. Say "turn off learn picture" to stop only that | on | "turn off learn" |
| pr_gif | A skill for a GIF or an image in a PR body or comment. It records the real product, checks every frame that differs from the one before for private data, uploads the file as a GitHub attachment after you order it, and embeds it with a caption | on | "turn off pr_gif" |
| path_rules | Rules for UI, tests or docs, loaded the first time a matching file is opened | on | "turn off the path rules" |
| working_rules | Start text with rules for shared links, questions, reading, writing and delivery. Its rule to save your replies as drafts on other platforms starts off, because that sends the text out of hub. Say "turn on save reply drafts" to use it | on | "turn off the working rules" |
| main_chat_file | Adds a file of your own to the start text of each main chat, `~/.claude/main-chat.md` unless you set another path. Subagents never get it, so rules that only the main chat needs stay out of their context. While the default path holds no file, it adds nothing and the doctor stays quiet. Teammates in split panes are not tested | on | "turn off the main chat file" |
| pr | Rules and a skill that tell Claude how to work on pull requests in any repo. It follows the repo's guide, puts texts first, keeps one feature per PR, tests before each push and uses a fixed body shape. It holds steps that notify people for your order, and by default from 22:00 to 07:00 until morning | on | "turn off the PR rules" |
| own_repos | Lets Claude push, open, mark ready and merge its own PRs in the repos you name, without asking. No settings file inside a repo turns it on or names a repo. A push to the default branch, a release and comments on other people's work still wait for your order | off | "turn on own repos", then "add sam/garden to my own repos" |
| setup_guard | For hub maintainers. Once you set its hub_repo option, it stops a commit or push that puts a new hook, script, agent, command or shared skill into your personal Claude config repo, unless the commit says why the change is personal. Without hub_repo it does nothing | on | "turn off the setup guard" |
| scout | A small, cheap agent for one mechanical job (Haiku) | on | "turn off scout" |
| researcher | A read-only agent for reading docs, pages and code (Sonnet, medium effort) | on | "turn off researcher" |
| worker | An agent that carries out an exact plan (Sonnet, medium effort) | on | "turn off worker" |
| builder | An agent for work that needs judgement (Opus, high effort) | on | "turn off builder" |
| reviewer | A read-only agent for code and text review (Opus, high effort) | on | "turn off reviewer" |
| planner | An agent for plans and specs that writes only the plan file (Opus, high effort) | on | "turn off planner" |
| critic | A read-only agent for reviews where a miss is expensive (Opus, high effort) | on | "turn off critic" |
| sweeper | An agent that reads one source for a sweep, leaves it as it found it, and hands back what matters (Sonnet, medium effort) | off | Planned |
| tier_rule | Start text that says which agent tier fits a job | on | "turn off the tier rule" |
| context_budget | Tells a chat or an agent when its context gets big, and the main chat when the ledger or memory outgrows its limits. When a chat keeps auto-compacting, or has too little room between compactions, it warns you and the chat at the next start. The band of every chat also shows which chat keeps compacting, until it stops. Say "turn off the compaction loop" to stop only that. It also tells a chat when one step adds far more than a normal read. Say "turn off the step jump reminder" to stop it | on | "turn off the context budget" |
| state_files | Refuses a new notes, findings, progress or other working-state file in a project's Claude folder, and points the chat to the ledger or memory instead. You can allow such a file with hub's set command typed outside a chat, or in your own words to the coordinator chat. While no coordinator chat runs, any chat you type in can do it | on | "turn off the state files guard" |
| away_guard | Tells a chat when you are away, so it keeps working while a question waits. It never holds a question | on | "turn off the away guard" |
| knowledge_only | Reminds the chat to explain shared material and change nothing | on | "turn off knowledge only" |
| coordinator | One chat you talk to, which forwards work and relays questions. It starts when you name a chat HUB with /rename HUB. While it runs, other chats send their questions to it and open no dialog of their own. Say "turn off the question guard" to stop that. An update turns it on too, unless you had turned it off. When it asks you to merge, push or delete because of a result such as passing checks, it names its check, or the question shows a "Not checked" notice. When you type the name of a row that waits on you, such as "deck order: swap it", hub records your answer and tells the coordinator which chat gets your words. A bare yes or ok never picks a row, and a message from another chat or an agent never counts as yours. Reopen undoes a wrong match, and defer puts a row off until a date or a time. Say "turn off answer match" to stop that. While steps wait on each other, a reply after a change ends with one sentence for each change, on what started, ended or can start now, and what needs you now. After you were away, one line counts the changes instead. Say "show the map" to see what comes next, and "show all steps" to see every step. When a chat ends and leaves steps on the roadmap, HUB asks you whether to resume it, drop the steps or keep them. Say "turn off the roadmap" to stop only these lines. Steps still wait, an early answer still does not count as a yes, and /hub board roadmap still shows the drawing. When no live chat owns the work, it brings back the closed chat that owned it instead of starting a new one. That chat opens behind the tab you are looking at. When hub closes the tab you are looking at, the view goes back to the coordinator. Say "turn off return focus" to stop that. It does not leave a chat it started or gave work to sitting idle. It gives that chat its next step, or closes it safely with chats dispose and tells you in one line, without asking you first. A chat stays open when closing it would lose something that a later chat could not continue, and chats keep records why for up to 12 hours. Say "turn off the idle sweep" to stop only the reminders about idle chats, and both commands still work. Chats add and remove ledger lines with ledger append and ledger remove, which hold a lock, so two chats that write at once never lose a line. A project's first line makes its ledger. While it runs, a chat that sends one of its agents a new rule is reminded to add the rule to its section of the ledger and pass it to its other running agents. Say "turn off the rule broadcast" to stop that | on | "turn off the coordinator" |
| chat_board | Shows every chat as busy, idle, offline or needs you. Each chat's rows are work, needs you (a question you answer by the row's short name) or later, which never shows on the band. No row closes on its own. A row that an older hub closed still shows as closed, not done. When a chat ends, its rows stay under "chat ended" until someone ends them. A job that a chat proposes waits as a row until you click Add or Skip, and one line counts the blocked alarms. A chat started before an update keeps the old hub until you restart it. It also keeps the claude.ai pages (artifacts) that your chats publish, for two days, so the status band can list them | on | "turn off the chat board" |
| mail | Lets chats, scripts and the coordinator leave notes for a chat or for you. A running chat gets a notice, and a closed chat sees its notes when it starts | on | "turn off mail" |
| sweep | Tells you each new reply that a schedule job of yours saw, once, and names each folder it could not prove it read. The reply watch's job reads every place its chat's own tools can reach, such as each mail folder, spam and junk included, and the calendar. It never reads a website through a browser, never uses a scraper and changes nothing it reads. The date watch is a schedule job too. It reads your messages in Chrome, in the profile you name, and adds to your calendar each date you agreed to, were invited to or must act on. Every run reads every source. If a later message in the same thread moves or cancels one of those dates, it moves or deletes the event. Its rules let it touch only an event it added itself from that thread, and only while the event has no guests. After each run, hub tells you once which dates it added, moved or cancelled and which it did not, and why. For each event in the next 24 hours with a place, in the event or in its thread, it also adds a "Leave now" event of its own at the time to leave, with reminders for your phone, and never changes your own events. It times the trip with a route lookup when one is available, and otherwise with an estimate that it marks as one. When that event cannot be set, hub tells you at once, and the band shows an alarm until the leave time. It also tells you once about each voucher, coupon, credit or gift balance it reads for a shop you order from, with its terms and why now is a good time to use it. Entering a code and ordering stay with you. The band shows an alarm when the job is late, cannot read a folder, needs you to sign in, waits for your permission or finds a message that needs you soon. The date watch's rules say it never types, sends, opens a link or signs in. It opens unread chats, marks each one unread again where the app can, and tells you which ones it could not. It never plays a voice message. Say "turn off opening unread chats" to have it read previews only, which also stops the alarm for a message that needs you soon. While you have no date watch, the coordinator offers one when it starts. Once you turn it down, it does not offer again. The watch runs only after you pick Add. hub reads nothing itself. It works only while the coordinator chat runs. A sweep on demand, through reader agents, comes later | on | "turn off the sweep" |
| chat_names | Sends a message by chat name to the live chat of that name | on | "turn off chat names" |
| task_list | Lists each chat's agents, background jobs, questions, waits and timers with their state, and what each agent has cost so far | on | "turn off the task list" |
| drive_wait | Lets a chat wait for a missing drive. When the drive is mounted again, the work goes back to that chat, or to the coordinator when the chat has closed | on | "turn off the drive wait" |
| permission_relay | Shows the coordinator the permission prompts and auto mode blocks that wait in other chats. It approves nothing | on | "turn off the permission relay" |
| private_chat | Starts a chat that hub keeps nothing of. Claude Code saves no transcript or prompt history for it. Run `~/.local/state/claude-hub/private-chat` in your own Terminal, and add `--model`, `--permission-mode`, `--add-dir`, `--worktree` or a first prompt if you like. When the chat ends, hub deletes every Claude Code file with its id, plus the large tool outputs and plan file the chat made. Background chats it starts with `claude --bg` are private too when `claude` is the command itself or follows a `NAME=value` setting, `env`, `nohup`, `timeout`, `time`, `nice`, `caffeinate`, `exec` or `command`. Any other start is not private, such as one inside quotes, backticks, `if`, `for` or `{ }`, or one through `sudo`, `eval`, another shell, `xargs`, `npx` or a script. Neither is one with a redirect before `claude`, as in `>log claude`, or with an `env` option other than `-i` and `-u`, as in `env -C dir claude`. Neither is one after a `$'...'` string with `\'` in it, as in `echo $'don\'t'; claude -p`. Neither is one after a heredoc inside `"$(...)"` whose text has an odd number of `"`, as in a `git commit -m "$(cat <<'EOF'` message that says `Say "hi`. At the end, hub stops and removes them and deletes their files. It removes their worktrees too, unless one holds work of its own. That check covers every worktree a background chat's folder sits in. When a worktree stays, or hub cannot tell which worktree a chat used, hub still stops that chat and deletes its files and its job folder, but does not run `claude rm`, so the worktree stays. hub unlocks a worktree only when it removes it, so a kept one stays locked. When hub cannot tell which worktree a chat it could not stop still uses, it removes no worktree in that run. A worktree also stays when its chat switched it to another branch, or when it holds an ignored file that no build makes again, such as a .env or a local config. Ignored build folders, such as node_modules, .venv or dist, go with it. Hooks from other apps still see the chat | on | "turn off private chat" |
| restart | Restarts the running chats, each under its own name, and upgrades Claude Code while they are down. A restart of only some chats upgrades only when you ask for it, and any restart can skip the upgrade. It saves pop-up lines before each stop, and alerts you on macOS when the calling chat does not come back. A progress file for a status band and a list of processes that ended chats left running are optional. Steps you approve can run while the calling chat is down, before it comes back. A chat answers only for itself. When auto mode refuses its ready, that counts as its no. The chat stays open until it answers ready again. When you type in it, hub asks it again. An idle chat with nothing to lose is stopped or closed without a question. When auto mode refuses the coordinator's close of a chat, that chat stays open until you type in it. You can choose to ask every chat, or to skip the question only in a restart. When a newer Claude Code is on disk and older chats still run, it tells you once per version, in the coordinator chat or in every chat when none runs | on | "turn off restart" |
| status_band | Rows above the prompt with your other chats, every chat's tasks, unread notes, recent changes and offers, and one row under the prompt with the pages your chats published | on | "turn off the status band" |
| chat_colors | Gives each running chat in a terminal its own prompt bar color, so you can tell your tabs apart. Up to eight chats get different colors. hub runs `/color` once per chat, while the chat is idle and its prompt box is empty. A color you picked or reset stays. A resumed chat keeps its color too, unless hub gave it that color and another running chat has it now. Then hub gives it a free one. A chat after `/clear` or `/branch` is a new one, so hub runs `/color` again with the tab's color | on | "turn off chat colors" |
| remote_control | Starts every new Claude Code chat with Remote Control on, so you can follow it from claude.ai or the Claude app, and keeps the claude.ai chat link out of your commits and pull requests. It needs a Pro, Max, Ultra, Team or Enterprise plan. Setup asks about it, with On first. After setup, an update keeps it off if you set it to false yourself, and DO_NOT_TRACK or DISABLE_TELEMETRY keeps it off. In a terminal chat you named, hub also runs `/rename` with that name once per connection, so your phone shows it and not a device label. "turn off phone names" stops that. See Help and privacy | on | "turn off remote control" |
| brew_update | Lets Claude Code upgrade a Homebrew install by itself, as it already does for a native install. While claude comes from Homebrew, it sets CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE to 1 in your Claude Code settings. Setup does not ask about it. DISABLE_AUTOUPDATER or DISABLE_UPDATES keeps it off | on | "turn off brew_update" |
| self_update | Updates hub by itself through Claude Code. It sets autoUpdate to true for hub's marketplace in your Claude Code settings. Setup does not ask about it. If you set autoUpdate to false yourself, your value stays and the part is off. DISABLE_AUTOUPDATER, DISABLE_UPDATES or CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC keeps it off too, unless FORCE_AUTOUPDATE_PLUGINS is set or you turned the part on yourself. If the marketplace you installed hub from offers other plugins too, hub leaves it alone until you say "turn on self_update". Those plugins then update by themselves too. A hub that runs from a local folder is left alone. See Install | on | "turn off self_update" |
| key_store | Keeps your keys in the keychain on macOS or the keyring on Linux, and gives one to a command, so a chat sees only its name. You store a key in your own Terminal with `~/.local/state/claude-hub/store-key WEATHER_API_KEY`, and the prompt shows nothing. On a Mac, a chat can run that line with `--window` and `--for "what the key is for"`, which opens a window on the Mac's screen for the key. The chat then sees the name and the length. When no window can open, hub prints the line for your own Terminal. Nobody has tried this in a chat over SSH yet. The same line with `--replace` at the end puts a new key in its place, and a chat removes one when you say so, such as "remove the weather key". A command runs with it as `~/.local/state/claude-hub/with-key WEATHER_API_KEY -- ./weather.sh`, and hub hides the key in what the command prints. It is not a lock. Any program that runs as you can read the keys, as with a `.env` file. A command that cuts the key up, breaks it over lines, changes or encodes it in another way, writes it to a file or sends it away can still show it. A deny rule of your own, such as one for `git push`, may miss that command behind with-key. On Linux it needs the `secret-tool` command, which is in the package libsecret-tools on Debian and Ubuntu and in libsecret on Fedora and Arch. It also needs a running keyring, and hub is tested with GNOME Keyring. Another one, such as KeePassXC, can look empty while it is locked, so unlock it before you store or remove a key. A server or a container often has none, and then hub stores nothing and says so. While you store no key, it only adds one skill to each chat's list. When you turn it off or uninstall hub, your keys stay in the keychain or keyring | on | "turn off the key store" |
| computer_control | Lets a chat use your Mac apps through the computer tools, without Claude Desktop. The tools reach every app in the Mac's app folders except the ones you block. No app is blocked at the start, Terminal included, so a chat can type in the terminal where Claude Code runs, past Claude Code's own permission checks. Say "block TextEdit in the computer tools" to block an app, and "unblock TextEdit" to lift the block. A block covers only hub's computer tools. The block list's log and hub's history keep which chat changed it and when, so undo takes it back. It needs [cua-driver](https://github.com/trycua/cua) 0.79.3 in /Applications. On a chat's first computer call, hub starts its own cua-driver, bounded away from the blocked apps, on a private socket, with telemetry off. It stops the driver when the chat ends. hub blocks no step until you turn a block on, such as "block send buttons in Mac apps". There are blocks for permission and trust buttons, payment buttons, send buttons, ways into System Settings, restarting or locking the Mac, password fields, shortcuts, web links, force-quitting an app the tools did not open, cua-driver from Bash and unblocking apps without your words. You can also block words of your own, such as Delete. While the Bash block is off, a chat can run cua-driver itself, past the block list. A block being off is not a permission, and chats are told to leave payments, passwords and codes to you. To keep an app out for good, add it to `~/.local/state/claude-hub/computer-never.json`, such as `{"apps": [{"name": "Mail", "bundle_id": "com.apple.mail"}]}`. Only an edit of that file takes it off. A refused step is not tried another way. Without cua-driver, with another version, or on Linux, it adds no tools | on | "turn off computer control" |

sweeper is planned, and with it the sweep on demand. Its row shows what it will do, but you cannot turn it on yet.

Most parts have smaller switches inside them, such as an agent's model and effort. They switch the same way.

</details>

## Help and privacy

Report a bug or ask a question in [GitHub issues](https://github.com/JacopKane/hub/issues). Report a security problem as [SECURITY.md](SECURITY.md) says.

hub sends no telemetry and opens no network connection of its own. Its first-run setup reads your setup on your own machine, and the setup agent runs in Claude Code like any other chat. Your field and experience, if hub noted them, are in `~/.config/claude-hub/profile.json` on your machine, and each new chat gets them in one line. Say "take my background out of hub" to remove them.

The remote_control part is on by default and turns on Claude Code's Remote Control, so you can follow new chats from claude.ai or the Claude app, also on a phone. While a chat is connected, Claude Code keeps its transcript on Anthropic's servers so your phone or browser can show it (see the [Remote Control docs](https://code.claude.com/docs/en/remote-control#connection-and-security)). If you do not want it, pick Off in setup or say "turn off remote control". Skipping that setup question counts as On. If you remove the plugin without saying "uninstall hub" first, Remote Control stays on for new chats and the chat link stays out of commits.

In a terminal chat you named, hub also has Claude Code send that name to claude.ai, so your phone can show it. "turn off phone names" stops only that.

While Remote Control is connected, Claude Code also sends the chat's prompt bar color to claude.ai, and that includes a color hub picked. The [commands docs](https://code.claude.com/docs/en/commands) say so under `/color`. "turn off chat colors" stops hub from picking colors.

A private chat keeps less, but not nothing. Its scratchpad folder stays, and so do copies outside hub, such as backups and sync tools. Hooks from other apps still see it. If you connect Remote Control, Anthropic's servers keep a copy. If the chat and its launcher both stop at once, for example after a power cut, the next chat that starts deletes its files. A chat that came from `/clear`, or that still had background chats or a worktree, keeps its files, and hub's doctor names it.

## License

MIT. See [LICENSE](LICENSE).

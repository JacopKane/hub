# What hub does

[Back to the README](../README.md)

This page holds the full detail of each part that the README shows. [Feature flags](feature-flags.md) lists every part and how it starts.

## What works today and what is planned

- You can already use the coordinator chat, mail between chats, the status band, the pull request rules, seven agents, the chat board, writing rules, the first-run setup, a learn skill, and a switch for every part except core.
- The notes folder keeps copies of your CLAUDE.md, rules, skills and output styles, and of each project's ledger and memory notes, in `hub/texts` inside your notes folder (`~/Notes` unless you choose another). A notes app such as Obsidian can show them, and a sync tool such as Syncthing can take them to your phone. With no notes folder it does nothing, and it never makes one. The copies are for reading. An edit made in a copy stays in it and does not change the real file.
- The on-demand sweep is planned, where hub's own reader agents read your sources for you. Its texts are in this repo, but you cannot turn it on yet. The sweep's first part, the reply watch, is on. A schedule job of yours reads where replies land, and hub tells you each new reply once. The date watch is on too. A schedule job of yours reads your messages in Chrome and adds to your calendar the dates you agreed to, and hub tells you once which dates it added and which it did not. If a later message in that thread moves or cancels the date, the job moves or deletes its event too.

## What you get

One request runs through the first five parts below. The web shop in it is invented. It has three chats, named SHOP, API and DOCS. API has the code that sends the order emails, DOCS has the help page, and SHOP has the order page.

### One chat you talk to

The coordinator chat is on by default and waits until you name one chat HUB with `/rename HUB`. With only one chat, the coordinator changes nothing for you.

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

HUB can also send a chat a recurring job, such as a check every Monday morning. A job can run just one time instead, right after you pick Add. A job can also set its own pace inside a range you approve once, such as every 2 to 24 hours. The chat it runs in picks each next run from what the last one found. A wider range needs your Add again. A job starts only after you pick Add in a dialog, and it goes out only while HUB runs. If the chat is closed when the job is due, hub opens it and closes it again when the job is done, unless you typed in it or it asked to stay open. Say "turn off coordinator.schedule" to stop all scheduled jobs.

### One status covers every job

Each reply to a message you typed ends with one table. Each topic has a line with its badge and its name, the questions that wait on you come first, each with what its recommended answer does, and the other topics follow with their state and next step.

| | Now |
|---|---|
| 🟦 | **API** |
| | ↳ Mark the currency pull request ready? Yes marks it ready for review, due today |
| 🟩 | **DOCS** |
| | Help page update, done |
| 🟨 | **SHOP** |
| | Currency on the order page, running. Next: try it with an old order |

A job on the board that has not moved for 4 hours is sent to the chat that owns it, in one message with that chat's other open jobs. A job that waits on something outside the board, such as CI, gets 8 hours. An order that HUB marks because somebody waits for it gets 1 hour, and `coordinator.task_sweep.waited_hours` changes that. HUB gets a job only when that chat leaves it with no result or has closed. If it still has no result after that, an alarm follows. A question that holds up work, such as a stuck order of yours, comes to you as a dialog once HUB has handled your message, one topic per dialog. Only a question whose late answer would lose money, data or a date comes first. Any other question goes on a list, and the open ones come as a dialog when you are back after being away. The settings `coordinator.task_sweep.unchanged_hours` and `coordinator.task_sweep.outside_hours` change those two waits. It is told to call a job that builds something for you done only when it was checked on real data and the result reached you. While HUB is idle, a small check runs every five minutes. It uses no model and wakes HUB only for something new. While you are here, that is a question that has waited for hours. While you are away, it is only a new question that holds up work. A wake also brings HUB's other reminders, such as idle chats and the roadmap. The setting `coordinator.task_sweep.periodic.every_hours` sets how long a question waits first, and "turn off the periodic check" stops the check.

### Your other chats stay in view

The status band is a few rows above the prompt and one row under it. It shows how many unread notes wait for this chat, the newest change or offer, and your other chats with their questions and tasks. In the coordinator chat, the number also counts the notes for you. Say "turn off the chat board" to leave your other chats out.

The rows below the top one fold away after three minutes. Alarms stay, and all rows stay while you are away.

Under the prompt, one more row lists the claude.ai pages (artifacts) that your chats published in the last two days, newest first. Each title links to its page when your terminal supports links. Otherwise the address follows the title. The row shows only when your own status line leaves room for it. Titles show on a shared screen and in a recording too, so say "turn off the pages row" before you share your screen.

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

When a script needs the key, the chat runs the script with it. If the script prints the key, the chat sees `[WEATHER_API_KEY hidden]`. When a key is missing, the chat tells you what it is for, where to create it and which line to run, and it is told never to ask for the key itself. On a Mac, the chat can also open a window for the key, and it is told to ask you first. The window says what the key is for and where to get it. The chat gets the name and the length from it, never the key. To change a key, run the same line with `--replace` at the end. To remove one, say "remove the weather key" in the chat. You can list, use and remove your keys from a phone. Storing or changing one needs the computer. [SECURITY.md](../SECURITY.md) says what this does not protect.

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

# hub

[![CI](https://github.com/JacopKane/hub/actions/workflows/ci.yml/badge.svg)](https://github.com/JacopKane/hub/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

hub - a multi-agent system Claude plugin

hub turns Claude Code into a small team that you run from one chat. Each kind of job goes to an agent on a fitting model, so a simple search need not run on the most expensive one. Steps that other people would see, such as a push or a comment, wait for your order. You turn on one part at a time, and every change has an undo. hub is open source under the MIT license.

The coordinator chat is the main purpose of hub, so it is on by default in Claude Code. It waits until you name one chat HUB with /rename HUB. From then on you talk only to the coordinator chat, and every other chat takes its orders from it. Permission prompts still need you in that chat's own window. With one chat, nothing changes.

hub is at version 0.20.12. It is early software, so expect changes that break things.

## What works today and what is planned

- Working today are the settings file and its switches, a first-run setup, the status band, agent tiers, writing rules, and the coordinator chat with a chat board.
- Still planned is a sandbox command.

## What you get

### The right model for each job

hub comes with seven agents. Each one has its own model and effort, so a job runs on the model that fits it.

- scout (Haiku) does one mechanical job, such as a count or a search.
- worker and researcher (Sonnet, medium effort) carry out an exact plan or read docs, pages and code.
- builder, reviewer, planner and critic (Opus, high effort) handle judgement work, code and text review, plans, and reviews where a miss is expensive.

More agents is not always better. For work that goes step by step, one chat often does best. The tier rule tells the main chat which tier fits a job, and to do a quick check itself instead of starting an agent. scout is on from the start, and you turn on the others when you want them.

Claude Code's own agent teams, still experimental, run teammates in parallel inside one session. hub does less in parallel. It adds ready model tiers and one coordinator across all the chats you run.

### One chat you talk to

The coordinator passes your words to the chat that owns each topic. It brings their questions back to you and follows each job to its end. It does no topic work itself, and hub refuses topic edits, test runs and commits in that chat. The status band above the prompt shows your other chats. The chat board, which starts off, shows each chat as busy, idle, offline or needs you.

### Nothing public without your yes

The PR rules are on by default. They tell Claude to hold every step other people can see, such as a push, a new PR, a body edit, a comment or a review, until you order it. Claude gathers these steps into one list, so one answer sends them all and people get one round of notifications. New PRs open as drafts. By default the steps also wait from 22:00 to 07:00, and you can change those hours or turn the hold off. The agents that build, plan and review are told never to do a public step themselves. They send back the exact text or command, and you decide.

### Adopt one part at a time

Only 8 parts start on. On the first run, hub reads your setup on your own machine. Then a small Haiku agent asks at most three questions in one dialog and turns on a small starting set. After that you switch parts in plain words, and each change shows in one line with an undo. Say "uninstall hub", and hub removes its links and puts back the settings keys it changed.

### Cheap context

Each step of a chat reads its whole context again, so a small context saves on every step.

- Path rules give the rules for UI, tests or docs only when a chat first reads or changes a matching file, so they cost nothing until then.
- The hand-back cap keeps an agent's report under 200 words by default, so the main chat reads less.
- The context budget asks an agent to hand back at a safe point when its context grows big. It also asks the main chat to hand big reading jobs to agents.

All three start off, and you turn them on when you need them.

### Clearer questions and replies

The question check opens a question dialog only when it carries what you need to answer it. The link check sends a reply back once when it names a PR, issue or ticket without a link.

## Quick start

1. Install hub. You need Claude Code and Python 3.11 or newer, on macOS or Linux.

   ```
   claude plugin marketplace add JacopKane/hub
   claude plugin install hub@hub
   ```

2. Start a new chat. hub offers its setup there and turns on a small starting set.
3. Name the chat you will talk to with /rename HUB. Open one more chat for each topic.
4. Ask "what does hub have on?" to see the parts, and "undo that" to take back a change.

## Install

You need Claude Code and Python 3.11 or newer, on macOS or Linux. hub is tested with Claude Code 2.1.319. On other versions, hub's setup check shows a warning, and the message queue sends each message at once instead of holding it.

```
claude plugin marketplace add JacopKane/hub
claude plugin install hub@hub
```

Then start a new chat, because hub's agents and parts show only from the next chat. hub offers its setup there. A small Haiku agent reads your setup, asks a few questions in one dialog, and turns on a small starting set. Ask Claude "what does hub have on?" to see what it turned on. To remove hub, tell Claude "uninstall hub". hub removes its links and puts back the settings keys it changed. Your settings file stays, so you can install hub again later.

To update hub, run these two commands and then start a new chat:

```
claude plugin marketplace update hub
claude plugin update hub@hub
```

## Switch parts on and off

![Tell Claude in plain words to turn a part off, and hub switches it. Say "undo that", and the part comes back.](docs/media/switch-parts.gif)

Tell Claude what to change in plain words. For example:

```
"what does hub have on?"      list the parts and their flags
"turn on humanize"            switch a part on
"turn off the status band"    switch a part off
"undo that"                   take back the last change
"what did hub change?"        list recent changes with their ids
"turn off texts first"        switch a smaller rule inside a part
"check the hub setup"         check the setup
```

Each change shows in one line with an undo. hub keeps your choices in `~/.config/claude-hub/hub.json`, and its working files in its own folder under `~/.local/state/`. Only you can lower a protection, with `/hub`. When Claude tries to lower one, hub refuses and Claude asks you. Claude can raise a protection at any time.

Known limits:

- `/hub` and the status band are optional extras. They work where Claude Code loads plugin mods. Without the mod, plain words still switch parts and uninstall hub. Lowering a protection, pinning a value and taking or declining an offer need `/hub`.
- Restarting chats from hub works only in iTerm2 or tmux.

## How hub compares

This chart places hub 0.14 and 22 other tools by the marks on hub's comparison page, checked on 2026-11-09. Each axis covers six columns of that page. A Yes counts 1 and a Part counts a half. The hub point shows its plan, because some of its marks are still being built.

```mermaid
quadrantChart
    title Features by group, from the comparison marks
    x-axis Less chats and approvals --> More
    y-axis Less setup and safety --> More
    quadrant-1 Both
    quadrant-2 Setup first
    quadrant-3 Less of both
    quadrant-4 Chats first
    hub 0.14 plan: [0.90, 0.92]
    Claude Code native: [0.55, 0.61]
    Warp Oz and Factories: [0.61, 0.55]
    T3 Code: [0.75, 0.58]
    cmux: [0.83, 0.33]
    GitHub Agent HQ: [0.54, 0.50]
    Herdr: [0.58, 0.42]
    Vibe Kanban: [0.55, 0.29]
    Conductor: [0.61, 0.25]
    Happy: [0.58, 0.20]
    CloudCLI: [0.47, 0.25]
    Synapse A2A: [0.47, 0.15]
    A2A protocol: [0.42, 0.03]
    CCManager: [0.22, 0.36]
    MCP Agent Mail: [0.36, 0.31]
    EggAI: [0.25, 0.17]
    eggai-clutch: [0.27, 0.06]
    ECC: [0.08, 0.70]
    nono: [0.08, 0.64]
    sandbox-runtime: [0.08, 0.57]
    CC Switch: [0.06, 0.50]
    wshobson agents: [0.10, 0.42]
    attested-delivery: [0.10, 0.13]
```

The x axis counts the coordinator chat, the board of chats, approvals in one place, remote approval, notifications and messages between chats. The y axis counts setup and tuning, switches and presets, sandbox, safety gates, protection of its own config and cheap-model routing. Some points are moved a little, so that names do not overlap or run off the edge. A few marks rest on a blog, a PR text or code that was not read. The table marks those as unverified.

<details>
<summary>The tools in the chart</summary>

| Tool | What it is | License or price | Overlap with Claude Code |
|---|---|---|---|
| hub 0.14 | An open-source Claude Code plugin, still being built | MIT, free | High (board, messaging, first relay layer) |
| Claude Code native | Anthropic's own agent, with agent view, Remote Control, Channels and messages between sessions | Paid plans, Pro $17 to Ultra $200 a month | Itself |
| Vibe Kanban | A kanban board where each issue runs a coding agent | Apache-2.0, free | Some |
| Conductor | A closed Mac app that runs agents in parallel workspaces. Its remote approval details are unverified | Free locally, paid cloud (prices unverified) | Some |
| CCManager | A terminal app that lists worktrees and their sessions | MIT, free | Some |
| Happy | A phone, web and desktop client for Claude Code. Its coordinator and board marks are unverified | MIT, voice is paid | High |
| CloudCLI | A self-hosted web and mobile interface for Claude Code | AGPL-3.0, cloud from EUR 7 a month | Some |
| cmux | A Mac terminal with an agent sidebar and a feed of waiting prompts. Its remote approval mark is unverified | GPL-3.0 app, BUSL-1.1 web, paid tiers | High |
| GitHub Agent HQ | GitHub's view that assigns cloud agents per repo | Copilot plans (billing unverified) | Some |
| Warp Oz and Factories | Warp's cloud agent runs, with a router and factory files | Client AGPL-3.0, Factories from $20 | Low |
| ECC | A very large plugin of skills, hooks and profiles. Its messaging and routing marks are unverified | MIT, free | Some |
| wshobson/agents | A plugin marketplace of agents in four model tiers | MIT, free | Some |
| CC Switch | A desktop app that switches providers and configs | MIT, free | Low |
| MCP Agent Mail | An MCP server with inboxes and file leases on one machine | MIT with an OpenAI and Anthropic rider | Some |
| A2A protocol | An open standard for agents to send each other tasks | Apache-2.0, free | Low |
| Synapse A2A | A Python wrapper that lets terminal agents message each other | MIT | High |
| sandbox-runtime | Anthropic's process sandbox, behind Claude Code's /sandbox | Apache-2.0 | Same |
| nono | A Rust sandbox that also signs instruction files | Apache-2.0 | Some |
| attested-delivery | A plugin marketplace repo that pins plugins and signs its catalog | Apache-2.0 | Some |
| T3 Code | Desktop, web and phone apps that run coding agents in threads | MIT, free | High |
| Herdr | A terminal workspace that shows which agents need you | Apache-2.0, the name is not licensed | High |
| EggAI | A Python SDK for agents on a Kafka or Redis message bus | MIT | None |
| eggai-clutch | A small Python library for agent pipelines on EggAI | MIT | None |

</details>

## Feature flags

<details>
<summary>Core and all 35 parts, and how they start</summary>

| Part | What it does | Starts | To switch it, say |
|---|---|---|---|
| core | Holds the settings, the dispatcher and the private words list | on | Always on |
| tuner | Sets hub up on the first run, then turns off what you keep ignoring and offers what you need | on | "turn off the tuner" |
| hub_style | An output style with a status block, short replies and linked sources | off | "turn on the hub style" |
| humanize | Hands writing work to your own writing skill, or says how to add one | off | "turn on humanize" |
| pr_gif | A skill for a GIF or an image in a PR body or comment. It records the real product, checks each frame for private data, uploads the file as a GitHub attachment and embeds it with a caption | on | "turn off pr_gif" |
| link_check | Sends a reply back once when it names a PR, issue or ticket without a link, or a local file the terminal can not open | off | "turn on the link check" |
| path_rules | Rules for UI, tests or docs, loaded the first time a matching file is opened | off | "turn on the path rules" |
| working_rules | Start text with rules for shared links, questions, reading, writing and delivery | off | "turn on the working rules" |
| pr | Rules and a skill that tell Claude how to work on pull requests in any repo. It follows the repo's guide, puts texts first, keeps one feature per PR, tests before each push and uses a fixed body shape. It holds steps that notify people for your order, and by default from 22:00 to 07:00 until morning | on | "turn off the PR rules" |
| own_repos | Lets Claude push, open, mark ready and merge its own PRs in the repos you list, without asking. A push to the default branch, a release and comments on other people's work still wait for your order | off | "turn on own repos" |
| scout | A small, cheap agent for one mechanical job (Haiku) | on | "turn off scout" |
| researcher | A read-only agent for reading docs, pages and code (Sonnet, medium effort) | off | "turn on researcher" |
| worker | An agent that carries out an exact plan (Sonnet, medium effort) | off | "turn on worker" |
| builder | An agent for work that needs judgement (Opus, high effort) | off | "turn on builder" |
| reviewer | A read-only agent for code and text review (Opus, high effort) | off | "turn on reviewer" |
| planner | An agent for plans and specs that writes only the plan file (Opus, high effort) | off | "turn on planner" |
| critic | A read-only agent for reviews where a miss is expensive (Opus, high effort) | off | "turn on critic" |
| tier_rule | Start text that says which agent tier fits a job | off | "turn on the tier rule" |
| context_budget | Tells a chat or an agent when its context gets big, and the main chat when the ledger or memory outgrows its limits | off | "turn on the context budget" |
| handback_cap | Keeps an agent's report under a word cap | off | "turn on the hand-back cap" |
| live_notes | Gives each agent the chat's live notes file, so new rules reach it | off | "turn on live notes" |
| away_guard | Tells a chat when you are away, so it keeps working while a question waits. It never holds a question | off | "turn on the away guard" |
| knowledge_only | Reminds the chat to explain shared material and change nothing | off | "turn on knowledge only" |
| question_check | Opens a question dialog only when it carries enough context to answer | off | "turn on the question check" |
| chrome_lock | Lets one chat at a time drive Chrome | off | "turn on the Chrome lock" |
| sentry_write_gate | Experimental. Asks before a Sentry tool changes what the team sees | off | "turn on the Sentry gate" |
| slack_write_gate | Experimental. Lets a chat read Slack but never post | off | "turn on the Slack gate" |
| coordinator | One chat you talk to, which forwards work and relays questions. It starts when you name a chat HUB with /rename HUB. An update turns it on too, unless you had turned it off | on | Turn it off in `/hub` |
| chat_board | Shows every chat as busy, idle, offline or needs you | off | "turn on the chat board" |
| chat_names | Sends a message by chat name to the live chat of that name | off | "turn on chat names" |
| task_list | Lists each chat's agents, background jobs, questions, waits and timers, with their state and cost so far | off | "turn on the task list" |
| permission_relay | Shows the coordinator the permission prompts waiting in other chats. It approves nothing | off | "turn on the permission relay" |
| queue | Holds a message to an idle chat for a short time, so two quick messages wake it once | off | "turn on the queue" |
| restart | Restarts the running chats, each under its own name | off | "turn on restart" |
| status_band | Rows above the prompt with your other chats, every chat's tasks, recent changes and offers | on | "turn off the status band" |
| remote_control | Starts every new Claude Code chat with Remote Control on, so you can follow it from claude.ai or the Claude app, and keeps the claude.ai chat link out of your commits and pull requests. It needs a Pro, Max, Ultra, Team or Enterprise plan. Setup asks about it, with On first. After setup, an update keeps it off if you set it to false yourself, and DO_NOT_TRACK or DISABLE_TELEMETRY keeps it off. See Help and privacy | on | "turn off remote control" |

Each part also has smaller switches inside it, such as an agent's model and effort. They switch the same way.

</details>

## Help and privacy

Report a bug or ask a question in [GitHub issues](https://github.com/JacopKane/hub/issues). Report a security problem as [SECURITY.md](SECURITY.md) says. hub sends no telemetry and opens no network connection of its own. Its first-run setup reads your setup on your own machine. The remote_control part is on by default and turns on Claude Code's Remote Control. While a chat is connected, Claude Code keeps its transcript on Anthropic's servers so your phone or browser can show it (see the [Remote Control docs](https://code.claude.com/docs/en/remote-control#connection-and-security)). If you remove the plugin without saying "uninstall hub" first, Remote Control stays on for new chats and the chat link stays out of commits.

## License

MIT. See [LICENSE](LICENSE).

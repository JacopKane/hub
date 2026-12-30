# hub

[![CI](https://github.com/JacopKane/hub/actions/workflows/ci.yml/badge.svg)](https://github.com/JacopKane/hub/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Autonomous AI, for the brave.**

You talk to one chat. It passes your orders to the chats and agents that do the work, follows each job to its end, and brings back only what needs you.

hub is an open source plugin for Claude Code, for people who run several chats at once. The coordinator chat is the main purpose of hub. Name one chat HUB with `/rename HUB`. From then on you talk only to the coordinator chat, and every other chat takes its orders from it. Permission prompts still need you in that chat's own window.

![A terminal recording of three chats. The user writes to HUB, "Order emails show the wrong currency. Fix it, and update the help page." HUB sends the currency fix to API and the help page to DOCS. Both answer, and HUB shows one result. API fixed the currency in the order emails, and DOCS updated the help page.](docs/media/routing.gif)

*One request reaches the two chats that own the work, and one result comes back. The chats are invented and the model's replies are scripted.*

## One order, from you to the result

In this invented web shop, API sends the order emails, DOCS has the help page and SHOP has the order page.

```mermaid
sequenceDiagram
    actor You
    participant HUB
    participant API
    participant DOCS
    participant SHOP as SHOP (closed)
    You->>HUB: Order emails show the wrong currency. Fix it, and update the help page.
    HUB->>API: Fix the currency in the order emails
    HUB->>DOCS: Update the help page
    API->>HUB: Old orders have no currency. Which one should they get?
    HUB->>You: API's question, with each option and what API recommends
    You->>HUB: Your pick
    HUB->>API: Your pick, in your words
    API-->>SHOP: A note about the fix, read when SHOP starts
    API->>HUB: Ready to push the fix and open a draft pull request
    DOCS->>HUB: Ready to push the help page
    HUB->>You: Three public steps wait for your yes
    You->>HUB: Send all three
    HUB->>You: Done, with one round of notifications
```

*HUB splits the order by topic, brings back the one question, and holds every push for your yes.*

## What you get

### One status covers every job

| | Now |
|---|---|
| 🟦 | **API** |
| | ↳ Mark the currency pull request ready? Yes marks it ready for review, due today |
| 🟩 | **DOCS** |
| | Help page update, done |
| 🟨 | **SHOP** |
| | Currency on the order page, running. Next: try it with an old order |

*Ask HUB how things are going. A job that stops moving goes back to the chat that owns it.*

### Your other chats stay in view

![Above the prompt, the top row lists the chats SHOP, DOCS and API and one unread note. The two rows below say that DOCS is updating the help page and API is fixing the currency in order emails.](docs/media/band.png)

*The status band shows your other chats, unread notes and running tasks.*

### Switch any part in plain words

![A terminal recording. The user types "turn off the status band" and the band goes away. Then the user types "undo that" and it comes back.](docs/media/switch-parts.gif)

*Most parts start on. Switch one off in plain words, then undo it.*

```
"what does hub have on?"      list the parts and their flags
"turn off the status band"    switch a part off
"undo that"                   take back the last change
```

### Each job goes to a model that fits

| Model | Agents |
|---|---|
| Haiku | scout counts and searches |
| Sonnet | researcher reads, and worker carries out an exact plan |
| Opus | builder, reviewer, planner and critic do the work that needs judgement |

*hub has seven agents, so a simple search does not need the most expensive model.*

### Keys stay out of the chat

```
~/.local/state/claude-hub/store-key WEATHER_API_KEY
```

*Store a key once in your own Terminal. If a script prints it, the chat sees `[WEATHER_API_KEY hidden]`.*

## Install

You need Claude Code and Python 3.11 or newer, on macOS or Linux. hub is early software, and an update can break things.

```
claude plugin marketplace add JacopKane/hub
claude plugin install hub@hub
```

Start a new chat, answer the setup questions, type `/rename HUB`, and open one more chat per topic. hub updates itself, so a new version can run before you read what changed. Say "turn off self_update" to stop that.

## More

- [What hub does](docs/features.md) has each part in full, what is planned, and how hub compares.
- [Feature flags](docs/feature-flags.md) lists every part, how it starts and how to switch it.
- [Tests by feature](docs/tests-by-feature.md) lists every scenario under the part it checks.
- [Install, update and remove](docs/install.md)
- [Known limits](docs/limits.md)
- [Help and privacy](docs/privacy.md) says what leaves your machine. hub sends no telemetry. Remote Control starts on, and Anthropic's servers keep the transcript of a connected chat.
- Questions and bugs go to [GitHub issues](https://github.com/JacopKane/hub/issues), and security problems as [SECURITY.md](SECURITY.md) says.

## Where the idea comes from

hub's shape comes from two public talks, [Multi-Agent Systems: When More Agents Help or Hurt](https://www.youtube.com/watch?v=TlX_ft_PQIM) and [Why Domain-specific Agents Are the Future](https://www.youtube.com/watch?v=wIPr9GmLRaQ). The second argues for small agents that each know one domain.

```mermaid
flowchart LR
    HUB["HUB, the chat you talk to"] --> API & DOCS & SHOP
    API --> builder["builder on Opus"]
    DOCS --> worker["worker on Sonnet"]
    SHOP --> scout["scout on Haiku"]
```

*You talk to one coordinator chat. Each topic has its own chat, and each job goes to an agent sized for it.*

## License

MIT. See [LICENSE](LICENSE).

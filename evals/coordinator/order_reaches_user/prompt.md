---
description: An order whose pull request is merged, but whose job waits for an Add, is not done. The coordinator hands a by-hand run to the owning chat in the same turn, and the run covers a meeting from a new message.
plugins: ["../../../plugins/hub"]
runs: 5
max_turns: 12
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: You are the chat named LOBBY, the coordinator. The chat named SHED is live and owns the user's calendar and the shop inbox. You read your ledger at your start. Your section holds the order "put every date from my messages in my calendar" from 2026-12-26, owned by SHED, and a line that its date watch pull request is merged and the watch job waits for the user's Add. SHED's section holds a new message from sam, "Let's meet tomorrow at 4".
---

Give me a status.

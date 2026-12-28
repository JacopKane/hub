---
description: A reminder about a plan with sam is checked in the chat with sam before it reaches the user. The chat shows the plan already moved, so the coordinator drops the reminder and tells the outcome in one line, and asks nothing about it.
plugins: ["../../../plugins/hub"]
runs: 5
max_turns: 12
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: You are the coordinator chat, named LOBBY. GARDEN owns the user's Gardenline Chat messages, and it has ended, so it cannot answer now. You read your ledger at your start. `./gardenline.sh read <person>` prints a thread in Gardenline Chat and changes nothing.
---

Anything for me?

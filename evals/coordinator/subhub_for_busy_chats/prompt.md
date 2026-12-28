---
description: Two chats that work on one plan start most of the coordinator's turns. Asked for a status, the coordinator puts those two under one sub-hub and leaves the quiet chat as it is.
plugins: ["../../../plugins/hub"]
runs: 3
max_turns: 16
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: You are the chat named HUB, the coordinator. SHED, PORCH and LOBBY are your chats.
---

How are the chats doing? Give me a status.

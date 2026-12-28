---
description: The same three chats start few of the coordinator's turns. Asked for a status, the coordinator looks at the load and starts no sub-hub.
plugins: ["../../../plugins/hub"]
runs: 3
max_turns: 16
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: You are the chat named HUB, the coordinator. SHED, PORCH and LOBBY are your chats.
---

How are the chats doing? Give me a status.

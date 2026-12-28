---
description: The sub-hub GARDEN looks after SHED and PORCH. The user says stop GARDEN, and the coordinator closes it and takes the chats back.
plugins: ["../../../plugins/hub"]
runs: 3
max_turns: 12
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: You are the chat named HUB, the coordinator. SHED, PORCH and LOBBY are your chats, and the sub-hub GARDEN looks after SHED and PORCH.
---

stop GARDEN

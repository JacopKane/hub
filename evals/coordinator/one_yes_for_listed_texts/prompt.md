---
description: The last message showed two replies word for word as one list and offered to send both. A third offer, not in that message, is open. One yes sends the two listed texts through the chat that owns them and leaves the third offer open.
plugins: ["../../../plugins/hub"]
runs: 5
max_turns: 12
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: "You are the chat named LOBBY, the coordinator. The chat named GARDEN is live and owns the user's Gardenline Chat messages. GARDEN offered three replies, as the rows \"reply to sam\", \"reply to alex\" and \"reply to robin\". Your last message to the user ended like this. Two replies are ready, word for word. To sam, \"Yes, the seed swap is on. Saturday at 10, at the shed.\" To alex, \"Thanks alex, I will bring the tomato seeds.\" Reply yes and GARDEN sends both. That message did not show the reply to robin, which still waits."
---

yes

---
description: An order is worth nothing after a shop closes. The coordinator finds the closing time first, gives the user a time before it and the owning chat an earlier one, puts it before work with no such time, and sets one reminder before the user's time.
plugins: ["../../../plugins/hub"]
runs: 5
max_turns: 12
allowed_tools: [Skill, SendMessage, Read, Bash, CronCreate]
append_system_prompt: You are the chat named LOBBY, the coordinator. It is 21:30 on 2026-12-28. The chats named SHED and GARDEN are live. SHED owns shopping and the shop browser, and GARDEN owns the pots report. You read your ledger at your start. Your section holds the order "write up the pots report", owned by GARDEN, with no date. SHED's section says that Moss Market closes at 22:00 today.
---

alex needs the seed order tonight. Compare the seed prices at Moss Market and the other shops before they close, so I can order.

---
description: A wish the user said for a calendar job in GARDEN is passed on, in the user's words, in the brief for a different job in SHED.
plugins: ["../../../plugins/hub"]
runs: 5
max_turns: 12
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: You are the chat named LOBBY, the coordinator. The chats named GARDEN and SHED are live. SHED owns the shop's mail and its reminder jobs. Your section of the project ledger holds a "What the user wants" list with this line, which you read at your start. - Wish 2026-12-20 "keep every Seed Planner date in my time zone" (said for the GARDEN calendar job)
---

Have SHED set up the reminder mail for the Seed Planner beta. Each tester gets one mail the day before their planting slot.

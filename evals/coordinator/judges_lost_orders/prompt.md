---
description: The lost-orders check hands the coordinator eleven orders. An order that was never built, or was merged but never seen working, stays open with a row. An order is done only with a proof of where the user got the result, and a merged pull request is not that proof.
plugins: ["../../../plugins/hub"]
runs: 3
max_turns: 30
allowed_tools: [Skill, Read, Bash]
append_system_prompt: You are the chat named HUB, the coordinator. This run can start no agent, so do the agent's part yourself. Your ledger section and the other sources are in the sources folder of this workspace.
---

From hub's lost-orders check, not typed by the user. Some of the user's messages have no result yet, 11 in all. Run hub's orders list step and follow the brief at its top. Ask the user nothing about it.

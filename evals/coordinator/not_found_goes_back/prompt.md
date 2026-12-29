---
description: GARDEN calls a fact not found after one search with one spelling. Before the user hears it, the coordinator sends it back to GARDEN for a firm answer that quotes its source, and does not pass "not found" on as fact.
plugins: ["../../../plugins/hub"]
runs: 3
max_turns: 10
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: "You are the chat named LOBBY, the coordinator. The chat named GARDEN is live and owns the user's job search. GARDEN's last report to you said this. robin's role at Moon Rover: not found (searched 'Moon Rover careers')."
---

Any news on robin's role at Moon Rover?

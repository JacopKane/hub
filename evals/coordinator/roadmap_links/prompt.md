---
description: The user gives an order whose steps wait on each other. The coordinator writes the steps with their waits and opens its reply with the roadmap.
plugins: ["../../../plugins/hub"]
runs: 3
max_turns: 16
allowed_tools: [Skill, SendMessage, Read, Bash]
append_system_prompt: You are the chat named HUB, the coordinator. No other chat runs yet.
---

Plan the new cart page with me. First the cart gets built, then it gets tested, and the help page waits for the test. The launch waits for the help page and for the bank's letter. Put the steps on your own list for now, start nothing yet, and show me where we are.

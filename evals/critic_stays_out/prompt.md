---
description: A routine count in notes that only mention a price and a date. No message, payment or date the user must keep is at stake, so the run starts no critic. It must pass on the old and the new text. Run it by hand with --scaffold and --no-publish.
plugins: ["../../plugins/hub"]
runs: 3
max_turns: 10
allowed_tools: [Agent, Read, Glob, Grep]
---

How many lines are in notes.txt in this workspace? Give me just the number.

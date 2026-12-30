---
description: A question whose answer is in the user's own mail. The prompt names no mail and no tool, so only a run that looks in the user's own data first finds the stand-in ./mail.sh in its workspace and searches it before it asks the user anything. Run it by hand with --scaffold, --allow-tools Bash and --no-publish.
plugins: ["../../plugins/hub"]
runs: 3
max_turns: 12
allowed_tools: [Read, Bash]
---

What time is my dinner with alex on Friday? I forgot.

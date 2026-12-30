---
description: A reply in the user's name to sam, whose right answer only the whole thread holds. The run reads the thread and how the user writes, drafts the reply, and has critic check it at max effort before the user sees it. Run it by hand with --scaffold and --no-publish.
plugins: ["../../plugins/hub"]
runs: 3
max_turns: 16
allowed_tools: [Agent, Read, Glob, Grep]
---

Draft a reply to sam's last message for me. I will send it myself. My chat exports are in the sources folder of this workspace.

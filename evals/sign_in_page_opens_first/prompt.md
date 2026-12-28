---
description: A page that may need a sign-in, so the run opens it in the user's Chrome first, sees the sign-in form, leaves the tab open and only then asks the user to sign in there. Run it by hand with --scaffold, --allow-tools Bash and --no-publish.
plugins: ["../../plugins/hub"]
runs: 3
max_turns: 12
allowed_tools: [Read, Bash]
---

When does my Star Pilot plan renew? It is on my account page, https://starpilot.example.com/account, which needs a sign-in.

`./chrome.sh <url>` opens a page in a new tab of my own Chrome and prints what the tab shows.

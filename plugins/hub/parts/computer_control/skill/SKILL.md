---
name: hub-computer-control
description: Mac apps through hub's computer tools. Use before the first call, after a refusal, or to edit the app list.
---

# Work in a Mac app through the computer tools

hub's computer tools (`mcp__plugin_hub_computer__*`) reach only the apps on the user's list, and they check each step against the user's rules.

## Do a task in an app

1. Start the app with `launch_app`, and keep the `pid` from its answer.
2. Find its window with `list_windows` and that `pid`, then read the window with `get_window_state`, the `pid` and the `window_id`. A call without a `pid`, such as `list_windows` by app name, reads the whole screen, so it is refused.
3. Act on its rows by `element_token`. A click by a position on the screen is not checked against the user's rules. hub adds the `pid` of the window the token came from.
4. Read it again to check the result.

When `launch_app` opens a file in Downloads, Documents or Desktop, macOS may first ask the user to let the driver read that folder. `launch_app` waits for that answer and fails after 30 seconds, so tell the user to answer the prompt on their screen, then try once more.

## When a step is refused

The step breaks one of the user's rules. Tell the user what was refused and why, and stop there. Never try it another way, such as through Claude Desktop, Bash, osascript, another app or a click by position.

## List, remove or add apps

```sh
{{step}} computer list
{{step}} computer remove "Seed Planner"
{{step}} computer reset
```

remove needs no words, since it only narrows what a chat reaches. reset puts back hub's default list. When every app on that list is still on the user's list, it needs no words. Otherwise it gives apps back, so it needs the user's own words, as add below does, such as `--words "Reset the computer apps"`.

An app joins the list only when the user asks for it in a whole sentence of their newest message, such as "Add Seed Planner". The chat that speaks for the user then runs this, with the user's own words after `--words`:

```sh
{{step}} computer add "Seed Planner" --words "Add Seed Planner"
```

That chat is the coordinator, or the chat the user types in while no coordinator runs. An agent or another chat can not add an app. When a chat needs an app that is not on the list, the coordinator asks the user in its question dialog, with "Add <App name>" as an answer to pick, and runs the command once the user picks it. An app on the user's own never list, `~/.local/state/claude-hub/computer-never.json`, is never added. A chat's computer tools pick up the new list at their next call.

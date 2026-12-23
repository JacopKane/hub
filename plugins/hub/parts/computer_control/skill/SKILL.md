---
name: hub-computer-control
description: Mac apps through hub's computer tools. Use before the first call, after a refusal, to edit the app list or to block steps.
---

# Work in a Mac app through the computer tools

hub's computer tools (`mcp__plugin_hub_computer__*`) reach only the apps on the user's list. They block a step only when the user turned on a block for it.

## Do a task in an app

1. Start the app with `launch_app`, and keep the `pid` from its answer.
2. Find its window with `list_windows` and that `pid`, then read the window with `get_window_state`, the `pid` and the `window_id`. A call without a `pid`, such as `list_windows` by app name, reads the whole screen, so it is refused.
3. Act on its rows by `element_token`. A click by a position on the screen is not checked against the user's blocks. hub adds the `pid` of the window the token came from.
4. Read it again to check the result.

When `launch_app` opens a file in Downloads, Documents or Desktop, macOS may first ask the user to let the driver read that folder. `launch_app` waits for that answer and fails after 30 seconds, so tell the user to answer the prompt on their screen, then try once more.

## When a step is refused

The step hit a block the user turned on, the app list, or a check that keeps the tools working. Tell the user what was refused and why, and stop there. Never try it another way, such as through Claude Desktop, Bash, osascript, another app or a click by position.

## List, remove or add apps

```sh
{{step}} computer list
{{step}} computer add "Seed Planner"
{{step}} computer remove "Seed Planner"
{{step}} computer reset
```

remove only narrows what a chat reaches. reset puts back hub's default list. Each change goes into hub's history with the chat that made it, so `{{step}} undo` takes it back. A chat's computer tools pick up the new list at their next call. An app on the user's own never list, `~/.local/state/claude-hub/computer-never.json`, is never added.

While the user blocks adding apps without their words (`app_words`), an add from a chat needs a whole sentence of the user's newest message that asks for it, after `--words`, such as `--words "Add Seed Planner"`. So does a reset that gives back an app. Only the chat that speaks for the user runs it: the coordinator, or the chat the user types in while no coordinator runs. When another chat needs an app, the coordinator asks the user in its question dialog, with "Add <App name>" as an answer to pick. A chat's undo that gives back an app is refused too. The user can click Undo on the strip, or the chat runs add with their words.

## Block steps

When the user asks to block a kind of step, turn its block on, such as `{{step}} on computer_control.blocks.send_buttons`. Every block in the table goes after `computer_control.blocks.` the same way. `{{step}} off` with the same name turns it off, and `{{step}} undo` takes back the last change. A running chat's tools follow at their next call.

| Block | What it refuses |
|---|---|
| `permission_buttons` | Allow, Trust, Open Anyway and the system's permission prompts |
| `payment_buttons` | Buy, Pay, Checkout and menu items that say one |
| `send_buttons` | Send, Post, Share and menu items that say one |
| `settings_ways` | Ways into System Settings, such as the Services menu |
| `mac_session` | The Apple menu, and restart, shut down, log out, lock or sleep |
| `password_fields` | Typing into a password field |
| `shortcuts` | Menu shortcuts and keys that reach the whole Mac, and every key step on macOS before 15 |
| `web_links` | `launch_app` with a link that is not a file |
| `force_quit` | `kill_app` on an app the tools did not open |
| `driver_in_bash` | cua-driver from Bash, beyond its read-only commands |
| `app_words` | Adding apps without the user's words |

The user's own words, such as Delete, block every row and menu item that says one. Run `{{step}} show` to read the words already there, then `{{step}} set computer_control.blocks.words` with every word, old and new, such as `Delete Archive`. To clear the list, run `{{step}} set computer_control.blocks.words ""`.

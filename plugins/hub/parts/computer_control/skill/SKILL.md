---
name: hub-computer-control
description: Mac apps through hub's computer tools. Use before the first call, after a refusal, to block or unblock an app, or to block steps.
---

# Work in a Mac app through the computer tools

hub's computer tools (`mcp__plugin_hub_computer__*`) reach every app in the Mac's app folders except the blocked ones. For a Mac app, use them first, not the computer-use tool, whose approval card needs a click at the Mac. They block a step only when the user turned on a block for it.

## Do a task in an app

1. Start the app with `launch_app`, and keep the `pid` from its answer.
2. Find its window with `list_windows` and that `pid`, then read the window with `get_window_state`, the `pid` and the `window_id`. A call without a `pid`, such as `list_windows` by app name, reads the whole screen, so it is refused. A window read brings a picture only when the call asks for one. Claude Code keeps every picture a tool returns on disk with the chat. Pass `include_screenshot: true` only when the text is not enough, such as before a click at x and y.
3. Act on its rows by `element_token`. A click by a position on the screen is not checked against the user's blocks. hub adds the `pid` of the window the token came from. A token holds only for the read it came from, so after the app shows another chat, page or window, read the window again before the next step.
4. Read it again to check the result.

On a web page, attach a file with the browser tool's own upload step on the page's file input, such as Claude in Chrome's `file_upload` with the file's full path, one file per call. Do not click the input or its upload button from a browser tool. The browser tool's file upload takes only paths shared with the session. If the upload box is a custom element and `file_upload` answers that it is not a file input, find the real file input behind it with the browser tool's `find` or `read_page`. It is often hidden or in a shadow root. Pass its ref to `file_upload`.

The file window steps below are for a Mac app's own file window. First launch or read the app, click its button that opens the file window, then call `list_windows` with the app's `pid`. The file window runs in a separate process, so use the `pid` in its row. If a read answers `window_owner_pid_mismatch`, read again with the `owner_pid` it names.

In a file window, hub lets through only these steps, and each one names the file window's own `pid`:

- a read of the window;
- `/` on the file list, or Cmd-Shift-G while the shortcut block is off, to open the Go to the folder field;
- one full path that starts with `/`, typed into that field by its `element_token`;
- Return in that field, or a click on its Go button by its `element_token`;
- a click by `element_token` on Open, only after that path was typed, or on Cancel, or Escape.

hub refuses every other step in a file window, and every step but a read in a Save window. It knows the buttons only by their English titles Open, Cancel and Go, so on a Mac in another language it refuses them. It also refuses the file window of an app this chat has not launched or read.

To close an app, use `invoke_menu` on its Quit item, such as `["TextEdit", "Quit TextEdit"]`, so it can ask to save its work first. `kill_app` force quits.

When `launch_app` opens a file in Downloads, Documents or Desktop, macOS may first ask the user to let the driver read that folder. `launch_app` waits for that answer and fails after 30 seconds, so tell the user to answer the prompt on their screen, then try once more.

## When a step is refused

The step hit a block the user turned on, the block list, or a check that keeps the tools working. Tell the user what was refused and why, and stop there, unless hub's refusal says to fix the call, as for a list or a read without a `pid`. Then fix it as the refusal says. Never try it another way, such as through Claude Desktop, Bash, osascript, another app or a click by position.

## Block or unblock an app

```sh
{{step}} computer list
{{step}} computer block "Seed Planner"
{{step}} computer unblock "Seed Planner" --words "Unblock Seed Planner"
{{step}} computer reset
```

hub blocks no app at the start, Terminal included, so a block covers only the apps the user names. `computer list` names every blocked app. A block needs no words, since it only narrows what a chat reaches. reset drops the user's own blocks. Each change goes into hub's history with the chat that made it, so `{{step}} undo` takes it back. A chat's computer tools follow a change at their next call. An app on the user's own never list, `~/.local/state/claude-hub/computer-never.json`, stays blocked until the user edits that file.

While the user blocks unblocking apps without their words (`app_words`), a chat lifts a block, or runs a reset that drops one, only with a whole sentence of the user's newest message that asks for it, after `--words`, such as `--words "Unblock Seed Planner"`. Only the chat that speaks for the user runs it. That is the coordinator, or the chat the user types in while no coordinator runs. While app_words is on, a chat's undo that would drop one of the user's blocks is refused, since an undo cannot carry the user's words. The user can click Undo on the strip, or the chat runs unblock with their words.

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
| `app_words` | Unblocking apps without the user's words |

The user's own words, such as Delete, block every row and menu item that says one. Run `{{step}} show` to read the words already there, then `{{step}} set computer_control.blocks.words` with every word, old and new, such as `Delete Archive`. To clear the list, run `{{step}} set computer_control.blocks.words ""`.

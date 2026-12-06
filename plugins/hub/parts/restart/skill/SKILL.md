---
name: hub-restart
description: Restart the running Claude Code chats, with an optional Claude Code upgrade in between, and the calling chat last. Each chat is asked first and stopped only when it is idle with nothing to lose. It comes back in its own tmux pane, iTerm tab or the background, under its own name and flags. Chats that are not safe are held and named in one report. It can also shut the chats down the same safe way. No chat comes back. The tab of each chat it stopped is closed when that is safe. Use for "restart all chats", "restart everything", "upgrade claude and restart", "restart WEB", "shut down all chats", "close every chat gracefully before an update", and when another chat asks whether it may be restarted or shut down.
---

# Restart the chats

The script is `<part>/restart.py`, where `<part>` is the folder above this skill's own folder. Run it with `python3`. It never stops a chat that has something to lose. A chat with an open question, a dialog, typed text in its box, background work it did not release, or a changed tab is held, left as it was, and named in the report with its reason.

## When you run the restart

1. Plan first. Planning only reads and types nothing. Run `python3 <part>/restart.py plan --caller <your session id>`. Add `--only A,B` or `--skip C` when the user named chats, and `--upgrade` when they asked for a Claude Code upgrade. Add `--auto` when the user wants every chat to come back in auto mode. Show the user the plan in a few lines. A chat in a plain terminal, or one hub has no record of, will be held.
2. Ask each chat in the plan (not yourself) with SendMessage. Start the message with `[urgent]`, so a message queue sends it at once: "[urgent] May I restart you? When you are at a safe point, run `python3 <part>/restart.py ready`. If you can not stop now, run `python3 <part>/restart.py hold <why>`. If a shell or agent you started may stop, add `--jobs-may-stop` to ready."
3. Wait until each chat has answered, or a few minutes have passed, then read the plan again to see the answers. Start the run within 15 minutes of the answers. An answer expires after that, and each run uses up the answers it read, so ask again before the next run.
4. Start the run with `python3 <part>/restart.py run --caller <your session id>`, with the same `--only`, `--skip`, `--upgrade` and `--auto`. It runs on its own and prints where its log and report go. You are restarted last, and a prompt then tells you to read the report. The run restarts you at a safe end of one of your turns, not after you go idle. If a dialog is open or text in your box is changing, it tries again at your next turn end. If you have background work, you are held at once. Any other chat with an open dialog or changing text is held at once, with its reason in the report.
5. After you come back, read the report. Tell the user in a few lines which chats are back, which were held and why, and the version change. A chat marked NOT BACK has the command that resumes it by hand.

With `restart.ask_first` off, a chat that is idle with nothing to lose restarts without an answer. With `restart.upgrade` off, `--upgrade` is refused, until the user turns `restart.upgrade` on again.

With `--auto`, every chat comes back with `--permission-mode auto`. This replaces any permission mode or skip-permissions flag the chat had. It never gives a chat `bypassPermissions` or `dontAsk`.

## Extras

- Lines on a chat's screen that look like a pop-up or a side note are saved to `popups.txt` in the run folder before the stop. The report names the file. Read it after you come back.
- `restart.alert` is on by default. When you, the calling chat, end NOT BACK, a notification with a sound says so on macOS, and your tab shows a line that names the report when only a shell is in front there. "turn off restart.alert" stops both.
- `restart.progress_file` is empty by default. Set it to an absolute path, with "set restart.progress_file to <path>", and each stage writes a progress record there for a status band. A file that holds anything else is left as it was, and the report says so.
- `restart.leftovers_command` is empty by default. Set it to a command that lists processes that ended chats left running, and the final report lists its output. It runs once, without a shell, and only when `permissions.allow` in Claude Code's `settings.json` holds exactly `Bash(<the command>)`. Otherwise the report says it was skipped and names the rule.

## When you shut the chats down

Use a shutdown when the user wants every chat closed, for example before a Claude Code update. It works like a restart, with these changes.

1. Plan with `python3 <part>/restart.py plan --shutdown --caller <your session id>`. Add `--only` or `--skip` when the user named chats.
2. Ask each chat: "[urgent] May I shut you down? When you are at a safe point, run `python3 <part>/restart.py ready --for shutdown`. If you can not stop now, run `python3 <part>/restart.py hold <why>`. If a shell or agent you started may stop, add `--jobs-may-stop` to ready." A ready given for a restart does not count for a shutdown. A chat that only answered a restart ask is asked again.
3. Start it with `python3 <part>/restart.py shutdown --caller <your session id>`, with the same `--only` and `--skip`. It takes no `--upgrade` and no `--auto`. It stops each safe chat, you last, and brings none back. Tell the user the report path it prints before you are stopped, because you will not be back to read it.
4. A chat that exits on the shutdown's own /exit has its tmux pane or iTerm tab closed. This happens only while the tab is still the one from the plan and only a shell is in front in it. A job started from that shell that still runs there, such as a dev server started with `&`, also keeps the tab open. Every other chat keeps its tab: a held chat, one someone exited by hand, one still running after /exit, and a background chat. The report says for each chat whether its tab was closed or why it stayed open, and gives the command that brings the chat back.

## When you are asked whether you may be restarted or shut down

Finish or park your current step first. Save what you would need to carry on, such as notes on open steps. Then answer once:

- `python3 <part>/restart.py ready` when nothing would be lost. Add `--jobs-may-stop` only when a shell, agent or watcher you started may stop with you. For a shutdown ask, add `--for shutdown`. A plain ready counts only for a restart.
- `python3 <part>/restart.py hold <why>` when you must not stop now, such as "the tests still run".

Then stay idle and type nothing until the restart reaches you. After the restart, a prompt names the file that holds your screen from before the stop. Read it, start again any waiter or watcher you had, and carry on. After a shutdown you are not brought back, so leave notes that let a later chat carry on.

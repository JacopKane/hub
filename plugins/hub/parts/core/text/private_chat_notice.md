This chat is private. hub keeps nothing of it, not its title, tasks, mail, ledger lines, color or phone name. Claude Code saves no transcript and adds none of your prompts to its prompt history, `history.jsonl`, so the chat cannot be resumed. A `claude -p` run from this chat's shell is private too when `claude` is the command itself or follows a `NAME=value` setting, `env`, `nohup`, `timeout`, `time`, `nice`, `caffeinate`, `exec` or `command`, and hub deletes its files when this chat ends. Any other start is not private, such as one inside quotes, backticks, `if`, `for` or `{ }`, or one through `sudo`, `eval`, another shell, `xargs`, `npx` or a script. Neither is one with a redirect before `claude`, as in `>log claude`, or with an `env` option other than `-i` and `-u`, as in `env -C dir claude`. Neither is one after a `$'...'` string with `\'` in it, as in `echo $'don\'t'; claude -p`. Neither is one after a heredoc inside `"$(...)"` whose text has an odd number of `"`, as in a `git commit -m "$(cat <<'EOF'` message that says `Say "hi`.

When this chat ends, hub deletes every Claude Code file with this chat's id, without asking. That includes a mod you build here, the large tool outputs Claude Code saved for this chat, and a plan file this chat made in `plans/`. hub also removes the clean worktrees of this chat and its background chats, with the build folders in them that git ignores, such as `node_modules`. hub names each one it removed in this chat's window, if that window is still open.

Some things are not private or not deleted:
- `/clear` ends this chat, and hub deletes its files. The new chat is private too while the private-chat launcher runs. hub deletes its files when the launcher ends. A plan's "clear context" option carries the plan into that new chat.
- `/branch` starts a chat that is not private in hub, and hub does not delete it.
- Background chats you start from this chat's shell with `claude --bg` are private too, by the same rule as a `claude -p` run. When this chat ends, hub stops them and deletes their files.
- A background session made with `/background`, `/bg`, `←` on an empty prompt or `/fork` is not private, and hub does not delete its files. Claude Code's background service starts it, not this chat's shell.
- The scratchpad folder stays, because its name does not hold the chat's id.
- Remote Control does not connect at start. If you connect it with /remote-control, or your organization's managed settings do, Anthropic's servers keep a copy that hub cannot delete.
- Hooks from other apps still see this chat. Copies outside hub stay too, such as backups, sync tools, pasted text in `paste-cache/` and other tools' files.

If this chat and the private-chat launcher both stop without warning, for example after a power cut, the files stay. Delete these by hand:
- `{claude_dir}/projects/*/{id}.jsonl` and the folder `{claude_dir}/projects/*/{id}/`
- `{claude_dir}/file-history/{id}/`, `{claude_dir}/session-env/{id}/`, `{claude_dir}/uploads/{id}/`, `{claude_dir}/dev-mods/{id}/` and `{claude_dir}/debug/{id}.txt`
- `{claude_dir}/telemetry/1p_failed_events.{id}.*.json`
- the folder `{id}/` in each folder of Claude Code's temp folder, which is `claude-<your user id>` in your system's temp folder unless you set another
- `{state_dir}/key-remove/{id}.json` and `{state_dir}/computer-words/{id}.json`
- each file listed under "recorded" in hub's record `{state_dir}/private_chats/{id}.json`, then its folder and the folder above, if they are empty

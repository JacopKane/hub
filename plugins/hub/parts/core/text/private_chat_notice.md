This chat is private and is not saved. Once it ends, it cannot be resumed or come back. A chat or a `claude -p` run that you start from inside it is not saved either. hub keeps nothing of it, not its title, tasks, mail, ledger lines, color or phone name. When it ends, hub deletes every Claude Code file that has this chat's id, without asking. A mod you build in this chat is deleted with it.

hub does not delete these:
- `/clear`, and a plan's "clear context" option where your version has it, start a normal chat that is kept.
- `/branch` here, or `claude --resume {id} --fork-session` from another terminal, makes a normal chat with a copy of the text so far.
- `/background` makes a normal chat that keeps the text so far, and hub does not delete it. Its job file in `jobs/` keeps your latest prompt.
- Every prompt you type here also goes into Claude Code's prompt history, `history.jsonl`. All chats share that file, and hub does not change it.
- This chat's plan file in `plans/` and its scratchpad folder stay, because their names do not hold the chat's id.
- Remote Control does not connect at start. If you connect it with /remote-control, or your organization's managed settings do, Anthropic's servers keep a copy that hub cannot delete.
- Copies outside hub stay, such as backups, sync tools, pasted text in `paste-cache/`, other tools' files and your own hooks. An app that adds its own hook for every event sees this chat too. If your own backup hook copies chats before a compaction, it copies this one too, unless it skips private chats as hub's README shows.

If this chat does not end normally, for example after a power cut or when its terminal process is killed, its files stay. Delete these by hand:
- `{claude_dir}/projects/*/{id}.jsonl` and the folder `{claude_dir}/projects/*/{id}/`
- `{claude_dir}/file-history/{id}/`, `{claude_dir}/session-env/{id}/`, `{claude_dir}/uploads/{id}/`, `{claude_dir}/dev-mods/{id}/` and `{claude_dir}/debug/{id}.txt`
- `{claude_dir}/telemetry/1p_failed_events.{id}.*.json`
- the folder `{id}/` in each folder of Claude Code's temp folder, which is `claude-<your user id>` in your system's temp folder unless you set another
- `{state_dir}/key-remove/{id}.json` and `{state_dir}/computer-words/{id}.json`

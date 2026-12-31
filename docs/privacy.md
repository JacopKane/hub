# Help and privacy

[Back to the README](../README.md)

Report a bug or ask a question in [GitHub issues](https://github.com/JacopKane/hub/issues). Report a security problem as [SECURITY.md](../SECURITY.md) says.

hub sends no telemetry and opens no network connection of its own. Its first-run setup reads your setup on your own machine, and the setup agent runs in Claude Code like any other chat. Your field and experience, if hub noted them, are in `~/.config/claude-hub/profile.json` on your machine, and each new chat gets them in one line. Say "take my background out of hub" to remove them.

The notes_folder part is on by default. It writes copies of your CLAUDE.md, your rules, your skills and output styles, and each project's ledger and memory notes into `hub/texts` inside your notes folder, which is `~/Notes` unless you choose another. With no notes folder it writes nothing, and it never makes one. Files whose name ends in `.work.md`, settings, hooks, scripts, transcripts and keys never go. Memory notes and ledgers can hold private facts. hub sends the copies nowhere, but a sync tool that shares the notes folder copies them to every device paired with it. Each kind has its own switch, so "turn off notes_folder.memory" and "turn off notes_folder.ledgers" keep those out. hub reads these settings only from your own settings file, so a repo can not change where the copies go, and only the texts of `~/.claude` go, not those of a second Claude folder. Say "set notes_folder.folder to" and another full path to move the copies. hub then moves its copies out of the old folder into its state folder, except the ones you edited. "turn off the notes folder" stops new copies, and the copies already made stay until you delete them.

The remote_control part is on by default and turns on Claude Code's Remote Control, so you can follow new chats from claude.ai or the Claude app, also on a phone. While a chat is connected, Claude Code keeps its transcript on Anthropic's servers so your phone or browser can show it (see the [Remote Control docs](https://code.claude.com/docs/en/remote-control#connection-and-security)). If you do not want it, pick Off in setup or say "turn off remote control". Skipping that setup question counts as On. If you remove the plugin without saying "uninstall hub" first, Remote Control stays on for new chats and the chat link stays out of commits.

In a terminal chat you named, hub also has Claude Code send that name to claude.ai, so your phone can show it. "turn off phone names" stops only that.

While Remote Control is connected, Claude Code also sends the chat's prompt bar color to claude.ai, and that includes a color hub picked. The [commands docs](https://code.claude.com/docs/en/commands) say so under `/color`. "turn off chat colors" stops hub from picking colors.

A private chat keeps less, but not nothing. Its scratchpad folder stays, and so do copies outside hub, such as backups and sync tools. Hooks from other apps still see it. If you connect Remote Control, Anthropic's servers keep a copy. If the chat and its launcher both stop at once, for example after a power cut, the next chat that starts deletes its files. A chat that came from `/clear`, or that still had background chats or a worktree, keeps its files, and hub's doctor names it.

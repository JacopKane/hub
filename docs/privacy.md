# Help and privacy

[Back to the README](../README.md)

Report a bug or ask a question in [GitHub issues](https://github.com/JacopKane/hub/issues). Report a security problem as [SECURITY.md](../SECURITY.md) says.

hub sends no telemetry. The one network connection it opens of its own is the planned notes bridge, which talks only to the Anytype app on your own computer, and only after you connect it. Its first-run setup reads your setup on your own machine, and the setup agent runs in Claude Code like any other chat. Your field and experience, if hub noted them, are in `~/.config/claude-hub/profile.json` on your machine, and each new chat gets them in one line. Say "take my background out of hub" to remove them.

Once you connect it, the notes bridge copies each project's ledger and memory notes to one Anytype space named Hub, and Anytype's own sync takes them to your phone. Other files go only when you name them, and instruction files in your Claude folder stay off. Before a line goes, a check holds back any line that looks like a key, a code, a card number or a bank account, and cuts every web address at its first ? or #. That check cannot judge health or bank notes written in plain words, so the first connect lists every file and section that would go, and you can leave any of them out. The Anytype key stays in hub's key store, and a chat sees only its name.

The remote_control part is on by default and turns on Claude Code's Remote Control, so you can follow new chats from claude.ai or the Claude app, also on a phone. While a chat is connected, Claude Code keeps its transcript on Anthropic's servers so your phone or browser can show it (see the [Remote Control docs](https://code.claude.com/docs/en/remote-control#connection-and-security)). If you do not want it, pick Off in setup or say "turn off remote control". Skipping that setup question counts as On. If you remove the plugin without saying "uninstall hub" first, Remote Control stays on for new chats and the chat link stays out of commits.

In a terminal chat you named, hub also has Claude Code send that name to claude.ai, so your phone can show it. "turn off phone names" stops only that.

While Remote Control is connected, Claude Code also sends the chat's prompt bar color to claude.ai, and that includes a color hub picked. The [commands docs](https://code.claude.com/docs/en/commands) say so under `/color`. "turn off chat colors" stops hub from picking colors.

A private chat keeps less, but not nothing. Its scratchpad folder stays, and so do copies outside hub, such as backups and sync tools. Hooks from other apps still see it. If you connect Remote Control, Anthropic's servers keep a copy. If the chat and its launcher both stop at once, for example after a power cut, the next chat that starts deletes its files. A chat that came from `/clear`, or that still had background chats or a worktree, keeps its files, and hub's doctor names it.

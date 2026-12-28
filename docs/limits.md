# Known limits

[Back to the README](../README.md)

- Permission prompts still need you in their own window.
- If you use `CLAUDE_CONFIG_DIR` for a second Claude Code settings folder, each folder keeps its own links to hub's agents and skills. A part you switch in one folder changes in the other folder the next time hub applies there. When each folder has its own plugin copy, that happens at the latest when a new chat starts there. When both share one plugin copy through `CLAUDE_CODE_PLUGIN_CACHE_DIR`, say "apply hub's settings" in a chat in the other folder. hub writes its Claude Code settings, such as the output style, only in the folder where it first wrote them.
- The status band and the `/hub` menu need a Claude Code that loads plugin mods, which are add-ons that can change its screen. Without them, plain words still switch parts and uninstall hub.
- hub can restart an open chat only in iTerm2 or tmux. A background chat needs neither.
- Own repos changes what Claude is told, not what Claude Code allows. Your own permission rules and hooks still stop a push or a merge.
- In auto mode, no part may change a message or an agent call, because auto mode may then give no verdict. If one does, hub refuses the call and names the part to turn off.
